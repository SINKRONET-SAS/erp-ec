"""Pago DEUNA: confirmación solo con payment/info, conciliación idempotente y estados. Sin red ni cargos."""
import re
from unittest.mock import patch

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import new_test_user
from odoo.tools import mute_logger

from odoo.addons.erpec_deuna.models.provider import ConfigurationError, Provider

from .common import DeunaCase, POINT_OF_SALE

REQUEST_RESPONSE = {'status': '1', 'deeplink': 'https://deuna.example/pay/abc', 'transactionId': 'TX-1'}


class TestDeunaPayment(DeunaCase):
    def setUp(self):
        super().setUp()
        self.provider = self.make_provider(enabled=True)
        self.contract = self.make_contract()
        self.payment = self.env['erpec.deuna.payment'].create({
            'subscription_id': self.contract.id, 'provider_id': self.provider.id, 'amount_without_tax': 1.0})

    def prepared(self):
        self.payment.action_prepare()
        with patch.object(Provider, '_request', return_value=REQUEST_RESPONSE) as call:
            self.payment._prepare()
        self.prepare_call = call
        return self.payment

    def info(self, **values):
        data = {'status': 'SUCCESS', 'internalTransactionReference': self.payment.reference, 'amount': 1.0,
                'currency': 'USD', 'posId': POINT_OF_SALE, 'transactionId': 'TX-1'}
        data.update(values)
        return data

    def test_reference_is_short_unique_and_well_formed(self):
        self.assertRegex(self.payment.reference, r'^SK[0-9A-F]{16}$')
        self.assertLess(len(self.payment.reference), 20)
        other = self.env['erpec.deuna.payment'].create({
            'subscription_id': self.make_contract('Otro').id, 'provider_id': self.provider.id, 'amount_without_tax': 2.0})
        self.assertNotEqual(other.reference, self.payment.reference)

    def test_prepare_sends_the_documented_request_once(self):
        self.prepared()
        endpoint, payload = self.prepare_call.call_args.args[:2]
        self.assertEqual(endpoint, 'payment/request')
        self.assertEqual(payload['pointOfSale'], POINT_OF_SALE)
        self.assertEqual(payload['amount'], 1.0)
        self.assertEqual(payload['format'], '0')
        self.assertEqual(payload['qrType'], 'dynamic')
        self.assertEqual(payload['internalTransactionReference'], self.payment.reference)
        self.assertEqual(payload['callbackUrl'], 'https://pruebas.sinkronet.com.ec/payment/deuna/return/' + self.payment.reference)
        self.assertLessEqual(len(payload['detail']), 50)
        self.assertEqual(self.payment.state, 'prepared')
        self.assertEqual(self.payment.sudo().checkout_url, 'https://deuna.example/pay/abc')
        self.assertEqual(self.payment.transaction_id, 'TX-1')
        with self.assertRaises(ValidationError):
            self.payment.action_prepare()

    def test_prepare_requires_an_available_channel(self):
        self.provider.enabled = False
        with self.assertRaises(ConfigurationError):
            self.payment.action_prepare()
        self.assertEqual(self.payment.state, 'draft')

    def test_server_confirmation_activates_the_contract_once(self):
        payment = self.prepared()
        with patch.object(Provider, '_request', return_value=self.info()) as call:
            self.assertEqual(payment._notify(), 'approved')
            self.assertEqual(payment._notify(), 'approved')
            self.assertEqual(call.call_count, 1, 'un pago aprobado no vuelve a consultar a DEUNA')
        self.assertFalse(self.contract.activated_at)
        payment._reconcile()
        payment._reconcile()
        self.assertTrue(payment.reconciled)
        self.assertTrue(self.contract.activated_at)
        self.assertEqual(self.env['erpec.provision'].search_count([('subscription_id', '=', self.contract.id)]), 1)

    def test_info_request_uses_the_internal_reference(self):
        payment = self.prepared()
        with patch.object(Provider, '_request', return_value=self.info()) as call:
            payment._notify()
        endpoint, body = call.call_args.args[:2]
        self.assertEqual((endpoint, body), ('payment/info', {'idTransacionReference': payment.reference, 'idType': '1'}))

    def test_browser_and_rpc_cannot_approve(self):
        with self.assertRaises(ValidationError):
            self.contract.action_activate()
        for values in ({'state': 'approved'}, {'reconciled': True}, {'transaction_id': 'X'}, {'contract_digest': 'x'}):
            with self.assertRaises(AccessError, msg=str(values)):
                self.payment.write(values)
        with self.assertRaises(ValidationError):
            self.payment._notify()
        self.assertFalse(self.contract.activated_at)

    def test_every_mismatch_goes_to_review_without_activating(self):
        for key, value in (('amount', 1.01), ('currency', 'EUR'), ('internalTransactionReference', 'SK0000000000000000'),
                           ('posId', 'OTRO-POS'), ('transactionId', 'OTRA-TX')):
            payment = self.prepared() if self.payment.state == 'draft' else self.payment
            payment._update({'state': 'prepared', 'attempts': 0})
            with patch.object(Provider, '_request', return_value=self.info(**{key: value})):
                self.assertEqual(payment._notify(), 'review', key)
            self.assertNotEqual(payment.state, 'approved')
            self.assertFalse(self.contract.activated_at)
        self.assertIn('DEUNA_MISMATCH', self.payment.last_error)

    def test_non_final_status_retries_and_then_requires_review(self):
        payment = self.prepared()
        states = []
        for _ in range(3):
            with patch.object(Provider, '_request', return_value=self.info(status='PENDING')):
                states.append(payment._notify())
        self.assertEqual(states, ['confirming', 'confirming', 'review'])
        self.assertEqual(payment.attempts, 3)
        self.assertFalse(self.contract.activated_at)
        with patch.object(Provider, '_request', return_value=self.info(status='APPROVED')):
            self.assertEqual(payment._notify(), 'review', 'APPROVED es de DEUNA Directo y no acredita')

    def test_lookup_failure_keeps_the_payment_confirming(self):
        payment = self.prepared()
        with patch.object(Provider, '_request', side_effect=ValidationError('DEUNA_CONNECTION: sin respuesta')):
            self.assertEqual(payment._notify(), 'confirming')
        self.assertIn('DEUNA_CONNECTION', payment.last_error)

    def test_changed_contract_blocks_reconciliation(self):
        payment = self.prepared()
        with patch.object(Provider, '_request', return_value=self.info()):
            payment._notify()
        self.contract.write({'authorization': 'Condición modificada después del cobro'})
        with self.assertRaisesRegex(ValidationError, 'DEUNA_CONTRACT_CHANGED'):
            payment._reconcile()
        self.assertFalse(payment.reconciled)
        self.assertFalse(self.contract.activated_at)

    def test_changed_contract_blocks_preparation(self):
        self.payment.action_prepare()
        self.contract.write({'authorization': 'Condición modificada antes de preparar'})
        with self.assertRaisesRegex(ValidationError, 'DEUNA_CONTRACT_CHANGED'):
            self.payment._prepare()

    def test_poll_keeps_prepared_while_unpaid_and_approves_when_paid(self):
        payment = self.prepared()
        with patch.object(Provider, '_request', return_value=self.info(status='PENDING')):
            payment._poll()
        self.assertEqual((payment.state, payment.attempts), ('prepared', 0))
        with patch.object(Provider, '_request', return_value=self.info()):
            payment._poll()
        self.assertEqual(payment.state, 'approved')

    def test_poll_failures_do_not_hide_in_silence(self):
        payment = self.prepared()
        with patch.object(Provider, '_request', side_effect=ValidationError('DEUNA_HTTP_500')):
            payment._poll()
        self.assertEqual(payment.state, 'prepared')
        self.assertIn('DEUNA_HTTP_500', payment.last_error)
        with patch.object(Provider, '_request', return_value=self.info(amount=9.99)):
            payment._poll()
        self.assertEqual(payment.state, 'review')

    def test_cron_prepares_polls_and_reconciles(self):
        self.payment.action_prepare()
        with patch.object(self.env.cr, 'commit', return_value=None), patch.object(Provider, '_request', return_value=REQUEST_RESPONSE):
            self.env['erpec.deuna.payment']._cron_process()
        self.assertEqual(self.payment.state, 'prepared')
        with patch.object(self.env.cr, 'commit', return_value=None), patch.object(Provider, '_request', return_value=self.info()):
            self.env['erpec.deuna.payment']._cron_process()
        self.assertEqual(self.payment.state, 'approved')
        with patch.object(self.env.cr, 'commit', return_value=None):
            self.env['erpec.deuna.payment']._cron_process()
        self.assertTrue(self.payment.reconciled)
        self.assertTrue(self.contract.activated_at)

    def test_cron_returns_to_draft_when_credentials_are_rejected(self):
        self.payment.action_prepare()
        with patch.object(self.env.cr, 'commit', return_value=None), \
                patch.object(Provider, '_request', side_effect=ConfigurationError('DEUNA_CREDENTIALS: acceso rechazado')):
            self.env['erpec.deuna.payment']._cron_process()
        self.assertEqual(self.payment.state, 'draft')
        self.assertIn('DEUNA_CREDENTIALS', self.payment.last_error)

    def test_ambiguous_preparation_is_never_resent(self):
        self.payment.action_prepare()
        with patch.object(self.env.cr, 'commit', return_value=None), \
                patch.object(Provider, '_request', side_effect=ValidationError('DEUNA_CONNECTION: sin respuesta')) as call:
            self.env['erpec.deuna.payment']._cron_process()
            self.env['erpec.deuna.payment']._cron_process()
        self.assertEqual(call.call_count, 1)
        self.assertEqual(self.payment.state, 'review')

    def test_manual_check_recovers_a_review_payment(self):
        payment = self.prepared()
        payment._update({'state': 'review', 'attempts': 3})
        with patch.object(Provider, '_request', return_value=self.info()):
            payment.action_check()
        self.assertEqual(payment.state, 'approved')

    def test_one_payment_per_contract_and_contract_owner_rules(self):
        with self.assertRaises(Exception), mute_logger('odoo.sql_db'), self.cr.savepoint():
            self.env['erpec.deuna.payment'].create({
                'subscription_id': self.contract.id, 'provider_id': self.provider.id, 'amount_without_tax': 1.0})
        manual = self.env['erpec.subscription'].create({
            'name': 'Otro cobrador', 'plan_id': self.plan.id, 'ends_on': self.contract.ends_on,
            'billing_owner': 'manual', 'billing_reference': 'Manual', 'authorization': 'Caso sintético'})
        with self.assertRaises(ValidationError):
            self.env['erpec.deuna.payment'].create({
                'subscription_id': manual.id, 'provider_id': self.provider.id, 'amount_without_tax': 1.0})

    def test_provider_of_another_company_is_rejected(self):
        foreign = self.make_provider(company_id=self.other_company().id)
        with self.assertRaises(ValidationError):
            self.env['erpec.deuna.payment'].create({
                'subscription_id': self.make_contract('Ajeno').id, 'provider_id': foreign.id, 'amount_without_tax': 1.0})

    def test_amounts_are_validated(self):
        # Los campos monetarios redondean a dos decimales al guardar, así que no puede llegar un importe con más.
        for values in ({'amount_without_tax': 0}, {'amount_without_tax': -1},
                       {'amount_without_tax': 0, 'tax': 1}, {'amount_without_tax': 100001}):
            with self.assertRaises(ValidationError, msg=str(values)), self.cr.savepoint():
                self.env['erpec.deuna.payment'].create(dict(
                    {'subscription_id': self.make_contract('Importes').id, 'provider_id': self.provider.id}, **values))

    def test_amounts_are_frozen_after_sending(self):
        self.payment.write({'amount_without_tax': 2.0})
        self.payment.action_prepare()
        with self.assertRaises(ValidationError):
            self.payment.write({'amount_without_tax': 3.0})

    def test_credentials_are_locked_while_payments_are_open(self):
        self.payment.action_prepare()
        for values in ({'api_key': 'NUEVA-CLAVE-SINTETICA'}, {'point_of_sale': 'OTRO'}, {'public_url': 'https://otro.sinkronet.com.ec'}):
            with self.assertRaises(ValidationError, msg=str(values)):
                self.provider.write(values)
        self.provider.write({'enabled': False})

    def test_plain_users_cannot_use_payments(self):
        user = new_test_user(self.env, login='deuna_payment_plain', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.env['erpec.deuna.payment'].with_user(user).search([])
        with self.assertRaises(AccessError):
            self.payment.with_user(user).action_prepare()

    def test_payment_checkout_never_exposes_the_link_to_non_admins(self):
        self.prepared()
        user = new_test_user(self.env, login='deuna_link_plain', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.payment.with_user(user).read(['checkout_url'])

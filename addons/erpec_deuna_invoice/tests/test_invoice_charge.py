"""Cobro DEUNA de facturas: una factura, un cobro, una sola cobranza y siempre confirmada con payment/info. Sin red."""
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import new_test_user, tagged

from odoo.addons.erpec_deuna.models.provider import ConfigurationError, Provider
from odoo.addons.erpec_deuna.tests.common import DeunaCase, POINT_OF_SALE

from .common import REQUEST_RESPONSE, bank_journal, payment_info, posted_invoice


@tagged('post_install', '-at_install')
class TestInvoiceCharge(DeunaCase):
    def setUp(self):
        super().setUp()
        self.journal = bank_journal(self.env)
        self.provider = self.make_provider(enabled=True, collection_journal_id=self.journal.id)
        self.invoice = posted_invoice(self.env)
        self.payments = self.env['erpec.deuna.payment']

    def charge(self):
        self.invoice.action_deuna_charge()
        return self.payments.search([('move_id', '=', self.invoice.id)])

    def run_cron(self, response=None, error=None):
        with patch.object(Provider, '_request', return_value=response, side_effect=error), \
                patch.object(self.env.cr, 'commit', return_value=None):
            self.payments._cron_process()

    def approve(self, payment, **values):
        with patch.object(Provider, '_request', return_value=payment_info(payment, POINT_OF_SALE, **values)):
            return payment._notify()

    def collections(self):
        return self.env['account.payment'].search([('journal_id', '=', self.journal.id)])

    def test_charge_queues_the_invoice_balance_once(self):
        payment = self.charge()
        self.assertEqual((payment.state, payment.amount, payment.company_id), ('queued', 100.0, self.invoice.company_id))
        self.assertFalse(payment.subscription_id)
        self.assertEqual(self.invoice.ec_deuna_stage, 'queued')
        with self.assertRaisesRegex(ValidationError, 'ya tiene un cobro DEUNA'):
            self.invoice.action_deuna_charge()
        self.assertEqual(self.payments.search_count([('move_id', '=', self.invoice.id)]), 1)

    def test_confirmation_registers_exactly_one_collection(self):
        payment = self.charge()
        self.run_cron(REQUEST_RESPONSE)
        self.assertEqual(payment.state, 'prepared')
        self.assertEqual(self.invoice.action_deuna_open()['url'],
                         'https://pruebas.sinkronet.com.ec/payment/deuna/checkout/' + payment.reference)
        self.assertEqual(self.approve(payment), 'approved')
        self.assertEqual(self.invoice.amount_residual, 100.0, 'confirmar no registra todavía la cobranza')
        self.run_cron()
        self.run_cron()
        self.assertTrue(payment.reconciled)
        self.assertEqual(self.invoice.amount_residual, 0)
        self.assertEqual(self.collections(), payment.collection_id)
        self.assertIn(payment.reference, payment.collection_id.memo)
        self.assertEqual(self.invoice.ec_deuna_stage, 'applied')

    def test_a_failing_collection_does_not_stop_the_queue(self):
        first = self.charge()
        broken = self.invoice
        self.invoice = posted_invoice(self.env)
        second = self.charge()
        responses = iter([REQUEST_RESPONSE, dict(REQUEST_RESPONSE, transactionId='TX-FAC-2')])
        self.run_cron(error=lambda *args, **kwargs: next(responses))
        self.approve(first)
        self.approve(second, transactionId='TX-FAC-2')
        original = type(broken)._ec_register_collection
        for failure, expected in ((UserError('Periodo contable cerrado'), 'Periodo contable cerrado'),
                                  (RuntimeError('detalle interno'), 'Error interno')):
            def register(move, *args, failure=failure):
                if move == broken:
                    raise failure
                return original(move, *args)
            with patch.object(type(broken), '_ec_register_collection', register):
                self.run_cron()
            self.assertEqual((first.state, first.reconciled), ('approved', False))
            self.assertIn(expected, first.last_error)
            self.assertNotIn('detalle interno', first.last_error)
        self.assertTrue(second.reconciled)
        self.run_cron()
        self.assertTrue(first.reconciled)

    def test_mismatching_confirmation_registers_nothing(self):
        payment = self.charge()
        self.run_cron(REQUEST_RESPONSE)
        self.assertEqual(self.approve(payment, amount=1.0), 'review')
        self.run_cron()
        self.assertEqual(self.invoice.amount_residual, 100.0)
        self.assertFalse(self.collections())

    def test_invoice_paid_elsewhere_is_left_for_review_without_a_second_collection(self):
        payment = self.charge()
        self.run_cron(REQUEST_RESPONSE)
        self.invoice._ec_register_collection(self.journal, 100.0, fields.Date.today(), 'Cobro manual')
        self.approve(payment)
        self.run_cron()
        self.assertEqual((payment.state, payment.reconciled), ('review', False))
        self.assertIn('no se registró la cobranza', payment.last_error)
        self.assertEqual(len(self.collections()), 1)

    def test_rejected_credentials_return_to_draft_and_a_retry_follows_the_new_balance(self):
        payment = self.charge()
        self.run_cron(error=ConfigurationError('DEUNA_CREDENTIALS: acceso rechazado'))
        self.assertEqual(payment.state, 'draft')
        self.invoice._ec_register_collection(self.journal, 30.0, fields.Date.today(), 'Abono manual')
        self.assertEqual(self.charge(), payment)
        self.assertEqual((payment.state, payment.amount), ('queued', 70.0))

    def test_blocks_explain_the_next_action_and_create_nothing(self):
        self.provider.collection_journal_id = False
        with self.assertRaisesRegex(ValidationError, 'diario de cobranza'):
            self.invoice.action_deuna_charge()
        self.provider.write({'collection_journal_id': self.journal.id, 'enabled': False})
        with self.assertRaisesRegex(ValidationError, 'DEUNA no está disponible'):
            self.invoice.action_deuna_charge()
        self.provider.enabled = True
        self.invoice.button_draft()
        with self.assertRaisesRegex(ValidationError, 'contabilizada'):
            self.invoice.action_deuna_charge()
        self.assertFalse(self.payments.search_count([('move_id', '=', self.invoice.id)]))

    def test_billing_user_operates_only_through_the_invoice(self):
        biller = new_test_user(self.env, login='deuna_facturacion', groups='base.group_user,account.group_account_invoice')
        outsider = new_test_user(self.env, login='deuna_sin_facturacion', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.invoice.with_user(outsider).action_deuna_charge()
        self.invoice.with_user(biller).action_deuna_charge()
        payment = self.payments.search([('move_id', '=', self.invoice.id)])
        self.assertEqual(payment.state, 'queued')
        self.assertEqual(self.invoice.with_user(biller).ec_deuna_stage, 'queued')
        with self.assertRaises(AccessError):
            payment.with_user(biller).read(['reference'])
        other = posted_invoice(self.env)
        forged = self.payments.with_user(biller).sudo().with_context(_deuna_invoice_operator=True)
        with self.assertRaises(AccessError), self.cr.savepoint():
            forged.create({'move_id': other.id, 'provider_id': self.provider.id})

    def test_amount_and_origin_cannot_be_forced(self):
        with self.assertRaises(AccessError), self.cr.savepoint():
            self.payments.create({'move_id': self.invoice.id, 'provider_id': self.provider.id})
        payment = self.charge()
        with self.assertRaisesRegex(ValidationError, 'saldo pendiente'):
            payment.write({'amount_without_tax': 1.0})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.payments.create({'provider_id': self.provider.id, 'amount_without_tax': 1.0})

    def test_collection_journal_must_belong_to_the_company(self):
        other = self.other_company()
        foreign = self.env['account.journal'].with_company(other).create(
            {'name': 'Banco ajeno', 'type': 'bank', 'code': 'BAJ', 'company_id': other.id})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.provider.collection_journal_id = foreign

    def test_views_expose_the_charge(self):
        arch = self.env['account.move'].get_view(self.env.ref('account.view_move_form').id, 'form')['arch']
        for name in ('action_deuna_charge', 'action_deuna_open', 'action_deuna_check', 'ec_deuna_note'):
            self.assertIn(name, arch)
        self.assertIn('move_id', self.payments.get_view(view_type='form')['arch'])
        self.assertIn('collection_journal_id', self.env['erpec.deuna.provider'].get_view(view_type='form')['arch'])

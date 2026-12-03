"""Aplicaciones, claves, límites y registro idempotente de solicitudes."""
from datetime import timedelta

from odoo import Command, SUPERUSER_ID, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import new_test_user, tagged

from ..models.app import key_digest
from ..models.contract import CheckoutError
from .common import CheckoutCase, body


@tagged('post_install', '-at_install')
class TestIntake(CheckoutCase):
    def error(self, code, status, function, *args):
        with self.assertRaises(CheckoutError) as captured:
            function(*args)
        self.assertEqual((captured.exception.code, captured.exception.status), (code, status))

    def test_new_applications_are_off_and_explain_the_next_action(self):
        app = self.apps.create({'name': 'Vacía', 'code': 'vacia'})
        self.assertFalse(app.enabled)
        self.assertIn('Generar la clave', app.status)
        with self.assertRaisesRegex(ValidationError, 'No se puede activar'), self.cr.savepoint():
            app.enabled = True

    def test_key_is_shown_once_and_only_its_digest_is_kept(self):
        app, token = self.make_app()
        self.assertTrue(token.startswith('skc_'))
        self.assertEqual(app.sudo().key_hash, key_digest(token))
        self.assertNotIn(token, str(app.sudo().read()))
        self.assertEqual(self.apps._authenticate(token), app)
        replacement = app._issue_key()
        self.error('API_KEY_INVALID', 401, self.apps._authenticate, token)
        self.assertEqual(self.apps._authenticate(replacement), app)
        for wrong in (False, '', 'skc_', 'skc_' + 'x' * 43, token.upper(), 'sk_test_x'):
            self.error('API_KEY_INVALID', 401, self.apps._authenticate, wrong)
        app.action_revoke_key()
        self.assertFalse(app.enabled)
        self.error('API_KEY_INVALID', 401, self.apps._authenticate, replacement)

    def test_only_administration_manages_applications_and_orders_are_not_editable(self):
        app, _token = self.make_app()
        order, _repeated = self.receive(app)
        biller = new_test_user(self.env, login='checkout_facturacion', groups='base.group_user,account.group_account_invoice')
        outsider = new_test_user(self.env, login='checkout_interno', groups='base.group_user')
        self.assertEqual(order.with_user(biller).read(['reference'])[0]['reference'], 'PEDIDO-0001')
        with self.assertRaises(AccessError):
            app.with_user(outsider).read(['name'])
        self.assertEqual(app.with_user(biller).read(['name'])[0]['name'], app.name)
        with self.assertRaises(AccessError):
            app.with_user(biller).read(['key_hash'])
        with self.assertRaises(AccessError), self.cr.savepoint():
            app.with_user(biller).write({'enabled': False})
        with self.assertRaises(AccessError):
            app.with_user(biller)._issue_key()
        with self.assertRaises(AccessError):
            order.with_user(outsider).read(['reference'])
        with self.assertRaises(ValidationError), self.cr.savepoint():
            order.write({'state': 'completed'})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.orders.create({'app_id': app.id, 'reference': 'X'})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            order.unlink()
        with self.assertRaises(AccessError), self.cr.savepoint():
            app.write({'key_hash': 'f' * 64})

    def test_same_request_returns_the_same_record_and_different_content_conflicts(self):
        app, _token = self.make_app()
        order, repeated = self.receive(app)
        self.assertEqual((order.state, repeated), ('received', False))
        for key in ('IDEM-PEDIDO-0001', 'OTRA-CLAVE'):
            again, repeated = self.receive(app, body(), key)
            self.assertEqual((again, repeated), (order, True))
        self.error('IDEMPOTENCY_PAYLOAD_CONFLICT', 409, self.receive, app, body(customer__legalName='Otro nombre'))
        self.error('IDEMPOTENCY_PAYLOAD_CONFLICT', 409, self.receive, app, body('PEDIDO-0002'), 'IDEM-PEDIDO-0001')
        self.error('TRANSACTION_ALREADY_RECORDED', 409, self.receive, app,
                   body('PEDIDO-0002', collection__transactionId='TX-PEDIDO-0001'))
        self.error('IDEMPOTENCY_KEY_REQUIRED', 400, self.orders._receive, app, body('PEDIDO-0003'), '', 'c')
        self.assertEqual(self.orders.search_count([('app_id', '=', app.id)]), 1)

    def test_only_a_stopped_request_with_the_same_collection_can_be_corrected(self):
        app, _token = self.make_app()
        order, _repeated = self.receive(app)
        corrected = body(customer__legalName='Nombre corregido')
        order._update({'state': 'blocked'})
        self.error('IDEMPOTENCY_PAYLOAD_CONFLICT', 409, self.receive, app,
                   body(invoice__payments__0__amount=116, collection__amount=116))
        same, repeated = self.receive(app, corrected)
        self.assertEqual((same, repeated, order.state), (order, False, 'received'))
        self.assertEqual(order.payload['customer']['legalName'], 'Nombre corregido')

    def test_applications_are_isolated_between_companies(self):
        first, first_token = self.make_app()
        other = self.env['res.company'].create({'name': 'Otra empresa integrada'})
        self.env = self.env(context=dict(self.env.context, allowed_company_ids=[self.company.id, other.id]))
        second = self.env['erpec.checkout.app'].create({'name': 'De otra empresa', 'code': 'otra', 'company_id': other.id})
        self.assertEqual(self.env['erpec.checkout.app']._authenticate(first_token).company_id, self.company)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.env['erpec.checkout.gateway'].create({'app_id': second.id, 'code': 'pasarela', 'journal_id': self.bank.id})
        order, _repeated = self.receive(first)
        isolated = new_test_user(self.env, login='checkout_otra', groups='base.group_user,account.group_account_invoice',
                                 company_id=other.id, company_ids=[Command.set([other.id])])
        self.assertFalse(self.env['erpec.checkout.order'].with_user(isolated).with_context(
            allowed_company_ids=[other.id]).search([('id', '=', order.id)]))

    def test_disabled_applications_and_rate_limit(self):
        app, _token = self.make_app(enabled=False)
        self.error('APP_DISABLED', 403, app._admit)
        app.write({'enabled': True, 'requests_per_minute': 2})
        app._admit()
        app._admit()
        self.error('RATE_LIMITED', 429, app._admit)
        self.env.cr.execute('UPDATE erpec_checkout_app SET window_start=%s WHERE id=%s',
                            [fields.Datetime.now() - timedelta(minutes=2), app.id])
        app.invalidate_recordset()
        app._admit()
        with self.assertRaises(ValidationError), self.cr.savepoint():
            app.requests_per_minute = 121

    def entitle(self, connections, rate):
        self.env['erpec.tenant.entitlement'].with_user(SUPERUSER_ID)._sync(
            'cliente-sintetico', 'r%d-%d' % (connections, rate),
            {'users': 500, 'max_companies': 50, 'capabilities': ['sales', 'fiscal'],
             'max_connections': connections, 'requests_per_minute': rate}, False)

    def test_contracted_plan_limits_connections_and_rate(self):
        first, _token = self.make_app()
        second, _token = self.make_app(enabled=False)
        self.entitle(1, 1)
        first._admit()
        self.error('RATE_LIMITED', 429, first._admit)
        with self.assertRaisesRegex(ValidationError, 'plan contratado'), self.cr.savepoint():
            second.enabled = True
        self.entitle(0, 0)
        self.error('PLAN_LIMIT', 403, first._admit)
        self.assertIn('plan contratado', first.status)

    def test_authority_and_journal_must_agree(self):
        with self.assertRaisesRegex(ValidationError, 'punto de emisión'), self.cr.savepoint():
            self.make_app(fiscal_authority='erp')
        with self.assertRaisesRegex(ValidationError, 'autoridad fiscal es el ERP'), self.cr.savepoint():
            self.make_app(auto_emit=True)
        with self.assertRaisesRegex(ValidationError, 'un solo impuesto por tarifa'), self.cr.savepoint():
            self.make_app(tax_ids=[Command.set([self.vat15.id, self.make_tax('Otro 15', 15, 'vat15').id])])

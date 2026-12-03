"""Venta, factura y cobranza de un checkout, con autoridad fiscal externa."""
from datetime import date, timedelta
from unittest.mock import patch

from freezegun import freeze_time

from odoo import Command, SUPERUSER_ID, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import new_test_user, tagged

from odoo.addons.erpec_fiscal_connector import connector
from odoo.addons.erpec_fiscal_sri import models as sri_models
from .common import BUYER_RUC, CheckoutCase, body

ACCESS_KEY = '1' * 49


def external(reference='PEDIDO-0001', key=ACCESS_KEY, **changes):
    changes.setdefault('externalDocument', {'number': '001-001-000000045', 'accessKey': key})
    return body(reference, **changes)


@tagged('post_install', '-at_install')
class TestProcessing(CheckoutCase):
    def setUp(self):
        super().setUp()
        self.app, _token = self.make_app()

    def process(self, value=None, app=None, key=None):
        order, _repeated = self.receive(app or self.app, value or external(), key)
        order._process()
        return order

    def counts(self):
        return tuple(self.env[model].search_count([]) for model in ('sale.order', 'account.move', 'account.payment', 'res.partner'))

    def assert_blocked(self, value, message, app=None):
        before = self.counts()
        order = self.process(value, app)
        self.assertEqual(order.state, 'blocked', order.message)
        self.assertRegex(order.message, message)
        self.assertEqual(self.counts(), before, 'un checkout detenido no deja registros a medias')
        self.assertFalse(order.move_id or order.sale_id or order.collection_id or order.partner_id)
        return order

    def test_registers_customer_sale_invoice_and_collection_exactly_once(self):
        order = self.process()
        self.assertEqual(order.state, 'completed', order.message)
        self.assertEqual((order.sale_id.state, order.sale_id.client_order_ref), ('sale', 'PEDIDO-0001'))
        move = order.move_id
        self.assertEqual((move.state, move.journal_id, move.amount_total, move.amount_residual), ('posted', self.sales, 115, 0))
        self.assertEqual(move.ec_fiscal_payment_code, '20')
        self.assertEqual(move.invoice_line_ids.product_id, self.product)
        self.assertEqual((order.collection_id.amount, order.collection_id.journal_id), (115, self.bank))
        self.assertIn('TX-PEDIDO-0001', order.collection_id.memo)
        self.assertNotIn(self.bank.default_account_id, order.collection_id.move_id.line_ids.account_id)
        self.assertEqual((order.partner_id.vat, order.partner_id.company_id, order.partner_id.street),
                         (BUYER_RUC, self.company, 'Dirección sintética 123'))
        self.assertEqual((order.fiscal_state, order.fiscal_number, order.fiscal_access_key), ('received', '001-001-000000045', ACCESS_KEY))
        self.assertIn('no verifica su autorización', order.fiscal_message)
        before = self.counts()
        order._process()
        again = self.process()
        self.assertEqual((again, self.counts()), (order, before))
        with self.assertRaisesRegex(UserError, 'ya registró'):
            order.action_process()

    def test_discounts_keep_the_collected_total(self):
        value = external(invoice__items=[
            {'code': 'A', 'description': 'Con porcentaje exacto', 'quantity': 1, 'unitPrice': 100, 'discount': 10, 'vatRate': 15},
            {'code': 'B', 'description': 'Sin porcentaje exacto', 'quantity': 2, 'unitPrice': 3, 'discount': 1, 'vatRate': 0}],
            invoice__payments__0__amount=107.5, collection__amount=107.5)
        order = self.process(value)
        self.assertEqual(order.state, 'completed', order.message)
        exact, net = order.move_id.invoice_line_ids.sorted('id')
        self.assertEqual((exact.price_unit, exact.discount, exact.price_subtotal), (100, 10, 90))
        self.assertEqual((net.price_unit, net.discount, net.price_subtotal), (2, 0, 4))
        self.assertIn('descuento de 1 por unidad', net.name)
        self.assertEqual(order.move_id.amount_total, 107.5)

    def test_matches_a_service_product_by_code_and_can_invoice_without_sale_order(self):
        coded = self.env['product.product'].create({'name': 'Plan codificado', 'type': 'service', 'invoice_policy': 'order',
                                                    'default_code': 'PLAN-A'})
        self.app.create_sale_order = False
        order = self.process()
        self.assertEqual(order.state, 'completed', order.message)
        self.assertFalse(order.sale_id)
        self.assertEqual(order.move_id.invoice_line_ids.product_id, coded)
        self.assertEqual(order.move_id.ref, 'PEDIDO-0001')

    def test_existing_customer_is_not_overwritten(self):
        partner = self.env['res.partner'].create({'name': 'Nombre propio', 'vat': BUYER_RUC, 'street': 'Calle propia',
                                                  'country_id': self.env.ref('base.ec').id,
                                                  'l10n_latam_identification_type_id': self.env.ref('l10n_ec.ec_ruc').id})
        order = self.process()
        self.assertEqual(order.state, 'completed', order.message)
        self.assertEqual(order.partner_id, partner)
        self.assertEqual((partner.name, partner.street, partner.email), ('Nombre propio', 'Calle propia', 'cliente@example.com'))

    def test_ambiguous_or_inconsistent_customers_are_not_guessed(self):
        values = {'name': 'Duplicado', 'vat': BUYER_RUC, 'country_id': self.env.ref('base.ec').id,
                  'l10n_latam_identification_type_id': self.env.ref('l10n_ec.ec_ruc').id}
        first = self.env['res.partner'].create(values)
        second = self.env['res.partner'].create(values)
        self.assert_blocked(external(), 'varios clientes')
        second.active = False
        first.with_context(no_vat_validation=True).l10n_latam_identification_type_id = self.env.ref('l10n_ec.ec_passport')
        self.assert_blocked(external('PEDIDO-0002', key='2' * 49), 'otro tipo de identificación')
        first.active = False
        self.assert_blocked(external('PEDIDO-0003', key='3' * 49), 'archivado')

    def test_totals_must_match_to_the_cent(self):
        self.assert_blocked(external(invoice__payments__0__amount=115.01, collection__amount=115.01), 'no coincide con lo cobrado')

    def test_unsupported_values_are_blocked_with_the_reason(self):
        self.assert_blocked(external(invoice__items__0__vatRate=12), 'tarifa 12')
        self.assert_blocked(external('P-2', invoice__items__0__unitPrice=100.001), 'decimales en precio')
        self.assert_blocked(external('P-3', invoice__issueDate=str(fields.Date.today() + timedelta(days=3))), 'posterior a hoy')
        self.assert_blocked(body('P-4'), 'envía externalDocument')

    def test_an_origin_that_dates_in_utc_is_registered_with_the_day_in_ecuador(self):
        # 02:00 UTC del día 4 son las 21:00 del día 3 en Ecuador.
        with freeze_time('2026-12-04 02:00:00'):
            order = self.process(external(invoice__issueDate='2026-12-04', collection__paidAt='2026-12-04T02:00:00Z'))
        self.assertEqual(order.state, 'completed', order.message)
        self.assertEqual((order.issue_date, order.paid_on, order.move_id.invoice_date), (date(2026, 12, 3),) * 3)
        with freeze_time('2026-12-04 02:00:00'):
            self.assert_blocked(external('PEDIDO-0002', key='2' * 49, invoice__issueDate='2026-12-05'), 'posterior a hoy')

    def test_the_same_external_document_is_not_sold_twice(self):
        self.assertEqual(self.process().state, 'completed')
        self.assert_blocked(external('PEDIDO-0002'), 'ya está registrado con la referencia PEDIDO-0001')

    def test_configuration_is_fixed_and_the_same_request_reprocessed(self):
        value = external(collection__gateway='nueva')
        order = self.assert_blocked(value, 'no está registrada')
        self.env['erpec.checkout.gateway'].create({'app_id': self.app.id, 'code': 'nueva', 'journal_id': self.bank.id})
        biller = new_test_user(self.env, login='checkout_opera', groups='base.group_user,account.group_account_invoice')
        outsider = new_test_user(self.env, login='checkout_ajeno', groups='base.group_user')
        with self.assertRaises(AccessError):
            order.with_user(outsider).action_process()
        order.with_user(biller).action_process()
        self.assertEqual(order.state, 'completed', order.message)

    def test_a_collection_on_the_bank_account_leaves_nothing_behind(self):
        self.bank.inbound_payment_method_line_ids.payment_account_id = self.bank.default_account_id
        self.assert_blocked(external(), 'pagos pendientes')

    def test_internal_errors_are_blocked_with_the_correlation_and_without_details(self):
        with patch.object(type(self.env['erpec.checkout.order']), '_resolve_partner', side_effect=RuntimeError('detalle interno')):
            order = self.assert_blocked(external(), 'Error interno')
        self.assertIn(order.correlation_id, order.message)
        self.assertNotIn('detalle interno', order.message)

    def sales_rows(self):
        # El plan sin ventas niega incluso la lectura con sudo; se cuenta en la base.
        self.env.cr.execute('SELECT count(*) FROM sale_order')
        return self.env.cr.fetchone()[0]

    def test_plan_without_sales_blocks_without_partial_records(self):
        users = self.env['res.users'].sudo().search_count([('active', '=', True), ('share', '=', False), ('id', '!=', SUPERUSER_ID)])
        self.env['erpec.tenant.entitlement'].with_user(SUPERUSER_ID)._sync(
            'cliente-sintetico', 'sin-ventas', {'users': users + 5, 'max_companies': 50, 'capabilities': [],
                                                'max_connections': 1, 'requests_per_minute': 10}, False)
        order, _repeated = self.receive(self.app, external())
        before = self.sales_rows()
        order._process()
        self.assertEqual(order.state, 'blocked')
        self.assertIn('no está contratado', order.message)
        self.assertFalse(order.move_id or order.sale_id)
        self.assertEqual(self.sales_rows(), before)

    def test_the_erp_never_becomes_a_second_authority_for_an_external_document(self):
        order = self.process()
        move = order.move_id
        with self.assertRaisesRegex(UserError, 'emitió el sistema de origen|autoridad fiscal es el ERP'):
            order.action_emit()
        with self.assertRaisesRegex(ValidationError, 'sistema de origen'), self.cr.savepoint():
            self.env['erpec.fiscal.emission'].with_context(_fiscal_sri_internal=sri_models._INTERNAL).create({'move_id': move.id})
        with self.assertRaisesRegex(ValidationError, 'sistema de origen'), self.cr.savepoint():
            self.env['erpec.fiscal.job'].with_context(_fiscal_internal=connector._INTERNAL).create({'move_id': move.id})
        reversal = self.env['account.move'].create({
            'move_type': 'out_refund', 'partner_id': move.partner_id.id, 'journal_id': self.sales.id,
            'reversed_entry_id': move.id, 'invoice_line_ids': [Command.create({'name': 'Anulación', 'price_unit': 1})]})
        with self.assertRaisesRegex(ValidationError, 'sistema de origen'):
            reversal._check_checkout_authority()
        self.assertFalse(move.ec_fiscal_emission_ids or move.ec_fiscal_job_ids)

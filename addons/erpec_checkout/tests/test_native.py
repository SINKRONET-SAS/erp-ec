"""Autoridad fiscal del ERP: emisión propia con certificado sintético y SRI simulado (nunca el servicio real)."""
import base64
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from odoo.addons.erpec_fiscal_native.tests.test_xades import ISSUER_RUC, P12_PASSWORD, _build_certificate
from odoo.addons.erpec_fiscal_sri import sri_client
from .common import BUYER_RUC, CheckoutCase, body


@tagged('post_install', '-at_install')
class TestNativeAuthority(CheckoutCase):
    def setUp(self):
        super().setUp()
        self.env.user.write({'groups_id': [Command.link(self.env.ref('account.group_account_user').id)]})
        self.company.write({'country_id': self.env.ref('base.ec').id})
        self.company._onchange_country_id()
        self.company.with_context(no_vat_validation=True).write({
            'vat': ISSUER_RUC, 'street': 'Matriz de ensayo', 'ec_native_ordinary': True, 'ec_native_accounting': 'SI'})
        point = self.env['erpec.fiscal.point'].create({
            'establishment': '001', 'establishment_name': 'Matriz', 'establishment_address': 'Av. Principal 123',
            'emission': '009', 'name': 'Caja integraciones'})
        self.journal = point.journal_ids
        p12, _key, _cert, _now = _build_certificate()
        self.certificate = self.env['erpec.fiscal.certificate'].sudo().create({
            'company_id': self.company.id, 'p12_file': base64.b64encode(p12), 'p12_password': P12_PASSWORD.decode()})
        self.certificate.action_verify()
        self.app, _token = self.make_app(fiscal_authority='erp', journal_id=self.journal.id)

    def process(self, value=None, app=None):
        order, _repeated = self.receive(app or self.app, value or body())
        order._process()
        return order

    def authorized(self, emission):
        key = emission.access_key
        xml = ('<factura id="comprobante" version="2.1.0"><infoTributaria><claveAcceso>' + key +
               '</claveAcceso></infoTributaria><infoFactura><importeTotal>115.00</importeTotal>'
               '<totalSinImpuestos>100.00</totalSinImpuestos><totalDescuento>0.00</totalDescuento>'
               '<razonSocialComprador>Cliente sintético integrado</razonSocialComprador>'
               '<identificacionComprador>' + BUYER_RUC + '</identificacionComprador>'
               '<direccionComprador>Dirección sintética 123</direccionComprador><fechaEmision>01/12/2026</fechaEmision>'
               '<propina>0.00</propina><totalConImpuestos/><pagos><pago><formaPago>20</formaPago><total>115.00</total></pago></pagos>'
               '</infoFactura><detalles/></factura>')
        return {'comprobante': xml.encode('utf-8'), 'numero': key, 'fecha': '2026-12-01T10:00:00-05:00'}

    def test_registration_and_emission_are_separate_steps_with_derived_state(self):
        order = self.process()
        self.assertEqual(order.state, 'completed', order.message)
        move = order.move_id
        self.assertTrue(move.l10n_latam_document_number.startswith('001-009-'), move.l10n_latam_document_number)
        self.assertEqual(move.l10n_latam_document_type_id, self.env.ref('l10n_ec.ec_dt_01'))
        self.assertFalse(move.ec_fiscal_emission_ids)
        self.assertEqual((order.fiscal_state, order.fiscal_access_key), ('received', False))
        order.action_emit()
        emission = move.ec_fiscal_emission_ids
        self.assertEqual((len(emission), order.fiscal_state, order.fiscal_access_key), (1, 'invoice_requested', emission.access_key))
        self.assertIn('todavía no está autorizada', order.fiscal_message)
        order.action_emit()
        self.assertEqual(move.ec_fiscal_emission_ids, emission)
        with patch.object(sri_client, 'enviar_recepcion', return_value=('RECIBIDA', [])):
            emission.action_process()
        self.assertEqual(order.fiscal_state, 'invoice_requested')
        emission._save(next_attempt=False)
        with patch.object(sri_client, 'consultar_autorizacion', return_value=('AUTORIZADO', self.authorized(emission), [])):
            emission.action_process()
        order.invalidate_recordset()
        self.assertEqual(order.fiscal_state, 'invoice_authorized')
        self.assertIn('pruebas', order.fiscal_message)

    def test_automatic_emission_only_queues_it(self):
        self.app.auto_emit = True
        order = self.process()
        self.assertEqual((order.state, order.fiscal_state), ('completed', 'invoice_requested'), order.message)
        self.assertEqual(order.move_id.ec_fiscal_emission_ids.state, 'signed')

    def test_a_failed_emission_keeps_sale_invoice_and_collection(self):
        self.app.auto_emit = True
        self.certificate.write({'verified': False})
        order = self.process()
        self.assertEqual((order.state, order.fiscal_state), ('completed', 'received'), order.message)
        self.assertIn('certificado', order.message)
        self.assertEqual((order.move_id.state, order.move_id.amount_residual), ('posted', 0))
        self.certificate.action_verify()
        order.action_emit()
        self.assertEqual(order.fiscal_state, 'invoice_requested')

    def test_values_outside_the_native_scope_are_not_emitted(self):
        passport = body('P-1', customer__identificationType='06', customer__identification='AB123456')
        for value, message in ((passport, 'RUC o cédula'),
                               (body('P-2', invoice__payments__0__method='99'), 'formas de pago SRI'),
                               (body('P-3', externalDocument={'number': '001-001-000000001', 'accessKey': '4' * 49}), 'una sola autoridad')):
            before = self.env['account.move'].search_count([])
            order = self.process(value)
            self.assertEqual(order.state, 'blocked')
            self.assertIn(message, order.message)
            self.assertEqual(self.env['account.move'].search_count([]), before)

    def test_a_journal_without_emission_point_cannot_use_erp_authority(self):
        with self.assertRaisesRegex(ValidationError, 'punto de emisión'), self.cr.savepoint():
            self.make_app(fiscal_authority='erp')

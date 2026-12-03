"""Autoridad fiscal del ERP: emisión propia con certificado sintético y SRI simulado (nunca el servicio real)."""
from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from odoo.addons.erpec_fiscal_sri import sri_client
from .common import CheckoutCase, body


@tagged('post_install', '-at_install')
class TestNativeAuthority(CheckoutCase):
    def setUp(self):
        super().setUp()
        self.journal = self.prepare_native()
        self.app, _token = self.make_app(fiscal_authority='erp', journal_id=self.journal.id)

    def process(self, value=None, app=None):
        order, _repeated = self.receive(app or self.app, value or body())
        order._process()
        return order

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
        with patch.object(sri_client, 'consultar_autorizacion', return_value=('AUTORIZADO', self.authorized_response(emission), [])):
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

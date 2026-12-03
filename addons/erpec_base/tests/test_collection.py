"""Registro único de cobranza: asiento contra la cuenta de pagos pendientes y límites de importe."""
from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class CollectionCase(TransactionCase):
    def setUp(self):
        super().setUp()
        self.journal = self.env['account.journal'].create({'name': 'Banco de cobros sintético', 'type': 'bank', 'code': 'BCOB'})
        partner = self.env['res.partner'].create({'name': 'Cliente sintético de cobranza'})
        self.invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': partner.id, 'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({'name': 'Servicio', 'quantity': 1, 'price_unit': 100, 'tax_ids': []})]})
        self.invoice.action_post()

    def collect(self, amount, journal=None):
        return self.invoice._ec_register_collection(journal or self.journal, amount, fields.Date.today(), 'REF-SINTETICA')

    def test_full_collection_settles_the_invoice_with_an_entry_outside_the_bank_account(self):
        payment = self.collect(100)
        self.assertEqual(self.invoice.amount_residual, 0)
        self.assertEqual(payment.journal_id, self.journal)
        self.assertTrue(payment.move_id)
        self.assertEqual(payment.memo, 'REF-SINTETICA')
        self.assertNotIn(self.journal.default_account_id, payment.move_id.line_ids.account_id,
                         'el cobro de pasarela no es un depósito bancario')

    def test_partial_collection_keeps_the_balance(self):
        self.collect(40)
        self.assertEqual(self.invoice.amount_residual, 60)

    def test_rejects_excess_zero_negative_and_foreign_journals(self):
        for amount in (100.01, 0, -1):
            with self.assertRaises(ValidationError, msg=str(amount)), self.cr.savepoint():
                self.collect(amount)
        sales = self.env['account.journal'].search([('type', '=', 'sale'), ('company_id', '=', self.env.company.id)], limit=1)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.collect(100, sales)
        self.assertEqual(self.invoice.amount_residual, 100)

    def test_rejects_a_method_that_posts_straight_to_the_bank_account(self):
        self.journal.inbound_payment_method_line_ids.payment_account_id = self.journal.default_account_id
        with self.assertRaisesRegex(ValidationError, 'pagos pendientes'), self.cr.savepoint():
            self.collect(100)

    def test_draft_invoice_is_rejected(self):
        self.invoice.button_draft()
        with self.assertRaises(ValidationError):
            self.collect(100)

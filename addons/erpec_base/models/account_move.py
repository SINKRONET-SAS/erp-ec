"""Registro único de cobros de pasarela y de integraciones sobre facturas de cliente."""
from odoo import models
from odoo.exceptions import ValidationError


class Move(models.Model):
    _inherit = 'account.move'

    def _ec_register_collection(self, journal, amount, date, memo):
        """Registra un cobro sobre una factura de cliente contabilizada y lo concilia con ella.

        Usa el asistente nativo de pagos, así que el cobro genera su asiento contra la cuenta de pagos pendientes (la
        del método de cobro del diario o la predeterminada de la empresa): cobrar por una pasarela todavía no es un
        depósito bancario.
        """
        self.ensure_one()
        if self.move_type != 'out_invoice' or self.state != 'posted':
            raise ValidationError('El cobro requiere una factura de cliente contabilizada.')
        if journal.company_id != self.company_id or journal.type not in ('bank', 'cash'):
            raise ValidationError('Selecciona un diario de banco o caja de la misma empresa para registrar el cobro.')
        if self.currency_id.compare_amounts(amount, 0) <= 0 or self.currency_id.compare_amounts(amount, self.amount_residual) > 0:
            raise ValidationError('El importe cobrado debe ser positivo y no superar el saldo pendiente de la factura.')
        wizard = self.env['account.payment.register'].with_context(active_model='account.move', active_ids=self.ids).create({
            'journal_id': journal.id, 'currency_id': self.currency_id.id, 'amount': amount, 'payment_date': date,
            'communication': memo})
        account = wizard.payment_method_line_id.payment_account_id
        if journal.type == 'bank' and account and account == journal.default_account_id:
            raise ValidationError('El método de cobro del diario %s apunta a la cuenta bancaria. Usa una cuenta de pagos '
                                  'pendientes: el cobro de la pasarela aún no está depositado.' % journal.display_name)
        payments = wizard._create_payments()
        if not payments.move_id:
            raise ValidationError('El cobro no generó asiento contable. Revisa la cuenta de pagos pendientes del diario %s.'
                                  % journal.display_name)
        return payments

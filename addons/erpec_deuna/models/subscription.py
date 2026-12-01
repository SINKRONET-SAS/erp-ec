"""Autoridad de cobro DEUNA en el contrato: un contrato tiene un solo cobrador."""
from odoo import fields, models
from odoo.exceptions import ValidationError


class Subscription(models.Model):
    _inherit = 'erpec.subscription'
    billing_owner = fields.Selection(selection_add=[('deuna_test', 'DEUNA')],
                                     ondelete={'deuna_test': lambda records: records._prevent_deuna_uninstall()})

    def _prevent_deuna_uninstall(self):
        if self:
            raise ValidationError('Conserva los contratos con pagos DEUNA: archiva su evidencia antes de retirar la integración.')

    def action_activate(self):
        self._lock_organization()
        if self.billing_owner == 'deuna_test':
            payment = self.env['erpec.deuna.payment'].search([('subscription_id', '=', self.id), ('state', '=', 'approved')], limit=1)
            if not payment or payment.contract_digest != payment._contract_digest():
                raise ValidationError('Este contrato requiere un pago confirmado por DEUNA y conciliado con sus condiciones.')
        return super().action_activate()

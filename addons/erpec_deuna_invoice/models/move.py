"""Acciones DEUNA en la factura de cliente para quienes facturan; la configuración privada sigue en administración."""
from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .payment import INVOICE_OPERATOR, OPERATOR_KEY

NOTES = {
    'draft': 'DEUNA: el cobro no se envió. Revisa la configuración y vuelve a pulsar «Cobrar con DEUNA».',
    'queued': 'DEUNA: preparando el cobro. Actualiza la factura en un minuto para abrir el pago.',
    'prepared': 'DEUNA: enlace listo. Usa «Abrir pago DEUNA» y compártelo con quien paga.',
    'confirming': 'DEUNA: confirmando el pago con el servicio. No pidas otro pago.',
    'approved': 'DEUNA: pago confirmado; el registro de la cobranza está en cola.',
    'review': 'DEUNA: revisión necesaria. Administración debe revisarlo en ERP EC > Pagos DEUNA; no pidas otro pago.',
    'applied': 'DEUNA: pago confirmado y cobranza registrada.',
}


class Move(models.Model):
    _inherit = 'account.move'

    ec_deuna_payment_ids = fields.One2many('erpec.deuna.payment', 'move_id', string='Cobros DEUNA', copy=False,
                                           groups='base.group_system')
    ec_deuna_offered = fields.Boolean(compute='_compute_ec_deuna', compute_sudo=True)
    ec_deuna_stage = fields.Char(compute='_compute_ec_deuna', compute_sudo=True)
    ec_deuna_note = fields.Char(string='Estado DEUNA', compute='_compute_ec_deuna', compute_sudo=True)

    @api.depends('state', 'move_type', 'currency_id', 'company_id', 'ec_deuna_payment_ids.state', 'ec_deuna_payment_ids.reconciled')
    def _compute_ec_deuna(self):
        providers = self.env['erpec.deuna.provider'].sudo().search([('company_id', 'in', self.company_id.ids)])
        for move in self:
            payment = move.sudo().ec_deuna_payment_ids[:1]
            applies = move.move_type == 'out_invoice' and move.state == 'posted' and move.currency_id.name == 'USD'
            stage = 'applied' if payment.state == 'approved' and payment.reconciled else payment.state or 'none'
            move.ec_deuna_offered = bool(payment) or (applies and move.company_id in providers.company_id)
            move.ec_deuna_stage = stage
            move.ec_deuna_note = NOTES.get(stage, False)

    def _deuna_problem(self):
        """Motivo por el que la factura no admite un cobro DEUNA, o False."""
        self.ensure_one()
        if self.move_type != 'out_invoice' or self.state != 'posted':
            return 'Se requiere una factura de cliente contabilizada.'
        if self.currency_id.name != 'USD':
            return 'DEUNA solo cobra facturas en USD.'
        if self.currency_id.compare_amounts(self.amount_residual, 0) <= 0:
            return 'La factura no tiene saldo pendiente.'
        return False

    def _deuna_amount(self):
        self.ensure_one()
        return round(self.amount_residual, 2)

    def _deuna_payments(self):
        """Comprueba el permiso sobre la factura y devuelve el modelo de cobros habilitado para operar solo esta acción."""
        self.ensure_one()
        if not self.env.user.has_group('account.group_account_invoice'):
            raise AccessError('Solo facturación o contabilidad puede cobrar con DEUNA.')
        self.check_access('write')
        return self.env['erpec.deuna.payment'].sudo().with_context(**{OPERATOR_KEY: INVOICE_OPERATOR})

    def _deuna_current(self):
        payments = self._deuna_payments()
        payment = payments.search([('move_id', '=', self.id)], limit=1)
        if not payment:
            raise ValidationError('Esta factura no tiene un cobro DEUNA.')
        return payment

    def action_deuna_charge(self):
        self.ensure_one()
        payments = self._deuna_payments()
        problem = self._deuna_problem()
        if problem:
            raise ValidationError(problem)
        provider = self.env['erpec.deuna.provider'].sudo().search([('company_id', '=', self.company_id.id)], limit=1)
        if not provider.available:
            raise ValidationError('DEUNA no está disponible: %s' % (
                provider.status or 'administración debe configurar el canal en ERP EC > Configurar DEUNA.'))
        if not provider.collection_journal_id:
            raise ValidationError('Falta el diario de cobranza: administración debe elegirlo en ERP EC > Configurar DEUNA.')
        payment = payments.search([('move_id', '=', self.id)], limit=1)
        if not payment:
            payment = payments.create({'move_id': self.id, 'provider_id': provider.id})
        elif payment.state == 'draft':
            payment._update({'amount_without_tax': self._deuna_amount()})
        else:
            raise ValidationError('Esta factura ya tiene un cobro DEUNA; consúltalo en lugar de generar otro.')
        payment.action_prepare()
        return True

    def action_deuna_open(self):
        return self._deuna_current().action_open_checkout()

    def action_deuna_check(self):
        return self._deuna_current().action_check()

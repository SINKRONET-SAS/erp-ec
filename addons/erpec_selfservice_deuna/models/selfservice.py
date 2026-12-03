"""Añade DEUNA como canal del autoservicio sin que `erpec_selfservice` dependa de `erpec_deuna`."""
from odoo import api, fields, models


class SelfserviceRequest(models.Model):
    _inherit = 'erpec.selfservice.request'
    gateway = fields.Selection(selection_add=[('deuna', 'DEUNA')], ondelete={'deuna': 'set default'})
    deuna_payment_id = fields.Many2one('erpec.deuna.payment', readonly=True, copy=False, string='Pago DEUNA')

    @api.depends('deuna_payment_id.state', 'deuna_payment_id.reconciled')
    def _compute_state(self):
        return super()._compute_state()

    @api.model
    def _payment_channels(self, company):
        channels = super()._payment_channels(company)
        provider = self.env['erpec.deuna.provider'].sudo().search([('company_id', '=', company.id)], limit=1)
        available = bool(provider) and provider.available
        reason = False if available else ('DEUNA no está disponible en este momento. Elige otro canal o inténtalo más tarde.')
        return channels + [{'code': 'deuna', 'label': 'DEUNA', 'available': available, 'reason': reason}]

    def gateway_payment(self):
        self.ensure_one()
        return self.deuna_payment_id if self.gateway == 'deuna' else super().gateway_payment()

    def gateway_label(self):
        return 'DEUNA' if self.gateway == 'deuna' else super().gateway_label()

    def gateway_checkout_path(self):
        return '/payment/deuna/checkout/' + self.deuna_payment_id.reference if self.gateway == 'deuna' else super().gateway_checkout_path()

    def _gateway_billing_owner(self, gateway):
        return 'deuna_test' if gateway == 'deuna' else super()._gateway_billing_owner(gateway)

    def _open_gateway_payment(self, gateway, contract, quote):
        if gateway != 'deuna':
            return super()._open_gateway_payment(gateway, contract, quote)
        provider = self.env['erpec.deuna.provider'].search([('company_id', '=', self.env.company.id)], limit=1)
        payment = self.env['erpec.deuna.payment'].create({
            'subscription_id': contract.id, 'provider_id': provider.id,
            'amount_without_tax': quote['untaxed'] if not quote['tax'] else 0,
            'amount_with_tax': quote['untaxed'] if quote['tax'] else 0, 'tax': quote['tax']})
        return 'deuna_payment_id', payment


class Payment(models.Model):
    _inherit = 'erpec.deuna.payment'

    def _return_link(self):
        self.ensure_one()
        if self.env['erpec.selfservice.request'].sudo().search_count([('deuna_payment_id', '=', self.id)]):
            return '/mi-servicio', 'Volver a mi servicio'
        return super()._return_link()

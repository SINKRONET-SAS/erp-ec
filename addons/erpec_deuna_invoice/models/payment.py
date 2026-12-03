"""Cobro DEUNA con origen en una factura de cliente: mismo cliente HTTP, estados, cola y webhook que los contratos."""
import hashlib
import json
import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.addons.erpec_deuna.models import contract

_logger = logging.getLogger(__name__)
# Testigo que solo crean las acciones de la factura, después de comprobar el permiso sobre ella. No se puede enviar por RPC.
OPERATOR_KEY = '_deuna_invoice_operator'
INVOICE_OPERATOR = object()


class Payment(models.Model):
    _inherit = 'erpec.deuna.payment'

    subscription_id = fields.Many2one(required=False)
    move_id = fields.Many2one('account.move', string='Factura', readonly=True, copy=False, index=True, ondelete='restrict')
    collection_id = fields.Many2one('account.payment', string='Cobro contable', readonly=True, copy=False, ondelete='restrict')
    _sql_constraints = [('invoice_payment_unique', 'unique(move_id)', 'Esta factura ya tiene un cobro DEUNA.')]

    @api.constrains('subscription_id', 'move_id')
    def _check_single_source(self):
        for record in self:
            if bool(record.subscription_id) == bool(record.move_id):
                raise ValidationError('El cobro DEUNA tiene un único origen: un contrato o una factura.')

    @api.depends('subscription_id.company_id', 'move_id.company_id')
    def _compute_company_id(self):
        invoices = self.filtered('move_id')
        for record in invoices:
            record.company_id = record.move_id.company_id
        super(Payment, self - invoices)._compute_company_id()

    def _check_operator(self):
        if self.env.context.get(OPERATOR_KEY) is INVOICE_OPERATOR and all(record.move_id for record in self):
            return
        super()._check_operator()

    @api.model
    def _creation_values(self, values):
        if not values.get('move_id'):
            return super()._creation_values(values)
        if self.env.context.get(OPERATOR_KEY) is not INVOICE_OPERATOR:
            raise AccessError('El cobro de una factura se inicia desde la propia factura.')
        if set(values) - {'move_id', 'provider_id'}:
            raise AccessError('No se permite fijar el importe, el estado o los identificadores del cobro de una factura.')
        move = self.env['account.move'].browse(values['move_id']).exists()
        provider = self.env['erpec.deuna.provider'].browse(values.get('provider_id')).exists()
        if not move or not provider or provider.company_id != move.company_id:
            raise ValidationError('Usa la configuración DEUNA de la misma empresa de la factura.')
        problem = move._deuna_problem()
        if problem:
            raise ValidationError(problem)
        return dict(values, company_id=move.company_id.id, amount_without_tax=move._deuna_amount(), amount_with_tax=0, tax=0)

    def write(self, values):
        if set(values) & {'amount_without_tax', 'amount_with_tax', 'tax'} and any(record.move_id for record in self):
            raise ValidationError('El importe del cobro de una factura es su saldo pendiente; no se edita.')
        return super().write(values)

    def _source_lock_target(self):
        return ('account_move', self.move_id.id) if self.move_id else super()._source_lock_target()

    def _contract_digest(self):
        if not self.move_id:
            return super()._contract_digest()
        move = self.move_id
        move.invalidate_recordset()
        data = [move.company_id.id, move.id, move.name, move.partner_id.id, move.currency_id.name,
                contract.cents(round(move.amount_total, 2))]
        return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()

    def _charge_problem(self):
        if not self.move_id:
            return super()._charge_problem()
        problem = self.move_id._deuna_problem()
        if not problem and contract.cents(self.move_id._deuna_amount()) != self._amount_cents():
            problem = 'El saldo de la factura ya no coincide con el importe del cobro.'
        return problem

    def _charge_detail(self):
        return 'SK ERP factura %d' % self.move_id.id if self.move_id else super()._charge_detail()

    def _return_link(self):
        if self.move_id:
            # Sin testigo de acceso: el portal exige iniciar sesión para ver la factura.
            return '/my/invoices/%d' % self.move_id.id, 'Volver a la factura'
        return super()._return_link()

    def _reconcile(self):
        if self.move_id and self.state == 'approved' and not self.reconciled:
            problem = self._charge_problem()
            if not problem and self._contract_digest() != self.contract_digest:
                problem = 'La factura cambió después de enviar el cobro.'
            if problem:
                # DEUNA recibió dinero que la factura ya no admite: no se registra nada y queda para revisión humana.
                self._update({'state': 'review', 'last_error': 'DEUNA confirmó el pago pero no se registró la cobranza. %s '
                                                               'Concilia manualmente; no pidas otro pago.' % problem})
                _logger.warning('Cobro DEUNA sin aplicar code=DEUNA_INVOICE_CONFLICT status=409 correlationId=%s userId=%s',
                                self.reference, self.env.uid)
                return
        return super()._reconcile()

    def _settle(self):
        if not self.move_id:
            return super()._settle()
        journal = self.provider_id.collection_journal_id
        if not journal:
            raise ValidationError('Configura el diario de cobranza de facturas en ERP EC > Configurar DEUNA.')
        payment = self.move_id._ec_register_collection(journal, self.amount, fields.Date.context_today(self),
                                                       'DEUNA %s %s' % (self.reference, self.transaction_id or ''))
        self._update({'collection_id': payment.id})

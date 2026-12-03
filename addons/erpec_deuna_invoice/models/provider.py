"""Diario donde se registran los cobros de facturas confirmados por DEUNA."""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class Provider(models.Model):
    _inherit = 'erpec.deuna.provider'

    collection_journal_id = fields.Many2one(
        'account.journal', string='Diario de cobranza de facturas', ondelete='restrict', copy=False,
        domain="[('type', 'in', ['bank', 'cash']), ('company_id', '=', company_id)]",
        help='Banco o caja donde se registra el cobro confirmado. El asiento queda en la cuenta de pagos pendientes hasta '
             'conciliar el depósito de DEUNA.')

    @api.constrains('collection_journal_id', 'company_id')
    def _check_collection_journal(self):
        for record in self:
            journal = record.collection_journal_id
            if journal and (journal.company_id != record.company_id or journal.type not in ('bank', 'cash')):
                raise ValidationError('El diario de cobranza debe ser de banco o caja de la misma empresa.')

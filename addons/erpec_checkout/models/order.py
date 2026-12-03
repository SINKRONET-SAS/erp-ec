"""Bandeja durable de cobros externos: cada solicitud se registra una sola vez y conserva su contenido."""
import logging

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from . import contract
from .contract import CheckoutError

_logger = logging.getLogger(__name__)
_INTERNAL = object()


class Order(models.Model):
    _name = 'erpec.checkout.order'
    _description = 'Checkout externo registrado'
    _rec_name = 'reference'
    _order = 'id desc'

    app_id = fields.Many2one('erpec.checkout.app', string='Aplicación', required=True, readonly=True, ondelete='restrict')
    company_id = fields.Many2one(related='app_id.company_id', store=True, index=True, string='Empresa')
    reference = fields.Char('Referencia externa', required=True, readonly=True)
    idempotency_key = fields.Char('Clave de idempotencia', required=True, readonly=True)
    correlation_id = fields.Char('Correlación', required=True, readonly=True)
    digest = fields.Char('Huella del contenido', required=True, readonly=True)
    payload = fields.Json('Solicitud conservada', readonly=True)
    fiscal_authority = fields.Selection([('erp', 'ERP EC'), ('external', 'Sistema de origen')], string='Autoridad fiscal',
                                        required=True, readonly=True)
    gateway = fields.Char('Pasarela', required=True, readonly=True)
    transaction_id = fields.Char('Transacción de la pasarela', required=True, readonly=True)
    currency_id = fields.Many2one('res.currency', required=True, readonly=True,
                                  default=lambda self: self.env.ref('base.USD'))
    amount = fields.Monetary('Importe cobrado', currency_field='currency_id', readonly=True)
    state = fields.Selection([('received', 'Recibida'), ('blocked', 'Requiere revisión'), ('completed', 'Venta y cobro registrados')],
                             string='Estado', default='received', required=True, readonly=True)
    message = fields.Text('Estado y siguiente acción', readonly=True)
    _sql_constraints = [
        ('reference_unique', 'unique(app_id,reference)', 'La referencia externa ya está registrada.'),
        ('idempotency_unique', 'unique(app_id,idempotency_key)', 'La clave de idempotencia ya está registrada.'),
        ('transaction_unique', 'unique(app_id,gateway,transaction_id)', 'La transacción de la pasarela ya está registrada.'),
    ]

    @api.model_create_multi
    def create(self, values_list):
        if self.env.context.get('_checkout_internal') is not _INTERNAL:
            raise ValidationError('Los checkouts se registran por la interfaz de integración.')
        return super().create(values_list)

    def write(self, values):
        if self.env.context.get('_checkout_internal') is not _INTERNAL:
            raise ValidationError('La bandeja de checkouts se actualiza mediante sus acciones.')
        return super().write(values)

    def unlink(self):
        raise ValidationError('Conserva la solicitud recibida para conciliación y auditoría.')

    def _update(self, values):
        return self.with_context(_checkout_internal=_INTERNAL).write(values)

    def _data(self):
        """Datos normalizados de la solicitud conservada."""
        self.ensure_one()
        return contract.parse(self.payload, self.app_id.contract_profile)

    @api.model
    def _receive(self, app, body, idempotency_key, correlation):
        """Registra una solicitud de la aplicación autenticada. Devuelve (solicitud, repetida).

        La misma referencia con el mismo contenido devuelve el registro existente. Con otro contenido es un conflicto,
        salvo la corrección de una solicitud detenida sin efectos que conserve pasarela, transacción e importe.
        """
        if not isinstance(idempotency_key, str) or not contract.IDEMPOTENCY_RE.fullmatch(idempotency_key):
            raise CheckoutError('IDEMPOTENCY_KEY_REQUIRED', 'Envía el encabezado Idempotency-Key (1 a 128 caracteres visibles).', 400)
        data = contract.parse(body, app.contract_profile)
        digest = contract.digest(body)
        collection = data['collection']
        app._serialize()
        orders = self.sudo()
        found = orders.search([('app_id', '=', app.id), '|', ('reference', '=', data['reference']),
                               ('idempotency_key', '=', idempotency_key)])
        values = {'idempotency_key': idempotency_key, 'digest': digest, 'payload': body, 'gateway': collection['gateway'],
                  'transaction_id': collection['transaction_id'], 'amount': collection['amount_cents'] / 100}
        if found:
            same_reference = len(found) == 1 and found.reference == data['reference']
            if same_reference and found.digest == digest:
                return found, True
            if not (same_reference and found.state == 'blocked' and found.gateway == collection['gateway']
                    and found.transaction_id == collection['transaction_id']
                    and found.currency_id.compare_amounts(found.amount, values['amount']) == 0):
                raise CheckoutError('IDEMPOTENCY_PAYLOAD_CONFLICT',
                                    'La referencia o la Idempotency-Key ya existen con un contenido diferente.', 409)
            found._update(dict(values, state='received', message='Solicitud corregida por el origen; pendiente de registrar.'))
            return found, False
        if orders.search_count([('app_id', '=', app.id), ('gateway', '=', collection['gateway']),
                                ('transaction_id', '=', collection['transaction_id'])]):
            raise CheckoutError('TRANSACTION_ALREADY_RECORDED',
                                'La transacción de la pasarela ya está registrada con otra referencia.', 409)
        created = orders.with_context(_checkout_internal=_INTERNAL).create(dict(
            values, app_id=app.id, reference=data['reference'], correlation_id=correlation,
            fiscal_authority=app.fiscal_authority, message='Solicitud recibida; pendiente de registrar.'))
        # El registro se devuelve sin la marca interna: quien lo reciba no puede escribirlo directamente.
        order = orders.browse(created.id)
        _logger.info('Checkout recibido code=CHECKOUT_RECEIVED status=202 correlationId=%s userId=%s app=%s',
                     correlation, self.env.uid, app.code)
        return order, False

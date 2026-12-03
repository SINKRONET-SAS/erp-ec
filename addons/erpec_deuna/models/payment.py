"""Pago DEUNA por contrato: preparación en cola, confirmación solo con `payment/info` y conciliación idempotente."""
import logging
import uuid
from datetime import timedelta

from psycopg2 import errors as pg_errors
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.addons.erpec_suite.models.commercial import administrator

from . import contract
from .provider import ConfigurationError, OPEN_STATES, RETURN_PATH

_logger = logging.getLogger(__name__)
POLL_WINDOW = timedelta(hours=24)  # Ventana local de consulta de cobros preparados sin notificación.
MAX_ATTEMPTS = 3


class Payment(models.Model):
    _name = 'erpec.deuna.payment'
    _description = 'Pago y conciliación DEUNA'
    _rec_name = 'reference'
    _order = 'id desc'
    company_id = fields.Many2one('res.company', compute='_compute_company_id', store=True, readonly=True, string='Organización')
    subscription_id = fields.Many2one('erpec.subscription', required=True, ondelete='restrict', string='Contrato')
    provider_id = fields.Many2one('erpec.deuna.provider', required=True, ondelete='restrict', string='Configuración DEUNA')
    reference = fields.Char('Referencia interna', readonly=True, copy=False, index=True)
    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.ref('base.USD'), required=True, readonly=True)
    amount_without_tax = fields.Monetary('Base sin impuesto', currency_field='currency_id')
    amount_with_tax = fields.Monetary('Base gravada, sin impuesto', currency_field='currency_id')
    tax = fields.Monetary('Impuesto', currency_field='currency_id')
    amount = fields.Monetary('Total USD', compute='_compute_amount', store=True, currency_field='currency_id')
    state = fields.Selection([
        ('draft', 'Borrador'), ('queued', 'Preparación en cola'), ('prepared', 'Listo para pagar'),
        ('confirming', 'Confirmación pendiente'), ('approved', 'Aprobado'), ('review', 'Revisión necesaria'),
    ], default='draft', required=True, readonly=True, string='Estado del pago')
    checkout_url = fields.Char(readonly=True, copy=False, groups='base.group_system')
    transaction_id = fields.Char('ID de transacción de DEUNA', readonly=True, copy=False)
    contract_digest = fields.Char(readonly=True, copy=False, groups='base.group_system')
    confirmed_at = fields.Datetime('Confirmado en servidor', readonly=True, copy=False)
    reconciled = fields.Boolean('Contrato e instancia conciliados', readonly=True, copy=False)
    attempts = fields.Integer('Intentos de confirmación', readonly=True, copy=False)
    last_error = fields.Text('Incidencia y siguiente acción', readonly=True, copy=False)
    _sql_constraints = [
        ('reference_unique', 'unique(reference)', 'Referencia de pago duplicada.'),
        ('subscription_payment_unique', 'unique(subscription_id)', 'Este contrato ya tiene un pago. Revisa el existente para evitar duplicarlo.'),
        ('transaction_unique', 'unique(provider_id,transaction_id)', 'Esta transacción de DEUNA ya está registrada.'),
    ]

    @api.depends('subscription_id.company_id')
    def _compute_company_id(self):
        for record in self:
            record.company_id = record.subscription_id.company_id

    @api.depends('amount_without_tax', 'amount_with_tax', 'tax')
    def _compute_amount(self):
        for record in self:
            record.amount = record.amount_without_tax + record.amount_with_tax + record.tax

    @api.constrains('amount_without_tax', 'amount_with_tax', 'tax', 'currency_id')
    def _validate_amounts(self):
        for record in self:
            total = record._amount_cents()
            if total <= 0 or total > contract.MAX_AMOUNT_CENTS or record.currency_id.name != 'USD':
                raise ValidationError('Usa un importe en USD mayor que cero y hasta USD %s.' % (contract.MAX_AMOUNT_CENTS // 100))
            snapshot = record.subscription_id.commercial_snapshot or {}
            if record.subscription_id.customer_id and (contract.cents(record.amount) != contract.cents(snapshot.get('total', 0))
                                                       or contract.cents(record.tax) != contract.cents(snapshot.get('tax', 0))):
                raise ValidationError('El pago debe coincidir con la cotización de usuarios y módulos contratados.')
            if record.tax and not record.amount_with_tax:
                raise ValidationError('El impuesto requiere una base gravada.')

    def _amount_cents(self):
        self.ensure_one()
        return sum(contract.cents(value) for value in (self.amount_without_tax, self.amount_with_tax, self.tax))

    def _check_operator(self):
        """Quién puede operar el cobro. Los módulos con otros orígenes la amplían con su propia autorización."""
        administrator(self.env)

    @api.model
    def _creation_values(self, values):
        """Valida el origen de un cobro nuevo y devuelve sus valores. Los módulos de otros orígenes la extienden."""
        self._check_operator()
        if set(values) - {'subscription_id', 'provider_id', 'amount_without_tax', 'amount_with_tax', 'tax'}:
            raise AccessError('No se permite fijar el estado o los identificadores de un pago.')
        subscription = self.env['erpec.subscription'].browse(values.get('subscription_id')).exists()
        provider = self.env['erpec.deuna.provider'].browse(values.get('provider_id')).exists()
        if not subscription or not provider:
            raise ValidationError('Selecciona contrato y configuración DEUNA.')
        subscription.check_access('read')
        provider.check_access('read')
        if (subscription.billing_owner != 'deuna_test' or subscription.activated_at
                or provider.company_id != subscription.company_id):
            raise ValidationError('Usa un contrato borrador DEUNA y configuración de la misma organización.')
        return dict(values, company_id=subscription.company_id.id)

    @api.model_create_multi
    def create(self, values_list):
        return super().create([dict(self._creation_values(values), reference='SK' + uuid.uuid4().hex[:16].upper(),
                                    currency_id=self.env.ref('base.USD').id) for values in values_list])

    def write(self, values):
        self._check_operator()
        self.check_access('write')
        if set(values) - {'amount_without_tax', 'amount_with_tax', 'tax'}:
            raise AccessError('Solo las acciones verificadas pueden modificar el estado del pago.')
        self._lock()
        if any(record.state != 'draft' for record in self):
            raise ValidationError('Los importes no se modifican después de enviar el pago.')
        return super().write(values)

    def _update(self, values):
        return super().write(values)

    def _source_lock_target(self):
        """Fila del origen del cobro que se bloquea junto con la compañía, el proveedor y el pago."""
        self.ensure_one()
        return 'erpec_subscription', self.subscription_id.id

    def _lock(self):
        # Todas las rutas comparten orden: compañía, origen del cobro, proveedor, pago.
        for record in self.sorted('id'):
            for table, identifier in [('res_company', record.company_id.id), record._source_lock_target(),
                                      ('erpec_deuna_provider', record.provider_id.id),
                                      ('erpec_deuna_payment', record.id)]:
                self.env.cr.execute('SELECT id FROM ' + table + ' WHERE id=%s FOR UPDATE', [identifier])
        self.invalidate_recordset()

    def _contract_digest(self):
        """Huella de lo acordado con el origen: un cobro solo se concilia si no cambió después de enviarlo."""
        return self.subscription_id._payment_contract_digest()

    def _charge_problem(self):
        """Motivo por el que el origen ya no admite este cobro, o False."""
        self.ensure_one()
        if self.subscription_id.billing_owner != 'deuna_test' or self.subscription_id.activated_at:
            return 'El contrato ya no corresponde a un borrador pendiente de pago.'
        return False

    def _charge_detail(self):
        """Detalle que ve el pagador en DEUNA (máximo 50 caracteres)."""
        self.ensure_one()
        return 'SK ERP contrato %d' % self.subscription_id.id

    def _return_link(self):
        """Destino del enlace manual de la página de retorno: (ruta local, texto)."""
        self.ensure_one()
        return '/', 'Volver al inicio'

    def action_prepare(self):
        self.ensure_one()
        self._check_operator()
        self.check_access('write')
        self._lock()
        if self.state != 'draft':
            raise ValidationError('El pago ya fue enviado. Revisa su estado; no se enviará un segundo cobro.')
        if not self.provider_id.available:
            raise ConfigurationError('DEUNA no está disponible: %s' % (self.provider_id.status or 'completa la configuración.'))
        problem = self._charge_problem()
        if problem:
            raise ValidationError(problem)
        self._update({'state': 'queued', 'contract_digest': self._contract_digest(), 'last_error': False})
        self.env.ref('erpec_deuna.payment_cron').sudo()._trigger()
        return True

    def _prepare(self):
        self.ensure_one()
        provider = self.provider_id
        if provider.company_id != self.company_id or self._contract_digest() != self.contract_digest or self._charge_problem():
            raise ValidationError('DEUNA_CONTRACT_CHANGED: revisa el origen del cobro y la organización antes de iniciarlo.')
        payload = contract.payment_request(
            self.reference, self._amount_cents(), self._charge_detail(), provider.sudo().point_of_sale,
            callback_url=provider.public_url.rstrip('/') + RETURN_PATH + self.reference, expiry_minutes=provider.expiry_minutes)
        link, transaction_id = contract.parse_payment_response(provider._request('payment/request', payload, self.reference))
        self._update({'state': 'prepared', 'checkout_url': link, 'transaction_id': transaction_id, 'last_error': False})

    def action_open_checkout(self):
        self.ensure_one()
        self._check_operator()
        self.check_access('read')
        if self.state != 'prepared':
            raise ValidationError('El enlace solo está disponible cuando el pago está preparado.')
        return {'type': 'ir.actions.act_url', 'url': self.provider_id.public_url.rstrip('/') +
                '/payment/deuna/checkout/' + self.reference, 'target': 'new'}

    def _check_remote(self):
        """Consulta `payment/info` y aprueba solo si todo coincide. Única vía para acreditar un pago."""
        self.ensure_one()
        if self.state == 'approved':
            return
        provider = self.provider_id
        data = provider._request('payment/info', contract.payment_info_request(self.reference), self.reference)
        transaction_id = contract.evaluate_payment_info(data, self.reference, self._amount_cents(), provider.sudo().point_of_sale,
                                                        self.transaction_id)
        values = {'state': 'approved', 'confirmed_at': fields.Datetime.now(), 'last_error': False}
        if transaction_id:
            values['transaction_id'] = transaction_id
        self._update(values)

    def _notify(self):
        """Punto de entrada del webhook: solo dispara la consulta de servidor; devuelve el estado resultante."""
        self.ensure_one()
        self._lock()
        if self.state == 'approved':
            return self.state
        if self.state not in ('prepared', 'confirming', 'review') or not self.contract_digest:
            raise ValidationError('El pago no está preparado para confirmarse.')
        self._update({'state': 'confirming'})
        self._try_confirm()
        return self.state

    def _try_confirm(self):
        self._update({'attempts': self.attempts + 1})
        try:
            with self.env.cr.savepoint():
                self._check_remote()
        except contract.PaymentMismatch as error:
            self._update({'last_error': str(error), 'state': 'review'})
            _logger.warning('Pago DEUNA con datos discordantes code=DEUNA_MISMATCH status=409 correlationId=%s userId=%s', self.reference, self.env.uid)
        except ValidationError as error:
            self._update({'last_error': str(error), 'state': 'review' if self.attempts >= MAX_ATTEMPTS else 'confirming'})
            _logger.warning('Confirmación DEUNA pendiente code=DEUNA_CONFIRM status=502 correlationId=%s userId=%s', self.reference, self.env.uid)

    def _poll(self):
        """Consulta periódica de un cobro preparado sin notificación; un estado no final no es un fallo."""
        try:
            with self.env.cr.savepoint():
                self._check_remote()
        except contract.PaymentPending:
            _logger.info('Cobro DEUNA aún sin pago code=DEUNA_PENDING status=200 correlationId=%s userId=%s', self.reference, self.env.uid)
        except contract.PaymentMismatch as error:
            self._update({'last_error': str(error), 'state': 'review'})
            _logger.warning('Pago DEUNA con datos discordantes code=DEUNA_MISMATCH status=409 correlationId=%s userId=%s', self.reference, self.env.uid)
        except ValidationError as error:
            self._update({'last_error': str(error)})
            _logger.warning('Consulta DEUNA fallida code=DEUNA_POLL status=502 correlationId=%s userId=%s', self.reference, self.env.uid)

    def _reconcile(self):
        if self.state != 'approved' or self.reconciled:
            return
        if self._contract_digest() != self.contract_digest:
            raise ValidationError('DEUNA_CONTRACT_CHANGED: las condiciones cambiaron. Revisar manualmente; no se aplicó el cobro.')
        self._settle()
        self._update({'reconciled': True, 'last_error': False})

    def _settle(self):
        """Aplica en el origen un cobro ya confirmado por DEUNA. Se ejecuta una sola vez."""
        self.subscription_id._settle_confirmed_payment()

    def action_check(self):
        """Consulta manual del operador: confirma o reintenta la conciliación sin crear un segundo cobro."""
        self.ensure_one()
        self._check_operator()
        self.check_access('write')
        self._lock()
        if self.state == 'approved' and not self.reconciled:
            self._reconcile()
        elif self.state in ('prepared', 'confirming', 'review'):
            self._update({'state': 'confirming', 'attempts': 0})
            self._try_confirm()
            self.env.ref('erpec_deuna.payment_cron').sudo()._trigger()
        else:
            raise ValidationError('No hay un cobro preparado para consultar. Revisa DEUNA antes de preparar otro pago.')
        return True

    @api.model
    def _cron_process(self):
        # Solo el administrador ejecuta la cola; cada pago conserva su organización.
        cutoff = fields.Datetime.now() - POLL_WINDOW
        pending = self.sudo().search([
            '|', '&', ('reconciled', '=', False), ('state', 'in', ['queued', 'confirming', 'approved']),
            '&', ('state', '=', 'prepared'), ('create_date', '>=', cutoff)], limit=100, order='id')
        for payment in pending:
            payment = payment.with_user(self.env.ref('base.user_admin')).sudo().with_company(payment.company_id)
            payment._lock()
            preparing = payment.state == 'queued'
            if preparing:
                # Fuera del savepoint: el marcador persiste incluso si cae la conexión externa.
                payment._update({'state': 'review', 'last_error': 'Preparación iniciada; si se interrumpió, revisar DEUNA antes de repetir.'})
                self.env.cr.commit()
                payment._lock()
            try:
                with self.env.cr.savepoint():
                    if preparing:
                        payment._prepare()
                    elif payment.state == 'confirming':
                        payment._try_confirm()
                    elif payment.state == 'prepared':
                        payment._poll()
                    elif payment.state == 'approved' and not payment.reconciled:
                        payment._reconcile()
            except ConfigurationError as error:
                payment._update({'state': 'draft' if preparing else payment.state, 'last_error': str(error)})
                _logger.warning('Credenciales o configuración DEUNA rechazadas code=DEUNA_CREDENTIALS status=401 correlationId=%s userId=%s', payment.reference, self.env.uid)
            except UserError as error:
                payment._update({'last_error': str(error)})
                _logger.warning('Pago requiere revisión code=DEUNA_REVIEW status=409 correlationId=%s userId=%s', payment.reference, self.env.uid)
            except (pg_errors.SerializationFailure, pg_errors.DeadlockDetected):
                raise
            except Exception as error:
                # Un cobro defectuoso no detiene la cola; el detalle interno no se muestra.
                payment._update({'last_error': 'Error interno al procesar. Busca la referencia %s en el registro del servidor antes de repetir.'
                                               % payment.reference})
                _logger.error('Pago detenido code=DEUNA_QUEUE statusCode=500 correlationId=%s userId=%s exceptionType=%s',
                              payment.reference, self.env.uid, type(error).__name__)
            self.env.cr.commit()

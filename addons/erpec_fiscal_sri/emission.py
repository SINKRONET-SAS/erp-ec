"""Cola durable de emisión electrónica."""
import base64
import uuid
import time
from datetime import timedelta
from psycopg2 import errors as pg_errors
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from . import ride as ride_module
from . import sri_client
from .models import MAX_ATTEMPTS, POLL_DELAY_SECONDS, RETRY_DELAY_SECONDS, _INTERNAL, _logger


class Emission(models.Model):
    _name = 'erpec.fiscal.emission'
    _description = 'Emisión nativa (firma XAdES + transmisión SOAP directa al SRI)'
    _rec_name = 'access_key'
    _order = 'id desc'
    _check_company_auto = True

    move_id = fields.Many2one('account.move', string='Comprobante', check_company=True, ondelete='restrict')
    company_id = fields.Many2one('res.company', compute='_compute_company_id', store=True, index=True, string='Empresa')
    ambiente = fields.Selection([('1', 'Pruebas'), ('2', 'Producción')], default='1', required=True, readonly=True, string='Ambiente')
    access_key = fields.Char('Clave de acceso', readonly=True)
    xml_unsigned = fields.Binary('XML sin firmar', readonly=True, attachment=False)
    xml_signed = fields.Binary('XML firmado', readonly=True, attachment=False)
    xml_authorized = fields.Binary('XML autorizado por el SRI', readonly=True, attachment=False)
    ride_pdf = fields.Binary('RIDE', readonly=True, attachment=False)
    authorization_number = fields.Char('Número de autorización SRI', readonly=True)
    authorization_date = fields.Char('Fecha de autorización SRI', readonly=True)
    state = fields.Selection([
        ('draft', 'Preparando'),
        ('signed', 'Firmada'),
        ('sent', 'Enviada a Recepción'),
        ('waiting', 'Esperando autorización'),
        ('authorized', 'Autorizada'),
        ('rejected', 'No autorizada'),
        ('returned', 'Devuelta en recepción'),
        ('blocked', 'Revisión requerida'),
    ], string='Estado', default='draft', required=True, readonly=True)
    correlation_id = fields.Char('Correlación', default=lambda self: uuid.uuid4().hex, readonly=True, copy=False)
    first_attempt_at = fields.Datetime('Primer despacho', readonly=True, copy=False)
    last_attempt_at = fields.Datetime('Último intento', readonly=True, copy=False)
    last_error = fields.Char('Último error registrado', readonly=True, copy=False)
    queue_age_seconds = fields.Float('Edad en cola (segundos)', compute='_compute_queue_metrics')
    dispatch_delay_seconds = fields.Float('Demora del primer despacho (segundos)', compute='_compute_queue_metrics')
    authority = fields.Char('Autoridad', compute='_compute_queue_metrics')
    attempts = fields.Integer('Intentos', readonly=True)

    @api.depends('create_date', 'first_attempt_at', 'state')
    def _compute_queue_metrics(self):
        now = fields.Datetime.now()
        for emission in self:
            start = emission.create_date or now
            emission.queue_age_seconds = max(0, (now - start).total_seconds()) if emission.state not in ('authorized', 'rejected') else 0
            emission.dispatch_delay_seconds = max(0, (emission.first_attempt_at - start).total_seconds()) if emission.first_attempt_at else 0
            emission.authority = 'Firma nativa y SRI directo'
    next_attempt = fields.Datetime('Próximo intento', readonly=True)
    message = fields.Text('Estado y siguiente acción', readonly=True, default='Solicitud preparada. Procesar la cola para firmar y transmitir.')
    _sql_constraints = [('one_invoice', 'unique(move_id)', 'El comprobante ya tiene una emisión nativa.')]

    @api.depends('move_id.company_id')
    def _compute_company_id(self):
        for emission in self:
            emission.company_id = emission.move_id.company_id

    def _has_source(self):
        # Otros módulos (p. ej. retenciones) amplían la fuente del comprobante sobreescribiendo este método.
        return bool(self.move_id)

    @api.constrains('move_id')
    def _check_source(self):
        for emission in self:
            if not emission._has_source():
                raise ValidationError('La emisión requiere un documento de origen.')

    @api.model_create_multi
    def create(self, values_list):
        if self.env.context.get('_fiscal_sri_internal') is not _INTERNAL:
            raise ValidationError('Prepara la emisión desde el comprobante contabilizado.')
        moves = self.env['account.move'].browse([v['move_id'] for v in values_list if v.get('move_id')])
        moves._lock_fiscal_source()
        if moves.sudo().ec_fiscal_job_ids:
            raise ValidationError('Este comprobante ya está asignado al Facturador externo.')
        records = super().create(values_list)
        if records.filtered(lambda emission: emission.state == 'signed'):
            # El disparador persiste en la misma transacción; despierta el trabajador tras commit.
            self.env.ref('erpec_fiscal_sri.emission_cron')._trigger()
        return records

    def write(self, values):
        if self.env.context.get('_fiscal_sri_internal') is not _INTERNAL:
            raise ValidationError('La emisión nativa se actualiza mediante sus acciones.')
        return super().write(values)

    def unlink(self):
        raise ValidationError('Conserva la emisión nativa para conciliación y auditoría.')

    def _save(self, **values):
        return self.with_context(_fiscal_sri_internal=_INTERNAL).write(values)

    def action_process(self):
        for emission in self:
            emission.check_access('write')
            self.env.cr.execute('SELECT id FROM erpec_fiscal_emission WHERE id=%s FOR UPDATE', [emission.id])
            emission.invalidate_recordset()
            if emission.state in ('authorized', 'rejected'):
                continue
            if emission.state in ('blocked', 'returned', 'draft'):
                raise UserError('Revisa la incidencia y usa Consultar estado SRI; no se retransmite un documento detenido.')
            if emission.next_attempt and emission.next_attempt > fields.Datetime.now():
                raise UserError('Espera al próximo intento indicado para no saturar el servicio.')
            if emission.attempts >= MAX_ATTEMPTS:
                emission._save(state='blocked', message='Se agotaron %d intentos. Revisar y reabrir explícitamente.' % MAX_ATTEMPTS)
                continue
            try:
                now = fields.Datetime.now()
                emission._save(attempts=emission.attempts + 1, last_attempt_at=now,
                               first_attempt_at=emission.first_attempt_at or now)
                if emission.state in ('draft', 'signed'):
                    emission._transmit()
                elif emission.state in ('sent', 'waiting'):
                    emission._poll()
            except sri_client.SriError as error:
                delay = RETRY_DELAY_SECONDS * max(1, emission.attempts)
                emission._save(
                    state='blocked' if not error.retry else emission.state,
                    message=error.code + '. Revisa el próximo intento; correlación: ' + emission.correlation_id,
                    last_error=error.code,
                    next_attempt=fields.Datetime.now() + timedelta(seconds=delay) if error.retry else False,
                )
                _logger.warning('Incidencia SRI code=FISCAL_SRI_ERROR statusCode=502 correlationId=%s userId=%s retry=%s',
                                emission.correlation_id, self.env.uid, error.retry)
        return True

    def action_review(self):
        """Recupera el estado conservando clave y XML; no vuelve a firmar ni transmite."""
        for emission in self:
            emission.check_access('write')
            self.env.cr.execute('SELECT id FROM erpec_fiscal_emission WHERE id=%s FOR UPDATE', [emission.id])
            emission.invalidate_recordset()
            if emission.state not in ('blocked', 'returned') or not emission.access_key:
                raise UserError('Solo una emisión detenida con clave de acceso admite esta consulta.')
            emission._save(state='waiting', attempts=0, next_attempt=False,
                           message='Consulta de recuperación pendiente; se conservan el XML y la clave originales.')
        self.env.ref('erpec_fiscal_sri.emission_cron')._trigger()
        return True

    def _transmit(self):
        self.ensure_one()
        xml_signed = base64.b64decode(self.xml_signed)
        estado, mensajes = sri_client.enviar_recepcion(xml_signed, ambiente=self.ambiente)
        if estado == 'DEVUELTA':
            self._save(state='returned', message='DEVUELTA en Recepción: ' + str(mensajes), last_error='SRI_DEVUELTA', next_attempt=False)
            return
        self._save(state='waiting', message='RECIBIDA; esperando autorización.',
                    next_attempt=fields.Datetime.now() + timedelta(seconds=POLL_DELAY_SECONDS))

    @api.model
    def _cron_process(self):
        domain = [('state', 'in', ['signed', 'sent', 'waiting']),
                  '|', ('next_attempt', '=', False), ('next_attempt', '<=', fields.Datetime.now())]
        emissions = self.search(domain, order='id asc', limit=10)
        deadline = time.monotonic() + 40
        processed = 0
        for emission in emissions:
            if time.monotonic() >= deadline:
                _logger.info('Lote aplazado code=FISCAL_TIEMPO_LOTE statusCode=202 correlationId=%s userId=%s', emission.correlation_id, self.env.uid)
                break
            try:
                with self.env.cr.savepoint():
                    self.env.cr.execute('SELECT id FROM erpec_fiscal_emission WHERE id=%s FOR UPDATE SKIP LOCKED', [emission.id])
                    if not self.env.cr.fetchone():
                        _logger.info('Emisión ocupada code=FISCAL_OCUPADA statusCode=409 correlationId=%s userId=%s', emission.correlation_id, self.env.uid)
                        continue
                    emission.action_process()
                    processed += 1
            except (pg_errors.SerializationFailure, pg_errors.DeadlockDetected):
                raise
            except Exception as error:
                # Se revierte solo este trabajo; no se publican XML, secretos ni detalles del proveedor.
                emission.invalidate_recordset()
                processed += 1
                now = fields.Datetime.now()
                emission._save(state='blocked', next_attempt=False, last_error='FISCAL_TRABAJO_ERROR',
                               attempts=emission.attempts + 1, last_attempt_at=now, first_attempt_at=emission.first_attempt_at or now,
                               message='Error interno. Revisa la correlación y consulta el estado SRI antes de continuar: ' + emission.correlation_id)
                _logger.error('Emisión detenida code=FISCAL_TRABAJO_ERROR statusCode=500 correlationId=%s userId=%s exceptionType=%s',
                              emission.correlation_id, self.env.uid, type(error).__name__)
        remaining = self.search_count(domain)
        cron = self.env.ref('erpec_fiscal_sri.emission_cron')
        cron._notify_progress(done=processed, remaining=remaining)
        if remaining:
            cron._trigger()

    def _poll(self):
        self.ensure_one()
        estado, autorizacion, mensajes = sri_client.consultar_autorizacion(self.access_key, ambiente=self.ambiente)
        if estado in ('PENDIENTE', 'EN PROCESO'):
            self._save(message='Aún sin autorización (%s).' % estado,
                        next_attempt=fields.Datetime.now() + timedelta(seconds=POLL_DELAY_SECONDS))
            return
        if estado == 'NO AUTORIZADO':
            self._save(state='rejected', message='NO AUTORIZADO: ' + str(mensajes))
            return
        # El tipo de comprobante (codDoc) va en la clave de acceso (posiciones 9-10, índice
        # 8:10) -- fuente única de verdad, no se guarda por separado ni se infiere del move_id.
        doc_type = self.access_key[8:10]
        builder = {'04': ride_module.build_ride_notacredito, '05': ride_module.build_ride_notadebito, '07': ride_module.build_ride_retencion,
                    '06': ride_module.build_ride_guiaremision,
                    '03': ride_module.build_ride_liquidacion}.get(doc_type, ride_module.build_ride)
        ride_pdf = builder(autorizacion['comprobante'], autorizacion['numero'], autorizacion['fecha'])
        self._save(state='authorized', xml_authorized=base64.b64encode(autorizacion['comprobante']), ride_pdf=base64.b64encode(ride_pdf),
                    authorization_number=autorizacion['numero'], authorization_date=autorizacion['fecha'],
                    message='Autorizada por el SRI.')

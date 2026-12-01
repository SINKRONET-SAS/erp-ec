"""Configuración privada de DEUNA Negocios (solo Sandbox) y cliente HTTP con host fijo."""
import ipaddress
import logging
import re
import uuid
from urllib.parse import urlsplit

import requests
from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.addons.erpec_suite.models.commercial import administrator
from odoo.addons.erpec_secrets import secret_store

from . import contract

_logger = logging.getLogger(__name__)

# El host de la API es una constante: no existe un campo de URL configurable (evita SSRF y apuntar a producción por error).
API_HOST = 'apis-merchant.qa.deunalab.com'
API_URL = 'https://%s/merchant/v1/' % API_HOST
WEBHOOK_PATH = '/payment/deuna/webhook/'
RETURN_PATH = '/payment/deuna/return/'
MAX_URL_LENGTH = 200  # Límite del campo de URL del webhook en el Portal de Negocios.
MIN_SECRET_LENGTH = 32
HEADER_RE = re.compile(r'[a-z0-9-]{3,64}')
ENDPOINTS = ('payment/request', 'payment/info')
OPEN_STATES = ('queued', 'prepared', 'confirming', 'review')
SECRET_FIELDS = ('api_key', 'api_secret', 'webhook_secret')

for _field in SECRET_FIELDS:
    secret_store.register('erpec.deuna.provider', _field + '_encrypted',
                          lambda record, name=_field: 'deuna:%d:%s' % (record.id, name))


class ConfigurationError(ValidationError):
    pass


class Provider(models.Model):
    _name = 'erpec.deuna.provider'
    _description = 'Configuración privada de DEUNA Negocios'
    name = fields.Char(default='DEUNA Negocios', required=True)
    company_id = fields.Many2one('res.company', string='Organización operadora', required=True,
                                 default=lambda self: self.env.company)
    enabled = fields.Boolean('Canal activo para clientes', default=False, copy=False,
                             help='Mientras esté apagado, DEUNA no se ofrece a los clientes ni genera cobros nuevos.')
    # Los secretos NUNCA se guardan en claro: los campos de entrada se leen siempre vacíos y su inverso los cifra con
    # erpec_secrets; solo el servidor los descifra, al llamar a DEUNA o al validar el webhook.
    api_key = fields.Char('Clave API de Sandbox (se guarda cifrada)', compute='_compute_secret_input',
                          inverse='_inverse_api_key', groups='base.group_system', copy=False)
    api_key_encrypted = fields.Char(groups='base.group_system', copy=False, readonly=True)
    api_key_loaded = fields.Boolean('Clave API cargada (cifrada)', readonly=True, copy=False)
    api_secret = fields.Char('Secreto API de Sandbox (se guarda cifrado)', compute='_compute_secret_input',
                             inverse='_inverse_api_secret', groups='base.group_system', copy=False)
    api_secret_encrypted = fields.Char(groups='base.group_system', copy=False, readonly=True)
    api_secret_loaded = fields.Boolean('Secreto API cargado (cifrado)', readonly=True, copy=False)
    webhook_secret = fields.Char('Secreto del webhook (mínimo 32 caracteres, se guarda cifrado)',
                                 compute='_compute_secret_input', inverse='_inverse_webhook_secret',
                                 groups='base.group_system', copy=False)
    webhook_secret_encrypted = fields.Char(groups='base.group_system', copy=False, readonly=True)
    webhook_secret_loaded = fields.Boolean('Secreto del webhook cargado (cifrado)', readonly=True, copy=False)
    point_of_sale = fields.Char('Punto de venta de este producto', groups='base.group_system', copy=False,
                                help='Identificador entregado por DEUNA para este producto. No lo reutilices con otros productos.')
    webhook_header = fields.Char('Encabezado del webhook', default='x-sinkronet-webhook-token', required=True,
                                 help='Nombre del encabezado que DEUNA enviará con el secreto del webhook.')
    webhook_key = fields.Char('Clave de la ruta del webhook', readonly=True, copy=False, index=True,
                              groups='base.group_system', default=lambda self: uuid.uuid4().hex)
    public_url = fields.Char('Dominio público HTTPS', required=True,
                             help='Dominio HTTPS público y con nombre (no una IP) desde el que DEUNA llamará al webhook; sin ruta ni parámetros.')
    expiry_minutes = fields.Integer('Expiración del cobro (minutos)', default=0,
                                    help='0 no envía expiración. De 1 a 720 minutos para QR dinámico.')
    sandbox_acknowledged = fields.Boolean('He confirmado que las credenciales y el punto de venta son de Sandbox')
    webhook_registered = fields.Boolean('He registrado la URL del webhook y su encabezado en el Portal de Negocios de DEUNA')
    webhook_url = fields.Char('URL del webhook para el Portal de Negocios', compute='_compute_status', groups='base.group_system')
    blocking = fields.Text('Pendientes y siguiente acción', compute='_compute_status')
    configured = fields.Boolean('Configuración completa', compute='_compute_status')
    available = fields.Boolean('Disponible para clientes', compute='_compute_status')
    status = fields.Char('Preparación', compute='_compute_status')
    _sql_constraints = [
        ('provider_company_unique', 'unique(company_id)', 'Ya existe una configuración DEUNA para esta organización.'),
        ('webhook_key_unique', 'unique(webhook_key)', 'Clave de webhook duplicada.'),
    ]

    def _compute_secret_input(self):
        self.api_key = False
        self.api_secret = False
        self.webhook_secret = False

    def _inverse_api_key(self):
        self._store_secret('api_key')

    def _inverse_api_secret(self):
        self._store_secret('api_secret')

    def _inverse_webhook_secret(self):
        self._store_secret('webhook_secret')

    def _store_secret(self, name):
        for record in self:
            value = (record[name] or '').strip()
            if not value:
                continue
            if name == 'webhook_secret' and len(value) < MIN_SECRET_LENGTH:
                raise ValidationError('El secreto del webhook debe tener al menos %s caracteres.' % MIN_SECRET_LENGTH)
            models.Model.write(record.sudo(), {
                name + '_encrypted': secret_store.encrypt(value.encode('utf-8'), 'deuna:%d:%s' % (record.id, name)),
                name + '_loaded': True})
            # El texto en claro no debe quedar en la caché del entorno: el campo de entrada vuelve a leerse vacío.
            record.invalidate_recordset([name])

    def _secret(self, name):
        self.ensure_one()
        record = self.sudo()
        if name not in SECRET_FIELDS or not record[name + '_encrypted']:
            raise ConfigurationError('DEUNA_CONFIG: completa la configuración privada de DEUNA antes de continuar.')
        try:
            return secret_store.decrypt(record[name + '_encrypted'], 'deuna:%d:%s' % (record.id, name)).decode('utf-8')
        except secret_store.SecretError as error:
            raise ConfigurationError(str(error)) from error

    def _missing(self):
        """Pendientes de configuración, cada uno con su siguiente acción. Vacío si la configuración está completa."""
        self.ensure_one()
        record = self.sudo()
        pending = []
        if not record.api_key_loaded:
            pending.append('Cargar la clave API de Sandbox entregada por DEUNA.')
        if not record.api_secret_loaded:
            pending.append('Cargar el secreto API de Sandbox entregado por DEUNA.')
        if not (record.point_of_sale or '').strip():
            pending.append('Indicar el punto de venta que DEUNA asignó a este producto.')
        if not record.webhook_secret_loaded:
            pending.append('Generar y cargar el secreto del webhook (mínimo %s caracteres).' % MIN_SECRET_LENGTH)
        if not record.sandbox_acknowledged:
            pending.append('Confirmar que las credenciales y el punto de venta son de Sandbox.')
        if not record.webhook_registered:
            pending.append('Registrar la URL del webhook y su encabezado en el Portal de Negocios de DEUNA y confirmarlo aquí.')
        return pending

    @api.depends('api_key_loaded', 'api_secret_loaded', 'webhook_secret_loaded', 'point_of_sale', 'public_url',
                 'webhook_key', 'sandbox_acknowledged', 'webhook_registered', 'enabled')
    def _compute_status(self):
        for record in self:
            pending = record._missing() if record.id else ['Guardar la configuración.']
            record.webhook_url = ((record.public_url or '').rstrip('/') + WEBHOOK_PATH + record.webhook_key
                                  if record.public_url and record.webhook_key else False)
            record.blocking = '\n'.join(pending) if pending else False
            record.configured = not pending
            record.available = record.configured and record.enabled
            if pending:
                record.status = 'Bloqueado: %s%s' % (pending[0], ' (+%d pendientes)' % (len(pending) - 1) if len(pending) > 1 else '')
            elif not record.enabled:
                record.status = 'Configurado con el canal apagado: actívalo para ofrecer DEUNA a los clientes.'
            else:
                record.status = 'Disponible solo en Sandbox; un pago de prueba aprobado no es evidencia de cobro real.'

    @api.constrains('public_url', 'webhook_key')
    def _validate_url(self):
        for record in self:
            url = urlsplit(record.public_url or '')
            hostname = url.hostname or ''
            try:
                ipaddress.ip_address(hostname)
                is_ip = True
            except ValueError:
                is_ip = False
            if (url.scheme != 'https' or not hostname or '.' not in hostname or is_ip or url.username or url.password
                    or url.query or url.fragment or url.path not in ('', '/')):
                raise ValidationError('Introduce solo un dominio HTTPS público con nombre (no una IP), sin ruta ni parámetros.')
            if len(record.public_url.rstrip('/') + WEBHOOK_PATH + (record.webhook_key or '')) > MAX_URL_LENGTH:
                raise ValidationError('La URL del webhook supera los %s caracteres que admite DEUNA.' % MAX_URL_LENGTH)

    @api.constrains('webhook_header')
    def _validate_header(self):
        for record in self:
            if not HEADER_RE.fullmatch(record.webhook_header or ''):
                raise ValidationError('El encabezado del webhook usa solo minúsculas, números y guiones (3 a 64 caracteres).')

    @api.constrains('expiry_minutes')
    def _validate_expiry(self):
        for record in self:
            if record.expiry_minutes and not 1 <= record.expiry_minutes <= contract.MAX_EXPIRY_MINUTES:
                raise ValidationError('La expiración debe ser 0 (sin enviar) o de 1 a %s minutos.' % contract.MAX_EXPIRY_MINUTES)

    def write(self, values):
        administrator(self.env)
        self.check_access('write')
        # Mantener credenciales, punto de venta y dominio durante la confirmación de los pagos abiertos.
        if {'api_key', 'api_secret', 'webhook_secret', 'point_of_sale', 'public_url', 'company_id', 'webhook_header'} & values.keys():
            self.env.cr.execute('SELECT id FROM erpec_deuna_provider WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
            if self.env['erpec.deuna.payment'].sudo().search_count([('provider_id', 'in', self.ids), ('state', 'in', OPEN_STATES)]):
                raise ValidationError('Hay pagos abiertos. Concílialos antes de cambiar esta configuración.')
        if 'company_id' in values and self.env['erpec.deuna.payment'].sudo().search_count([('provider_id', 'in', self.ids)]):
            raise ValidationError('Una configuración con pagos no puede cambiar de organización.')
        return super().write(values)

    def _request(self, endpoint, payload, correlation='configuracion'):
        """Llama a DEUNA. Un cobro nuevo exige canal activo; la consulta de un pago existente solo configuración completa."""
        self.ensure_one()
        if endpoint not in ENDPOINTS:
            raise ValidationError('DEUNA_ENDPOINT: operación no permitida.')
        pending = self._missing()
        if pending or (endpoint == 'payment/request' and not self.enabled):
            raise ConfigurationError('DEUNA_CONFIG: %s' % (pending[0] if pending else 'el canal DEUNA está apagado.'))
        try:
            response = requests.post(API_URL + endpoint, json=payload, headers={
                'Content-Type': 'application/json', 'x-api-key': self._secret('api_key'),
                'x-api-secret': self._secret('api_secret')}, timeout=(5, 15), allow_redirects=False)
            if response.status_code in (401, 403):
                raise ConfigurationError('DEUNA_CREDENTIALS: acceso rechazado; corrige la clave API, el secreto y el punto de venta con DEUNA.')
            if response.status_code != 200:
                raise ValidationError('DEUNA_HTTP_%s: revisa las credenciales y el estado en DEUNA.' % response.status_code)
            data = response.json()
        except (requests.RequestException, ValueError) as error:
            # No registrar cuerpo, cabeceras ni credenciales.
            _logger.warning('Error de conexión DEUNA code=DEUNA_CONNECTION status=502 correlationId=%s userId=%s', correlation, self.env.uid)
            raise ValidationError('DEUNA_CONNECTION: respuesta no disponible; revisa y concilia antes de repetir el cobro.') from error
        if not isinstance(data, dict):
            raise ValidationError('DEUNA_RESPONSE: DEUNA no devolvió una respuesta válida.')
        return data

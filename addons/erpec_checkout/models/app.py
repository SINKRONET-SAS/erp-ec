"""Aplicaciones integradas: identidad, empresa, autoridad fiscal, destino contable, clave y límites."""
import hashlib
import re
import secrets
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.addons.erpec_suite.models.commercial import administrator

from .contract import BASE_PATH, CheckoutError, GATEWAY_RE, PROFILES

KEY_PREFIX = 'skc_'
CODE_RE = re.compile(r'[a-z0-9][a-z0-9-]{1,29}')
MAX_REQUESTS_PER_MINUTE = 120
KEY_FIELDS = {'key_hash', 'key_prefix', 'key_created_at'}
_INTERNAL = object()


def key_digest(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


class Application(models.Model):
    _name = 'erpec.checkout.app'
    _description = 'Aplicación integrada para cobros externos'
    _check_company_auto = True
    _order = 'company_id, name'

    name = fields.Char('Nombre de la aplicación', required=True)
    code = fields.Char('Identificador', required=True, help='Minúsculas, números y guiones; por ejemplo: sknomina.')
    company_id = fields.Many2one('res.company', string='Empresa', required=True, ondelete='restrict',
                                 default=lambda self: self.env.company)
    enabled = fields.Boolean('Recibe cobros', default=False, copy=False)
    contract_profile = fields.Selection(PROFILES, string='Perfil de contrato', default='checkout', required=True)
    fiscal_authority = fields.Selection(
        [('erp', 'El ERP EC emite el comprobante'), ('external', 'El sistema de origen ya emitió el comprobante')],
        string='Autoridad fiscal', default='erp', required=True,
        help='Un comprobante tiene una sola autoridad. Con autoridad externa el ERP registra venta y cobro y no emite.')
    journal_id = fields.Many2one('account.journal', string='Diario de ventas', check_company=True, ondelete='restrict',
                                 domain="[('type', '=', 'sale'), ('company_id', '=', company_id)]")
    auto_emit = fields.Boolean('Emitir al SRI al registrar', help='Solo con autoridad ERP. La emisión queda en cola: '
                               'no está autorizada hasta que el SRI responda.')
    create_sale_order = fields.Boolean('Crear orden de venta', default=True)
    product_id = fields.Many2one('product.product', string='Producto de servicio por defecto', ondelete='restrict',
                                 domain="[('type', '=', 'service'), ('sale_ok', '=', True)]")
    tax_ids = fields.Many2many('account.tax', string='Impuestos de venta admitidos', check_company=True,
                               domain="[('type_tax_use', '=', 'sale'), ('company_id', '=', company_id)]",
                               help='Un impuesto porcentual por cada tarifa que enviará el origen.')
    gateway_ids = fields.One2many('erpec.checkout.gateway', 'app_id', string='Pasarelas')
    requests_per_minute = fields.Integer('Solicitudes por minuto', default=30, required=True)
    key_hash = fields.Char('Huella de la clave', readonly=True, copy=False, index=True, groups='base.group_system')
    key_prefix = fields.Char('Clave vigente (inicio)', readonly=True, copy=False)
    key_created_at = fields.Datetime('Clave generada el', readonly=True, copy=False)
    window_start = fields.Datetime(readonly=True, copy=False)
    window_count = fields.Integer(readonly=True, copy=False)
    blocking = fields.Text('Pendientes y siguiente acción', compute='_compute_status', compute_sudo=True)
    status = fields.Char('Preparación', compute='_compute_status', compute_sudo=True)
    endpoint_url = fields.Char('Dirección de registro', compute='_compute_endpoint_url', compute_sudo=True)
    _sql_constraints = [('code_unique', 'unique(company_id,code)', 'Ya existe una aplicación con este identificador en la empresa.'),
                        ('key_unique', 'unique(key_hash)', 'Clave duplicada.')]

    def _missing(self):
        """Pendientes para recibir cobros, cada uno con su siguiente acción."""
        self.ensure_one()
        record = self.sudo()
        pending = []
        if not record.key_hash:
            pending.append('Generar la clave de la aplicación y cargarla en el sistema de origen.')
        journal = record.journal_id
        if not journal:
            pending.append('Elegir el diario de ventas.')
        elif record.fiscal_authority == 'erp' and not (journal.l10n_latam_use_documents and journal.ec_point_id):
            pending.append('Usar el diario de un punto de emisión SRI (Establecimientos y puntos de emisión).')
        elif record.fiscal_authority == 'external' and journal.l10n_latam_use_documents:
            pending.append('Usar un diario de ventas sin documentos fiscales: el comprobante lo emite el sistema de origen.')
        if not record.product_id:
            pending.append('Elegir el producto de servicio por defecto.')
        elif record.create_sale_order and record.product_id.invoice_policy != 'order':
            pending.append('El producto por defecto debe facturarse por cantidades pedidas.')
        if not record.tax_ids:
            pending.append('Elegir un impuesto de venta por cada tarifa que enviará el origen.')
        if not record.gateway_ids:
            pending.append('Registrar al menos una pasarela con su diario de cobranza.')
        return pending

    @api.depends('enabled', 'key_hash', 'journal_id', 'fiscal_authority', 'product_id', 'create_sale_order', 'tax_ids', 'gateway_ids')
    def _compute_status(self):
        for record in self:
            pending = record._missing()
            record.blocking = '\n'.join(pending) if pending else False
            if pending:
                record.status = 'Bloqueada: %s%s' % (pending[0], ' (+%d pendientes)' % (len(pending) - 1) if len(pending) > 1 else '')
            elif not record.enabled:
                record.status = 'Configurada y apagada: actívala para recibir cobros.'
            elif not record._within_plan():
                record.status = 'Bloqueada: el plan contratado no incluye esta conexión de integración.'
            else:
                record.status = 'Recibiendo cobros.'

    def _compute_endpoint_url(self):
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url', '').rstrip('/')
        for record in self:
            record.endpoint_url = base + BASE_PATH + '/checkouts'

    @api.constrains('code')
    def _check_code(self):
        for record in self:
            if not CODE_RE.fullmatch(record.code or ''):
                raise ValidationError('El identificador usa de 2 a 30 minúsculas, números o guiones.')

    @api.constrains('requests_per_minute')
    def _check_rate(self):
        for record in self:
            if not 1 <= record.requests_per_minute <= MAX_REQUESTS_PER_MINUTE:
                raise ValidationError('Indica de 1 a %d solicitudes por minuto.' % MAX_REQUESTS_PER_MINUTE)

    @api.constrains('tax_ids', 'company_id')
    def _check_taxes(self):
        for record in self:
            rates = []
            for tax in record.tax_ids:
                if tax.type_tax_use != 'sale' or tax.amount_type != 'percent' or tax.price_include or tax.company_id != record.company_id:
                    raise ValidationError('Usa impuestos de venta porcentuales, sin precio incluido y de la misma empresa.')
                rates.append(tax.amount)
            if len(rates) != len(set(rates)):
                raise ValidationError('Deja un solo impuesto por tarifa para que la correspondencia sea inequívoca.')

    @api.constrains('enabled', 'journal_id', 'fiscal_authority', 'product_id', 'create_sale_order', 'tax_ids', 'gateway_ids', 'auto_emit')
    def _check_ready(self):
        for record in self:
            if record.auto_emit and record.fiscal_authority != 'erp':
                raise ValidationError('Solo se emite automáticamente cuando la autoridad fiscal es el ERP.')
            if not record.enabled:
                continue
            pending = record._missing()
            if pending:
                raise ValidationError('No se puede activar la aplicación. %s' % pending[0])
            if not record._within_plan():
                raise ValidationError('El plan contratado no permite otra conexión de integración activa. Revisa el plan.')

    def write(self, values):
        if KEY_FIELDS & values.keys() and self.env.context.get('_checkout_key') is not _INTERNAL:
            raise AccessError('La clave se administra con sus acciones.')
        if 'company_id' in values and self.env['erpec.checkout.order'].sudo().search_count([('app_id', 'in', self.ids)]):
            raise ValidationError('Una aplicación con cobros registrados no cambia de empresa.')
        return super().write(values)

    @api.model_create_multi
    def create(self, values_list):
        if any(KEY_FIELDS & values.keys() for values in values_list):
            raise AccessError('La clave se genera con su acción después de crear la aplicación.')
        return super().create(values_list)

    def _issue_key(self):
        """Genera una clave nueva (la anterior deja de valer) y la devuelve; solo se conserva su huella."""
        self.ensure_one()
        administrator(self.env)
        self.check_access('write')
        token = KEY_PREFIX + secrets.token_urlsafe(32)
        self.with_context(_checkout_key=_INTERNAL).write(
            {'key_hash': key_digest(token), 'key_prefix': token[:10] + '…', 'key_created_at': fields.Datetime.now()})
        return token

    def action_generate_key(self):
        token = self._issue_key()
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'title': 'Clave de la aplicación: cópiala ahora, no se vuelve a mostrar', 'message': token,
                           'sticky': True, 'type': 'warning', 'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}}}

    def action_revoke_key(self):
        self.ensure_one()
        administrator(self.env)
        self.check_access('write')
        self.with_context(_checkout_key=_INTERNAL).write(
            {'enabled': False, 'key_hash': False, 'key_prefix': False, 'key_created_at': False})
        return True

    @api.model
    def _authenticate(self, token):
        """Devuelve la aplicación de una clave. La empresa sale siempre de aquí, nunca de los datos recibidos."""
        if token and token.startswith(KEY_PREFIX) and len(token) <= 128:
            app = self.sudo().search([('key_hash', '=', key_digest(token))], limit=1)
            if app:
                return app
        raise CheckoutError('API_KEY_INVALID', 'La clave de la aplicación no es válida.', 401)

    @api.model
    def _plan_limits(self):
        """Cupos de integración del contrato de la instancia, o None si la instancia no tiene derechos proyectados."""
        rights = self.env['erpec.tenant.entitlement'].sudo().search([], limit=1)
        if not rights:
            return None
        snapshot = rights.snapshot or {}
        return {'connections': snapshot.get('max_connections', 0), 'rate': snapshot.get('requests_per_minute', 0)}

    def _within_plan(self):
        self.ensure_one()
        limits = self._plan_limits()
        if limits is None:
            return True
        if limits['connections'] < 1 or limits['rate'] < 1:
            return False
        allowed = self.sudo().search([('enabled', '=', True)], order='id', limit=limits['connections'])
        return self.id in allowed.ids

    def _serialize(self):
        """Serializa las solicitudes de una aplicación: una lectura concurrente antigua obliga a repetir la petición."""
        self.ensure_one()
        self.env.cr.execute('UPDATE erpec_checkout_app SET write_date=write_date WHERE id=%s', [self.id])

    def _admit(self):
        """Admite una solicitud: aplicación activa, dentro del plan y bajo su límite por minuto."""
        self.ensure_one()
        if not self.enabled:
            raise CheckoutError('APP_DISABLED', 'La aplicación está apagada en el ERP.', 403)
        if not self._within_plan():
            raise CheckoutError('PLAN_LIMIT', 'El plan contratado no incluye esta conexión de integración.', 403)
        limits = self._plan_limits()
        allowed = min(self.requests_per_minute, limits['rate']) if limits else self.requests_per_minute
        now = fields.Datetime.now()
        self.flush_recordset()
        self.env.cr.execute("""
            UPDATE erpec_checkout_app SET
                window_start = CASE WHEN window_start IS NULL OR window_start <= %(expired)s THEN %(now)s ELSE window_start END,
                window_count = CASE WHEN window_start IS NULL OR window_start <= %(expired)s THEN 1 ELSE COALESCE(window_count, 0) + 1 END
            WHERE id = %(id)s RETURNING window_count""",
            {'expired': now - timedelta(minutes=1), 'now': now, 'id': self.id})
        used = self.env.cr.fetchone()[0]
        self.invalidate_recordset(['window_start', 'window_count'])
        if used > allowed:
            raise CheckoutError('RATE_LIMITED', 'Se superó el límite de %d solicitudes por minuto.' % allowed, 429)


class Gateway(models.Model):
    _name = 'erpec.checkout.gateway'
    _description = 'Pasarela de una aplicación integrada'
    _rec_name = 'code'

    app_id = fields.Many2one('erpec.checkout.app', required=True, ondelete='cascade', string='Aplicación')
    company_id = fields.Many2one(related='app_id.company_id', store=True, string='Empresa')
    code = fields.Char('Código de pasarela', required=True, help='El mismo que envía el origen: payphone, deuna, stripe...')
    journal_id = fields.Many2one('account.journal', string='Diario de cobranza', required=True, ondelete='restrict',
                                 domain="[('type', 'in', ['bank', 'cash']), ('company_id', '=', company_id)]")
    _sql_constraints = [('code_unique', 'unique(app_id,code)', 'La pasarela ya está registrada en la aplicación.')]

    @api.constrains('code', 'journal_id', 'app_id')
    def _check_values(self):
        for record in self:
            if not GATEWAY_RE.fullmatch(record.code or ''):
                raise ValidationError('El código de pasarela usa minúsculas, números, guion o guion bajo.')
            if record.journal_id.type not in ('bank', 'cash') or record.journal_id.company_id != record.app_id.company_id:
                raise ValidationError('El diario de cobranza debe ser de banco o caja de la misma empresa.')

"""Emisión nativa con autoridad exclusiva, cola durable y datos compartidos con la vista previa."""
import logging
import re
from odoo import api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)
from . import secret_store

secret_store.register('erpec.fiscal.certificate', 'p12_encrypted', lambda record: 'cert:%d:p12' % record.id)
secret_store.register('erpec.fiscal.certificate', 'p12_password_encrypted', lambda record: 'cert:%d:password' % record.id)

NATIVE_MOVE_TYPES = ('out_invoice', 'out_refund')

_INTERNAL = object()
MAX_ATTEMPTS = 5
RETRY_DELAY_SECONDS = 60
POLL_DELAY_SECONDS = 30

# Autoservicio de carga del .p12 (adaptado de sinkroniq-mobile, backend/src/services/certificados/
# certificateLifecycleService.js: allowlist de CAs conocidas para el SRI, tope de tamaño de
# archivo y límite de intentos de verificación). Odoo no tiene un servicio de firma separado ni
# Redis en este proyecto, así que el límite de intentos se guarda en el propio registro en vez de
# un contador externo, y la "vista previa" se resuelve con un @api.onchange (corre en el cliente
# antes de guardar) en vez de un endpoint aparte.
MAX_P12_BYTES = 262144
MAX_VERIFY_ATTEMPTS = 5
VERIFY_WINDOW_MINUTES = 15
TRUSTED_CA_PATTERNS = [re.compile(p, re.IGNORECASE) for p in (
    r'security\s*data', r'banco\s*central\s*del?\s*ecuador', r'\bbce\b', r'\banf\s*ac\b',
    r'uanataca', r'datil', r'consejo\s*de\s*la\s*judicatura',
)]
SIGNATURE_PROBE_XML = (
    b'<factura id="comprobante" version="2.1.0"><infoTributaria><ambiente>1</ambiente>'
    b'<tipoEmision>1</tipoEmision><razonSocial>PRUEBA FIRMA ELECTRONICA</razonSocial>'
    b'<ruc>%(ruc)s</ruc><claveAcceso>' + b'0' * 49 + b'</claveAcceso><codDoc>01</codDoc>'
    b'<estab>001</estab><ptoEmi>001</ptoEmi><secuencial>000000000</secuencial>'
    b'<dirMatriz>PRUEBA</dirMatriz></infoTributaria></factura>'
)


class Journal(models.Model):
    _inherit = 'account.journal'

    ec_sri_ambiente = fields.Selection(
        [('1', 'Pruebas'), ('2', 'Producción')], string='Ambiente SRI', default='1', required=True,
        help='El SRI lleva secuenciales independientes por ambiente: los comprobantes de pruebas y de producción '
             'no pueden compartir numeración. Cada ambiente usa su propio diario (y por tanto su propio consecutivo).')
    ec_point_id = fields.Many2one('erpec.fiscal.point', string='Punto de emisión SRI', check_company=True, ondelete='restrict',
                                  help='Establecimiento y punto de emisión al que pertenece este diario.')

    @api.constrains('ec_point_id', 'l10n_ec_entity', 'l10n_ec_emission')
    def _check_point_numbers(self):
        for journal in self.filtered('ec_point_id'):
            point = journal.ec_point_id
            if journal.type == 'sale' and (journal.l10n_ec_entity, journal.l10n_ec_emission) != (point.establishment, point.emission):
                raise ValidationError('El establecimiento y el punto de emisión del diario deben coincidir con los del punto de emisión SRI.')

    def _sri_check_ambiente(self):
        """Ambiente en el que puede emitir este diario, o error. Producción solo desde un punto de
        emisión habilitado explícitamente; el ambiente del diario debe coincidir con el del punto."""
        self.ensure_one()
        ambiente = self.ec_sri_ambiente or '1'
        point = self.ec_point_id
        if point and point.ambiente != ambiente:
            raise ValidationError('Este diario es de %s pero el punto de emisión %s-%s está en %s; usa el diario de %s.' % (
                AMBIENTE_NAMES[ambiente], point.establishment, point.emission, AMBIENTE_NAMES[point.ambiente], AMBIENTE_NAMES[point.ambiente]))
        if ambiente == '2' and not (point and point.production_acknowledged):
            raise ValidationError('La emisión en producción requiere un punto de emisión habilitado para producción '
                                  '(Facturación electrónica > Establecimientos y puntos de emisión).')
        return ambiente


AMBIENTE_NAMES = {'1': 'pruebas', '2': 'producción'}
_POINT_INTERNAL = object()


class Establishment(models.Model):
    """Establecimiento (local o sucursal registrado en el RUC). Modelo padre de los puntos de emisión (cajas):
    la dirección se registra una sola vez y sale como dirEstablecimiento en los comprobantes. Diseño alineado con
    Establishment/EmissionPoint de sinkroniq-mobile (principal, activo, protección de borrado)."""
    _name = 'erpec.fiscal.establishment'
    _description = 'Establecimiento (SRI)'
    _check_company_auto = True
    _order = 'company_id, code'

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, ondelete='restrict', string='Empresa')
    code = fields.Char('Código', size=3, required=True, help='Código de 3 dígitos del establecimiento registrado en el RUC (001 es normalmente la matriz).')
    name = fields.Char('Nombre', required=True, help='Por ejemplo: PRINCIPAL o Sucursal Norte.')
    address = fields.Char('Dirección', required=True, help='Se imprime como dirEstablecimiento en los comprobantes de sus puntos de emisión.')
    is_principal = fields.Boolean('Establecimiento principal', help='Se propone por defecto cuando el usuario no tiene punto de emisión.')
    active = fields.Boolean(default=True, string='Activo')
    point_ids = fields.One2many('erpec.fiscal.point', 'establishment_id', string='Puntos de emisión')
    _sql_constraints = [('code_unique', 'unique(company_id,code)', 'Ya existe un establecimiento con este código en la empresa.')]

    @api.constrains('code')
    def _check_code(self):
        for record in self:
            if not re.fullmatch(r'[0-9]{3}', record.code or '') or int(record.code) == 0:
                raise ValidationError('El código del establecimiento requiere tres dígitos (001 a 999).')

    def _unset_other_principals(self):
        for record in self.filtered('is_principal'):
            others = self.search([('company_id', '=', record.company_id.id), ('is_principal', '=', True), ('id', '!=', record.id)])
            if others:
                others.with_context(_fiscal_establishment_internal=True).write({'is_principal': False})

    @api.model_create_multi
    def create(self, values_list):
        for values in values_list:
            company = values.get('company_id') or self.env.company.id
            if 'is_principal' not in values and not self.search_count([('company_id', '=', company)]):
                values['is_principal'] = True
        records = super().create(values_list)
        records._unset_other_principals()
        return records

    def write(self, values):
        if 'code' in values and any(record.point_ids and record.code != values['code'] for record in self):
            raise ValidationError('El código no se cambia cuando el establecimiento ya tiene puntos de emisión (los números de comprobante lo incluyen).')
        result = super().write(values)
        if values.get('is_principal') and not self.env.context.get('_fiscal_establishment_internal'):
            self._unset_other_principals()
        return result


class EmissionPoint(models.Model):
    _name = 'erpec.fiscal.point'
    _description = 'Establecimiento y punto de emisión (SRI)'
    _check_company_auto = True
    _order = 'company_id, establishment, emission'

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, ondelete='restrict', string='Empresa')
    establishment_id = fields.Many2one('erpec.fiscal.establishment', string='Establecimiento', check_company=True, ondelete='restrict',
                                       help='Local o sucursal al que pertenece la caja. Puedes crearlo desde aquí con su nombre y dirección.')
    establishment = fields.Char(related='establishment_id.code', store=True, readonly=True, string='Código de establecimiento')
    establishment_name = fields.Char(related='establishment_id.name', string='Nombre del establecimiento')
    establishment_address = fields.Char(related='establishment_id.address', string='Dirección del establecimiento')
    emission = fields.Char('Punto de emisión', size=3, required=True, help='Código de 3 dígitos de la caja o punto de venta dentro del establecimiento.')
    name = fields.Char('Nombre del punto de emisión', required=True, help='Por ejemplo: Caja 1.')
    ambiente = fields.Selection([('1', 'Pruebas'), ('2', 'Producción')], default='1', required=True, readonly=True,
                                string='Ambiente vigente', help='Se cambia con los botones de habilitación, no se edita directamente.')
    production_acknowledged = fields.Boolean('Producción habilitada por el responsable', readonly=True, copy=False)
    production_by = fields.Many2one('res.users', readonly=True, copy=False, string='Habilitado por')
    production_at = fields.Datetime(readonly=True, copy=False, string='Habilitado el')
    active = fields.Boolean(default=True, string='Activo')
    journal_ids = fields.One2many('account.journal', 'ec_point_id', string='Diarios (un consecutivo por ambiente)')
    notice = fields.Text(readonly=True, copy=False, string='Aviso')
    _sql_constraints = [('point_unique', 'unique(company_id,establishment,emission)', 'Ya existe este establecimiento y punto de emisión en la empresa.')]

    @api.constrains('establishment_id')
    def _check_establishment(self):
        for point in self:
            if not point.establishment_id:
                raise ValidationError('Selecciona el establecimiento del punto de emisión.')

    @api.constrains('establishment', 'emission')
    def _check_codes(self):
        for point in self:
            for value in (point.establishment, point.emission):
                if not re.fullmatch(r'[0-9]{3}', value or '') or int(value) == 0:
                    raise ValidationError('Establecimiento y punto de emisión requieren tres dígitos (001 a 999).')

    def write(self, values):
        if any(key in values for key in ('ambiente', 'production_acknowledged', 'production_by', 'production_at', 'company_id')) \
                and self.env.context.get('_fiscal_point_internal') is not _POINT_INTERNAL:
            raise ValidationError('El ambiente se cambia con las acciones de habilitación.')
        if ('establishment_id' in values or 'emission' in values) and any(point.journal_ids for point in self):
            raise ValidationError('El establecimiento y el punto de emisión no se cambian cuando ya tienen diarios; crea un punto nuevo.')
        return super().write(values)

    def _next_sequence(self, kind):
        """Siguiente secuencial (9 dígitos) del punto para un tipo de comprobante propio (p. ej. 'liquidation'),
        en el ambiente vigente: pruebas y producción nunca comparten numeración."""
        self.ensure_one()
        code = 'erpec.fiscal.point.%s.%s.%s.%s' % (kind, self.ambiente, self.establishment, self.emission)
        sequence = self.env['ir.sequence'].sudo().search([('code', '=', code), ('company_id', '=', self.company_id.id)], limit=1)
        if not sequence:
            sequence = self.env['ir.sequence'].sudo().create({
                'name': '%s %s-%s (%s)' % (kind, self.establishment, self.emission, AMBIENTE_NAMES[self.ambiente]),
                'code': code, 'company_id': self.company_id.id, 'padding': 9, 'number_next': 1, 'implementation': 'no_gap'})
        return '%s-%s-%s' % (self.establishment, self.emission, sequence.next_by_id())

    def _internal_write(self, values):
        return self.with_context(_fiscal_point_internal=_POINT_INTERNAL).write(values)

    def _ensure_journal(self):
        """Un diario de ventas por punto y ambiente: el consecutivo de pruebas nunca se reutiliza en producción.
        Antes de crear uno nuevo se ADOPTA un diario de ventas existente sin punto con el mismo establecimiento,
        punto de emisión y ambiente (así no se duplican diarios ni se pierde el historial de numeración)."""
        self.ensure_one()
        Journal = self.env['account.journal'].with_context(active_test=False)
        journal = Journal.search([('ec_point_id', '=', self.id), ('ec_sri_ambiente', '=', self.ambiente), ('type', '=', 'sale')], limit=1)
        if not journal:
            journal = Journal.search([('company_id', '=', self.company_id.id), ('type', '=', 'sale'), ('ec_point_id', '=', False),
                                      ('l10n_ec_entity', '=', self.establishment), ('l10n_ec_emission', '=', self.emission),
                                      ('ec_sri_ambiente', '=', self.ambiente)], limit=1)
            if journal:
                journal.write({'ec_point_id': self.id, 'l10n_latam_use_documents': True})
        if journal:
            if not journal.active:
                journal.active = True
            return journal
        prefix = 'FP' if self.ambiente == '1' else 'FR'
        number = 1
        while Journal.search_count([('company_id', '=', self.company_id.id), ('code', '=', '%s%03d' % (prefix, number))]):
            number += 1
        return self.env['account.journal'].create({
            'name': 'Facturación %s-%s %s (%s)' % (self.establishment, self.emission, self.name, AMBIENTE_NAMES[self.ambiente]),
            'code': '%s%03d' % (prefix, number), 'type': 'sale', 'company_id': self.company_id.id,
            'l10n_latam_use_documents': True, 'l10n_ec_entity': self.establishment, 'l10n_ec_emission': self.emission,
            'ec_point_id': self.id, 'ec_sri_ambiente': self.ambiente})

    def action_create_liquidation_journal(self):
        self.ensure_one()
        journal = self._ensure_liquidation_journal()
        return {'type': 'ir.actions.act_window', 'res_model': 'account.journal', 'res_id': journal.id, 'view_mode': 'form'}

    def _ensure_liquidation_journal(self):
        """Diario de compras dedicado a las liquidaciones de compra del punto y ambiente vigente (el
        consecutivo lo asigna el sistema, a diferencia de las facturas de proveedores)."""
        self.ensure_one()
        Journal = self.env['account.journal'].with_context(active_test=False)
        journal = Journal.search([('ec_point_id', '=', self.id), ('ec_sri_ambiente', '=', self.ambiente), ('type', '=', 'purchase')], limit=1)
        if not journal:
            prefix = 'LP' if self.ambiente == '1' else 'LR'
            number = 1
            while Journal.search_count([('company_id', '=', self.company_id.id), ('code', '=', '%s%03d' % (prefix, number))]):
                number += 1
            journal = self.env['account.journal'].create({
                'name': 'Liquidaciones de compra %s-%s (%s)' % (self.establishment, self.emission, AMBIENTE_NAMES[self.ambiente]),
                'code': '%s%03d' % (prefix, number), 'type': 'purchase', 'company_id': self.company_id.id,
                'l10n_latam_use_documents': True, 'ec_point_id': self.id, 'ec_sri_ambiente': self.ambiente})
        elif not journal.active:
            journal.active = True
        return journal

    @api.model
    def migrate_journals(self, dry_run=True):
        """Lleva los diarios de ventas existentes (con establecimiento y punto de emisión) a puntos SRI, sin tocar
        comprobantes. Con dry_run=True solo informa. Casos: (1) sin punto equivalente: crea el punto si la empresa
        tiene dirección, si no queda 'requiere datos'; (2) punto existente cuyo diario propio está vacío: lo archiva y
        adopta el diario con historial; (3) ambos con movimientos: conflicto, no se toca."""
        if not self.env.user.has_group('account.group_account_manager'):
            raise ValidationError('Solo un responsable contable puede migrar diarios a puntos de emisión.')
        Journal = self.env['account.journal'].with_context(active_test=False)
        Move = self.env['account.move'].with_context(active_test=False)
        report = []
        candidates = Journal.search([('type', '=', 'sale'), ('ec_point_id', '=', False), ('l10n_ec_entity', '!=', False),
                                     ('l10n_ec_emission', '!=', False), ('l10n_latam_use_documents', '=', True)])
        for journal in candidates:
            entry = {'journal': '%s %s' % (journal.code, journal.name), 'company': journal.company_id.name,
                     'point': '%s-%s' % (journal.l10n_ec_entity, journal.l10n_ec_emission)}
            if not (re.fullmatch(r'[0-9]{3}', journal.l10n_ec_entity) and re.fullmatch(r'[0-9]{3}', journal.l10n_ec_emission)):
                report.append(dict(entry, action='omitido', detail='establecimiento o punto de emisión inválidos'))
                continue
            point = self.with_context(active_test=False).search([('company_id', '=', journal.company_id.id),
                                                                  ('establishment', '=', journal.l10n_ec_entity),
                                                                  ('emission', '=', journal.l10n_ec_emission)], limit=1)
            if not point:
                if not journal.company_id.street:
                    report.append(dict(entry, action='requiere datos', detail='la empresa no tiene dirección; crea el punto manualmente con su dirección de establecimiento'))
                    continue
                report.append(dict(entry, action='crear punto y adoptar diario', detail='dirección tomada de la empresa; revísala en el punto'))
                if not dry_run:
                    self.create({'company_id': journal.company_id.id, 'establishment': journal.l10n_ec_entity, 'emission': journal.l10n_ec_emission,
                                 'establishment_name': 'Establecimiento %s' % journal.l10n_ec_entity, 'establishment_address': journal.company_id.street,
                                 'name': 'Punto %s' % journal.l10n_ec_emission, 'ambiente': journal.ec_sri_ambiente})
                continue
            if point.ambiente != journal.ec_sri_ambiente:
                report.append(dict(entry, action='omitido', detail='el diario es de %s y el punto está en %s' % (AMBIENTE_NAMES[journal.ec_sri_ambiente], AMBIENTE_NAMES[point.ambiente])))
                continue
            own = Journal.search([('ec_point_id', '=', point.id), ('ec_sri_ambiente', '=', point.ambiente), ('type', '=', 'sale')], limit=1)
            if own and Move.search_count([('journal_id', '=', own.id)]):
                if Move.search_count([('journal_id', '=', journal.id)]):
                    report.append(dict(entry, action='conflicto', detail='el diario %s y el %s del punto tienen movimientos; requiere decisión manual' % (journal.code, own.code)))
                    continue
                report.append(dict(entry, action='omitido', detail='el punto ya tiene el diario %s con historial; %s queda sin punto' % (own.code, journal.code)))
                continue
            report.append(dict(entry, action='adoptar diario' + (' y archivar %s (sin movimientos)' % own.code if own else ''),
                               detail='se conservan los comprobantes y su numeración'))
            if not dry_run:
                if own:
                    own.write({'ec_point_id': False, 'active': False})
                journal.write({'ec_point_id': point.id})
        return report

    def action_import_from_journals(self):
        report = self.migrate_journals(dry_run=False)
        lines = ['%s [%s]: %s' % (item['journal'], item['point'], item['action']) for item in report] or ['No hay diarios de ventas por migrar.']
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'title': 'Importación de diarios', 'message': '\n'.join(lines), 'sticky': True, 'type': 'info', 'next': {'type': 'ir.actions.client', 'tag': 'reload'}}}

    @api.model_create_multi
    def create(self, values_list):
        Establishment = self.env['erpec.fiscal.establishment']
        for values in values_list:
            # Compatibilidad: se acepta el código/nombre/dirección del establecimiento y se busca o crea el registro.
            if 'establishment_id' not in values and values.get('establishment'):
                company = values.get('company_id') or self.env.company.id
                establishment = Establishment.with_context(active_test=False).search([('company_id', '=', company), ('code', '=', values['establishment'])], limit=1)
                if not establishment:
                    establishment = Establishment.create({
                        'company_id': company, 'code': values['establishment'],
                        'name': values.get('establishment_name') or 'Establecimiento %s' % values['establishment'],
                        'address': values.get('establishment_address') or '-'})
                values['establishment_id'] = establishment.id
            for legacy in ('establishment', 'establishment_name', 'establishment_address'):
                values.pop(legacy, None)
        points = super().create(values_list)
        for point in points:
            point._ensure_journal()
        return points

    @api.model
    def audit_integrity(self):
        """Verificación de integridad de la configuración (equivalente a la auditoría de establecimientos de
        sinkroniq-mobile). Solo lectura: devuelve una lista de hallazgos, vacía si todo está bien."""
        Journal = self.env['account.journal'].with_context(active_test=False)
        findings = []
        for journal in Journal.search([('type', '=', 'sale'), ('active', '=', True), ('ec_point_id', '=', False), ('l10n_ec_entity', '!=', False),
                                       ('l10n_ec_emission', '!=', False), ('l10n_latam_use_documents', '=', True)]):
            findings.append('Diario de ventas %s (%s) con %s-%s sin punto de emisión SRI.' % (journal.code, journal.company_id.name, journal.l10n_ec_entity, journal.l10n_ec_emission))
        for point in self.with_context(active_test=False).search([]):
            active = Journal.search([('ec_point_id', '=', point.id), ('ec_sri_ambiente', '=', point.ambiente), ('type', '=', 'sale'), ('active', '=', True)])
            if not active:
                findings.append('El punto %s-%s (%s) no tiene diario de ventas activo en %s.' % (point.establishment, point.emission, point.company_id.name, AMBIENTE_NAMES[point.ambiente]))
            if len(active) > 1:
                findings.append('El punto %s-%s tiene %d diarios de ventas activos en el mismo ambiente.' % (point.establishment, point.emission, len(active)))
            if not point.establishment_id:
                findings.append('El punto %s (%s) no tiene establecimiento.' % (point.emission, point.company_id.name))
        for company in self.env['res.company'].search([]):
            establishments = self.env['erpec.fiscal.establishment'].search([('company_id', '=', company.id)])
            if establishments and not establishments.filtered('is_principal'):
                findings.append('La empresa %s tiene establecimientos pero ninguno principal.' % company.name)
        return findings

    def action_enable_production(self):
        self.ensure_one()
        if not self.env.user.has_group('account.group_account_manager'):
            raise ValidationError('Solo un responsable contable puede habilitar producción.')
        if self.ambiente == '2':
            return True
        certificate = self.env['erpec.fiscal.certificate'].search([('company_id', '=', self.company_id.id)], limit=1)
        if not certificate or not certificate.verified or not certificate.issuer_trusted:
            raise ValidationError('Producción requiere el certificado de firma verificado y emitido por una entidad certificadora reconocida.')
        self._internal_write({'ambiente': '2', 'production_acknowledged': True, 'production_by': self.env.user.id,
                              'production_at': fields.Datetime.now(),
                              'notice': 'Producción habilitada: los comprobantes se numeran con el diario de producción y son documentos fiscales reales.'})
        self._ensure_journal()
        return True

    def action_enable_testing(self):
        self.ensure_one()
        if not self.env.user.has_group('account.group_account_manager'):
            raise ValidationError('Solo un responsable contable puede cambiar el ambiente.')
        if self.ambiente == '1':
            return True
        self._internal_write({'ambiente': '1', 'production_acknowledged': False,
                              'notice': 'Vuelto a pruebas: se usa el diario de pruebas con su propio consecutivo.'})
        self._ensure_journal()
        return True


class Users(models.Model):
    _inherit = 'res.users'

    ec_point_id = fields.Many2one('erpec.fiscal.point', string='Punto de emisión predeterminado', check_company=True,
                                  help='Se propone al crear guías de remisión y otros comprobantes de este usuario.')

    ec_allowed_point_ids = fields.Many2many(
        'erpec.fiscal.point', 'erpec_user_point_rel', 'user_id', 'point_id', string='Puntos de emisión permitidos',
        help='Si se indican, este usuario solo puede contabilizar y emitir comprobantes de venta con estos puntos. '
             'Vacío = sin restricción. Lo define un administrador; el propio usuario no puede ampliarlo.')

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + ['ec_point_id']

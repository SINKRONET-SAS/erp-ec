"""Certificado de firma: carga, cifrado y verificación."""
import base64
import hashlib
from datetime import timedelta
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.addons.erpec_fiscal_native import xades
from . import secret_store
from .models import MAX_P12_BYTES, MAX_VERIFY_ATTEMPTS, SIGNATURE_PROBE_XML, TRUSTED_CA_PATTERNS, VERIFY_WINDOW_MINUTES


class Certificate(models.Model):
    _name = 'erpec.fiscal.certificate'
    _description = 'Certificado de firma electrónica (SRI)'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, ondelete='restrict', string='Empresa')
    # Autoservicio: la empresa (cliente) del propio inquilino puede cargar y reemplazar su
    # certificado -- ampliado de solo base.group_system a incluir account.group_account_user.
    # Cambio de postura deliberado: mismo nivel de protección de reposo que la credencial de
    # PayPhone (sin cifrado adicional, solo permisos), pero ahora el grupo con acceso incluye al
    # cliente dueño de la empresa, no solo administración interna -- es el requisito explícito de
    # este incremento (autoservicio real para clientes, modelo multi-tenant de OP08).
    # El archivo y la contraseña NUNCA se guardan en claro: p12_file/p12_password son solo de entrada (se leen siempre
    # vacíos) y su inverso los cifra (ver secret_store.py). Solo el servidor los descifra, al firmar.
    p12_file = fields.Binary('Cargar o reemplazar archivo .p12', compute='_compute_secret_inputs', inverse='_inverse_p12_file',
                             groups='base.group_system,account.group_account_user', attachment=False)
    p12_password = fields.Char('Contraseña del .p12 (se guarda cifrada)', compute='_compute_secret_inputs', inverse='_inverse_p12_password',
                               groups='base.group_system,account.group_account_user')
    p12_encrypted = fields.Char('Archivo .p12 cifrado', groups='base.group_system', copy=False, readonly=True)
    p12_password_encrypted = fields.Char('Contraseña cifrada', groups='base.group_system', copy=False, readonly=True)
    p12_loaded = fields.Boolean('Certificado cargado (cifrado)', readonly=True, copy=False)
    p12_fingerprint = fields.Char('Huella del archivo (SHA-256)', readonly=True, copy=False)
    verified = fields.Boolean('Verificado', readonly=True, copy=False)
    subject_summary = fields.Char('Titular (según certificado)', readonly=True, copy=False)
    issuer_summary = fields.Char('Entidad certificadora', readonly=True, copy=False)
    issuer_trusted = fields.Boolean('Entidad certificadora reconocida', readonly=True, copy=False)
    not_valid_before = fields.Datetime('Vigente desde', readonly=True, copy=False)
    not_valid_after = fields.Datetime('Vigente hasta', readonly=True, copy=False)
    checked_at = fields.Datetime('Última comprobación', readonly=True, copy=False)
    signature_tested = fields.Boolean('Firma de prueba realizada', readonly=True, copy=False)
    signature_tested_at = fields.Datetime('Última prueba de firma', readonly=True, copy=False)
    verify_attempts = fields.Integer('Intentos de verificación', readonly=True, copy=False, default=0)
    verify_window_start = fields.Datetime('Inicio de ventana de intentos', readonly=True, copy=False)
    notice = fields.Text('Estado', readonly=True, default='Cargar el archivo .p12 y su contraseña, luego verificar.')
    _sql_constraints = [('one_company', 'unique(company_id)', 'Ya existe un certificado para esta empresa.')]

    def _compute_secret_inputs(self):
        self.p12_file = False
        self.p12_password = False

    def _secret_context(self, name):
        self.ensure_one()
        return 'cert:%d:%s' % (self.id, name)

    def _inverse_p12_file(self):
        for record in self:
            if not record.p12_file:
                continue
            raw = base64.b64decode(record.p12_file)
            if len(raw) > MAX_P12_BYTES:
                raise ValidationError('El archivo .p12 supera el tamaño máximo permitido (%d KB).' % (MAX_P12_BYTES // 1024))
            record.sudo().write({
                'p12_encrypted': secret_store.encrypt(raw, record._secret_context('p12')),
                'p12_loaded': True, 'p12_fingerprint': hashlib.sha256(raw).hexdigest(),
                'verified': False, 'signature_tested': False, 'signature_tested_at': False,
                'notice': 'Certificado cargado y cifrado. Verifícalo para usarlo.'})

    def _inverse_p12_password(self):
        for record in self:
            if not record.p12_password:
                continue
            record.sudo().write({
                'p12_password_encrypted': secret_store.encrypt(record.p12_password.encode('utf-8'), record._secret_context('password')),
                'verified': False, 'signature_tested': False, 'signature_tested_at': False,
                'notice': 'Contraseña guardada cifrada. Verifica el certificado para usarlo.'})

    def _signing_material(self):
        """(bytes del .p12, contraseña en bytes), descifrados solo en memoria y solo para firmar o verificar."""
        self.ensure_one()
        record = self.sudo()
        if not record.p12_encrypted or not record.p12_password_encrypted:
            raise ValidationError('Carga el archivo .p12 y su contraseña.')
        try:
            return (secret_store.decrypt(record.p12_encrypted, record._secret_context('p12')),
                    secret_store.decrypt(record.p12_password_encrypted, record._secret_context('password')))
        except secret_store.SecretError as error:
            raise ValidationError(str(error)) from error

    @api.onchange('p12_file', 'p12_password')
    def _onchange_p12_preview(self):
        """Vista previa sin persistir: valida en memoria al elegir el archivo/clave, antes de
        guardar -- equivalente al endpoint separado de "preview" de sinkroniq-mobile, pero
        resuelto con el ciclo de onchange propio de Odoo (no llega a la base de datos)."""
        if not self.p12_file or not self.p12_password:
            return
        try:
            p12_bytes = base64.b64decode(self.p12_file)
        except (TypeError, ValueError):
            self.notice = 'El archivo .p12 no es válido.'
            return
        ruc = self.company_id.vat or ''
        try:
            _key, cert, _chain = xades.credentials(p12_bytes, self.p12_password.encode('utf-8'), ruc)
            trusted = self._issuer_trusted(cert.issuer.rfc4514_string())
            preview = 'Vista previa: certificado válido para %s, vigente hasta %s.' % (
                cert.subject.rfc4514_string(), cert.not_valid_after_utc.date().isoformat())
            if not trusted:
                preview += ' Advertencia: la entidad certificadora no está en el catálogo local de CAs reconocidas por el SRI; verifícala manualmente.'
            self.notice = preview
        except ValueError as error:
            self.notice = 'Vista previa: ' + str(error)

    @staticmethod
    def _issuer_trusted(issuer_text):
        return any(pattern.search(issuer_text or '') for pattern in TRUSTED_CA_PATTERNS)

    def _check_verify_rate(self):
        self.ensure_one()
        now = fields.Datetime.now()
        window_start = self.verify_window_start
        if not window_start or now - window_start > timedelta(minutes=VERIFY_WINDOW_MINUTES):
            self.write({'verify_attempts': 0, 'verify_window_start': now})
            return
        if self.verify_attempts >= MAX_VERIFY_ATTEMPTS:
            raise UserError('Demasiados intentos de verificación. Espera %d minutos e inténtalo de nuevo.' % VERIFY_WINDOW_MINUTES)

    def action_verify(self):
        self.ensure_one()
        self.check_access('write')
        self._check_verify_rate()
        p12_bytes, password = self._signing_material()
        ruc = self.company_id.vat or ''
        try:
            _key, cert, _chain = xades.credentials(p12_bytes, password, ruc)
            issuer_text = cert.issuer.rfc4514_string()
            trusted = self._issuer_trusted(issuer_text)
            notice = 'Certificado verificado: firma RSA válida, vigente, y coincide con el RUC de la empresa.'
            if not trusted:
                notice += ' Advertencia: la entidad certificadora no está en el catálogo local de CAs reconocidas por el SRI; verifícala manualmente antes de usarla en producción.'
            values = {
                'verified': True,
                'subject_summary': cert.subject.rfc4514_string(),
                'issuer_summary': issuer_text,
                'issuer_trusted': trusted,
                'not_valid_before': cert.not_valid_before_utc.replace(tzinfo=None),
                'not_valid_after': cert.not_valid_after_utc.replace(tzinfo=None),
                'notice': notice,
                'signature_tested': False,
                'signature_tested_at': False,
            }
        except ValueError as error:
            values = {'verified': False, 'notice': 'No se pudo verificar: ' + str(error)}
        self.write(dict(values, checked_at=fields.Datetime.now(), verify_attempts=self.verify_attempts + 1))
        return True

    def action_test_signature(self):
        """Firma un XML sintético mínimo (no un comprobante real ni un envío al SRI) para
        confirmar que el certificado puede firmar de verdad -- credentials() solo confirma que el
        .p12 abre y coincide con el RUC, no que xades.sign() completa sin error sobre un documento
        real. Mismo objetivo que probarFirma()/probeCertificateSignature() de sinkroniq-mobile,
        sin necesitar un servicio de firma aparte ni tocar la red."""
        self.ensure_one()
        self.check_access('write')
        if not self.verified:
            raise UserError('Verifica el certificado antes de probar la firma.')
        p12_bytes, password = self._signing_material()
        ruc = self.company_id.vat or ''
        probe_xml = SIGNATURE_PROBE_XML % {b'ruc': ruc.encode('utf-8')}
        try:
            signed = xades.sign(probe_xml, p12_bytes, password, ruc)
            xades.verify(signed, xades.credentials(p12_bytes, password, ruc)[1])
            self.write({
                'signature_tested': True,
                'signature_tested_at': fields.Datetime.now(),
                'notice': 'Certificado verificado y firma de prueba exitosa: el certificado puede firmar comprobantes.',
            })
        except ValueError as error:
            self.write({'signature_tested': False, 'notice': 'La prueba de firma falló: ' + str(error)})
        return True

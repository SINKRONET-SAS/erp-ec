import logging
from urllib.parse import urlsplit

from lxml import html

from odoo import api, models

_logger = logging.getLogger(__name__)

PRODUCT_NAME = 'ERP EC'
# Destino inalcanzable: los servicios de pago del proveedor del núcleo (créditos IAP, SMS, correo postal) no se ofrecen.
BLOCKED_ENDPOINT = 'http://127.0.0.1:9'
PAID_ENDPOINTS = ('iap.endpoint', 'iap.partner_autocomplete.endpoint', 'enrich.endpoint', 'sms.endpoint',
                  'snailmail.endpoint')
DISABLED_CRONS = ('mail.ir_cron_module_update_notification', 'digest.ir_cron_digest_scheduler_action',
                  'base_vat.vies_iap_check_update')
# Plantillas del núcleo sin enlaces publicitarios cuyo texto nombra al proveedor como si fuera el producto.
RENAMED_TEMPLATES = ('auth_totp_mail.mail_template_totp_invite',)
VENDOR_SENDER = 'odoobot@example.com'
# Dirección reservada que no entrega: el remitente real se configura con el servidor de correo saliente.
NEUTRAL_SENDER = 'no-reply@example.invalid'
PROMOTION_LINK = ".//a[contains(@href, 'odoo.com') or contains(@t-attf-href, 'odoo.com')]"
# Una fila de publicidad solo contiene el rótulo y el enlace; con más palabras hay contenido que se conserva.
PROMOTION_MAX_WORDS = 6

INVITATION_SUBJECT = ('{{ object.create_uid.name }} de {{ object.company_id.name }} '
                      'te invita a usar ERP EC')
INVITATION_BODY = """
<div style="margin: 0; padding: 16px; font-family: Verdana, Arial, sans-serif; font-size: 13px; color: #454748;">
    <p>Hola <t t-out="object.name or ''"></t>:</p>
    <p><t t-out="object.create_uid.name or ''"></t> te invitó a usar el ERP de
        <strong><t t-out="object.company_id.name or ''"></t></strong>.</p>
    <p><a t-att-href="object.partner_id._get_signup_url()"
          style="display: inline-block; padding: 8px 16px; background-color: #155e75; color: #ffffff; text-decoration: none; border-radius: 5px;">Activar mi acceso</a></p>
    <t t-set="validity_days" t-value="int(int(object.env['ir.config_parameter'].sudo().get_param('auth_signup.signup.validity.hours', 144)) / 24)"></t>
    <p>El enlace es válido durante <t t-out="validity_days"></t> días.</p>
    <p>Dirección de acceso: <a t-att-href="object.get_base_url()" t-out="object.get_base_url()"></a><br/>
        Usuario: <a t-attf-href="/web/login?login={{ object.email }}" t-out="object.email or ''"></a></p>
    <p>Si no esperabas esta invitación, puedes ignorar este mensaje.</p>
    <p style="font-size: 11px; color: #555555;">ERP EC · SINKRONET</p>
</div>
"""


class ErpecIdentity(models.AbstractModel):
    _name = 'erpec.identity'
    _description = 'Identidad del producto ERP EC'

    @api.model
    def _apply(self):
        """Ajustes de datos que no se pueden expresar como vistas. Se ejecuta en cada actualización del módulo
        y puede repetirse: solo cambia valores que aún son los originales del núcleo."""
        self._apply_parameters()
        self._apply_scheduled_actions()
        self._apply_system_partner()
        self._apply_mail_templates()
        return True

    @api.model
    def _apply_parameters(self):
        parameters = self.env['ir.config_parameter'].sudo()
        if parameters.get_param('web.web_app_name') in (False, '', 'Odoo'):
            parameters.set_param('web.web_app_name', PRODUCT_NAME)
        for key in PAID_ENDPOINTS:
            current = parameters.get_param(key)
            host = urlsplit(current or '').hostname or ''
            if not current or host == 'odoo.com' or host.endswith('.odoo.com'):
                parameters.set_param(key, BLOCKED_ENDPOINT)

    @api.model
    def _apply_scheduled_actions(self):
        for xmlid in DISABLED_CRONS:
            cron = self.env.ref(xmlid, raise_if_not_found=False)
            if cron:
                cron.sudo().active = False
            else:
                _logger.info('Identidad ERP EC: la acción programada %s no existe en esta base.', xmlid)

    @api.model
    def _apply_system_partner(self):
        partner = self.env.ref('base.partner_root').sudo()
        if partner.name == 'OdooBot':
            partner.name = 'Asistente ERP EC'
        if partner.email == VENDOR_SENDER:
            partner.email = NEUTRAL_SENDER

    @api.model
    def _apply_mail_templates(self):
        templates = self.env['mail.template'].sudo().with_context(active_test=False)
        invitation = self.env.ref('auth_signup.set_password_email')
        for code, _name in self.env['res.lang'].sudo().get_installed():
            localized = templates.with_context(lang=code)
            current = localized.browse(invitation.id)
            if 'Odoo' in (current.subject or '') or 'Odoo' in (current.body_html or ''):
                current.write({'subject': INVITATION_SUBJECT, 'body_html': INVITATION_BODY})
            for xmlid in RENAMED_TEMPLATES:
                renamed = self.env.ref(xmlid, raise_if_not_found=False)
                if not renamed:
                    continue
                renamed = localized.browse(renamed.id)
                for field in ('subject', 'body_html'):
                    value = str(renamed[field] or '')
                    if 'Odoo' in value:
                        renamed[field] = value.replace('Odoo', PRODUCT_NAME)
            for template in localized.search([]):
                body = str(template.body_html or '')
                cleaned = self._strip_promotion(body) if body.strip() else None
                if cleaned is not None:
                    template.body_html = cleaned

    @api.model
    def _strip_promotion(self, body):
        """Quita las filas publicitarias; devuelve None si no hay enlaces del proveedor del núcleo."""
        root = html.fragment_fromstring(body, create_parent='div')
        links = root.xpath(PROMOTION_LINK)
        if not links:
            return None
        for link in links:
            if not any(parent is root for parent in link.iterancestors()):
                continue  # Ya salió junto con una fila retirada.
            table = link.xpath('ancestor::table[1]')
            row = table[0].xpath('ancestor::tr[1]') if table else []
            if row and len(row[0].text_content().split()) <= PROMOTION_MAX_WORDS:
                row[0].drop_tree()
            else:
                link.drop_tag()  # Conserva el texto: no se elimina contenido propio de la plantilla.
        return (root.text or '') + ''.join(html.tostring(child, encoding='unicode') for child in root)

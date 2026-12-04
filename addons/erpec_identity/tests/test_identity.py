"""Marca propia en las superficies visibles, sin perder créditos ni licencias."""
import json
import re
from pathlib import Path
from unittest.mock import patch

from lxml import etree

from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tools import config

from ..controllers.main import CORE_COMMIT
from ..models.identity import BLOCKED_ENDPOINT, DISABLED_CRONS, PAID_ENDPOINTS

LAYOUTS = ('mail.mail_notification_layout', 'mail.mail_notification_light',
           'mail.mail_notification_layout_with_responsible_signature')


@tagged('post_install', '-at_install')
class IdentityCase(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env['erpec.identity']._apply()

    def _combined(self, xmlid):
        return etree.tostring(self.env.ref(xmlid)._get_combined_arch(), encoding='unicode')

    def test_mail_layouts_keep_unfollow_without_promotion(self):
        for xmlid in LAYOUTS:
            arch = self._combined(xmlid)
            self.assertNotIn('odoo.com', arch, xmlid)
            self.assertIn('id="mail_unfollow"', arch, xmlid)
            self.assertIn('/mail/unfollow', arch, xmlid)
        for xmlid in ('auth_signup.reset_password_email', 'auth_signup.alert_login_new_device',
                      'portal.portal_record_sidebar'):
            self.assertNotIn('odoo.com', self._combined(xmlid), xmlid)

    def test_no_stored_mail_template_promotes_the_core_vendor(self):
        templates = self.env['mail.template'].with_context(active_test=False).search([])
        offenders = [template.display_name for template in templates
                     if re.search(r'odoo\.com', str(template.body_html or '')) or 'Odoo' in (template.subject or '')]
        self.assertFalse(offenders)

    def test_invitation_keeps_signup_link_and_drops_vendor_name(self):
        user = new_test_user(self.env, login='identidad_invitado', email='invitado@example.com',
                             groups='base.group_user')
        template = self.env.ref('auth_signup.set_password_email')
        mail = self.env['mail.mail'].browse(template.send_mail(user.id, force_send=False))
        self.assertIn('ERP EC', mail.subject)
        self.assertNotIn('Odoo', mail.subject)
        self.assertNotIn('Odoo', str(mail.body_html))
        self.assertIn('token=', str(mail.body_html))
        self.assertIn('login=invitado@example.com', str(mail.body_html))

    def test_other_welcome_mails_keep_their_content(self):
        user = new_test_user(self.env, login='identidad_alta', email='alta@example.com', groups='base.group_portal')
        template = self.env.ref('auth_signup.mail_template_user_signup_account_created')
        body = str(self.env['mail.mail'].browse(template.send_mail(user.id, force_send=False)).body_html)
        self.assertNotIn('odoo.com', body)
        self.assertIn('auth_login=alta@example.com', body)

    def test_strip_promotion_preserves_own_content(self):
        body = ('<table><tr><td>Contenido propio</td></tr><tr><td><table><tr><td>Powered by '
                '<a href="https://www.odoo.com">Odoo</a></td></tr></table></td></tr></table>'
                '<p>Una frase larga que menciona <a href="https://www.odoo.com">un enlace</a> dentro del texto.</p>')
        cleaned = self.env['erpec.identity']._strip_promotion(body)
        self.assertNotIn('odoo.com', cleaned)
        self.assertNotIn('Powered by', cleaned)
        self.assertIn('Contenido propio', cleaned)
        self.assertIn('un enlace', cleaned)
        self.assertIsNone(self.env['erpec.identity']._strip_promotion('<p>Sin enlaces</p>'))

    def test_paid_services_and_vendor_calls_are_disabled(self):
        parameters = self.env['ir.config_parameter'].sudo()
        for key in PAID_ENDPOINTS:
            self.assertEqual(parameters.get_param(key), BLOCKED_ENDPOINT, key)
        self.assertEqual(parameters.get_param('web.web_app_name'), 'ERP EC')
        for xmlid in DISABLED_CRONS:
            cron = self.env.ref(xmlid, raise_if_not_found=False)
            self.assertFalse(cron and cron.active, xmlid)
        self.assertNotIn('odoo', (self.env.ref('base.partner_root').email or '').lower())
        for xmlid in ('base.menu_third_party', 'base.menu_theme_store'):
            self.assertFalse(self.env.ref(xmlid).active, xmlid)

    def test_reapplying_keeps_operator_choices(self):
        parameters = self.env['ir.config_parameter'].sudo()
        parameters.set_param('sms.endpoint', 'https://sms.proveedor.example')
        template = self.env.ref('auth_signup.set_password_email')
        template.subject = 'Asunto elegido por la empresa'
        template.body_html = '<p>Texto elegido por la empresa</p>'
        self.env['erpec.identity']._apply()
        self.assertEqual(parameters.get_param('sms.endpoint'), 'https://sms.proveedor.example')
        self.assertEqual(template.subject, 'Asunto elegido por la empresa')

    def test_apps_do_not_offer_paid_edition(self):
        modules = self.env['ir.module.module']
        for xmlid, view_type in (('base.module_form', 'form'), ('base.module_view_kanban', 'kanban')):
            arch = modules.get_view(view_id=self.env.ref(xmlid).id, view_type=view_type)['arch']
            self.assertNotIn('odoo.com/pricing', arch, xmlid)
        self.assertIn("('to_buy', '=', False)", self.env.ref('base.open_module_tree').domain)

    def test_settings_hide_paid_options_and_external_help(self):
        view = self.env.ref('base.res_config_settings_view_form')
        arch = etree.fromstring(self.env['res.config.settings'].get_view(view_id=view.id, view_type='form')['arch'])
        self.assertFalse(arch.xpath('//*[@documentation]'))
        upsells = arch.xpath("//field[@widget='upgrade_boolean']")
        self.assertTrue(upsells, 'La comprobación necesita al menos una opción de pago en las vistas instaladas.')
        for field in upsells:
            self.assertIn(field.get('invisible'), ('1', 'True'), field.get('name'))

    def test_published_source_revision_matches_upstream(self):
        upstream = Path(__file__).resolve().parents[3] / 'upstream.json'
        self.assertEqual(json.loads(upstream.read_text(encoding='utf-8'))['commit'], CORE_COMMIT)


@tagged('post_install', '-at_install')
class IdentityPagesCase(HttpCase):

    def test_licenses_page_is_public_and_keeps_credits(self):
        response = self.url_open('/erpec/licencias')
        self.assertEqual(response.status_code, 200)
        for text in ('SINKRONET', 'Odoo Community 18', 'Odoo S.A.', 'lgpl-3.0', CORE_COMMIT):
            self.assertIn(text, response.text)

    def test_installable_app_uses_product_icons(self):
        manifest = self.url_open('/web/manifest.webmanifest').json()
        self.assertEqual(manifest['name'], 'ERP EC')
        for icon in manifest['icons']:
            self.assertTrue(icon['src'].startswith('/erpec_identity/'), icon['src'])
            self.assertEqual(self.url_open(icon['src']).status_code, 200)
        self.assertNotIn('odoo-icon', self._combined_bootstrap())

    def _combined_bootstrap(self):
        return etree.tostring(self.env.ref('web.webclient_bootstrap')._get_combined_arch(), encoding='unicode')

    def test_database_manager_is_not_shown_when_listing_is_disabled(self):
        with patch.dict(config.options, {'list_db': False}):
            for path in ('/web/database/manager', '/web/database/selector'):
                response = self.url_open(path, allow_redirects=False)
                self.assertIn(response.status_code, (302, 303), path)
                self.assertIn('/web/login', response.headers['Location'])

    def test_login_links_credits_without_vendor_promotion(self):
        response = self.url_open('/web/login')
        self.assertEqual(response.status_code, 200)
        self.assertIn('/erpec/licencias', response.text)
        self.assertNotIn('www.odoo.com', response.text)

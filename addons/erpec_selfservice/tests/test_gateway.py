"""Selector de canal de pago del autoservicio: PayPhone por defecto, elección explícita respetada, sin sustituciones."""
from unittest.mock import patch

from lxml import html
from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import HttpCase, TransactionCase, new_test_user, tagged

from .test_selfservice import SIGNUP_VALUES

PAYPHONE_REASON = 'El autoservicio no está configurado todavía: falta PayPhone.'


class TestGateway(TransactionCase):
    def setUp(self):
        super().setUp()
        self.env = self.env(user=self.env.ref('base.user_admin'), su=False,
                            context=dict(self.env.context, allowed_company_ids=[self.env.company.id], no_reset_password=True))
        self.plan = self.env['erpec.plan'].create({'name': 'Plan canal', 'code': 'SS-GW', 'erp': True,
                                                   'terms': 'Plan sintético', 'price': 49.0, 'published': True})
        self.provider = self.env['erpec.payphone.provider'].create({
            'company_id': self.env.company.id, 'token': 'TOKEN-SINTETICO', 'store_id': 'STORE-SINTETICO',
            'test_acknowledged': True, 'public_url': 'https://pruebas.sinkronet.com.ec'})
        self.signups = self.env['erpec.selfservice.request']

    def signup(self, **values):
        with patch.object(self.env.cr, 'commit', return_value=None):
            return self.signups.create_from_signup(dict(SIGNUP_VALUES, plan_id=self.plan.id, **values))

    def test_catalog_offers_payphone_when_configured(self):
        channels = self.signups._payment_channels(self.env.company)
        self.assertEqual([c['code'] for c in channels], ['payphone'])
        self.assertTrue(channels[0]['available'])
        self.assertFalse(channels[0]['reason'])

    def test_catalog_explains_why_payphone_is_unavailable(self):
        other = self.env['res.company'].create({'name': 'Empresa sin PayPhone'})
        channel = self.signups._payment_channels(other)[0]
        self.assertFalse(channel['available'])
        self.assertEqual(channel['reason'], PAYPHONE_REASON)

    def test_payphone_is_the_default_channel(self):
        request = self.signup()
        self.assertEqual(request.gateway, 'payphone')
        self.assertEqual(request.subscription_id.billing_owner, 'payphone_test')
        self.assertEqual(request.payment_id.state, 'queued')
        self.assertEqual(request.gateway_payment(), request.payment_id)
        self.assertEqual(request.gateway_label(), 'PayPhone')
        self.assertEqual(request.gateway_checkout_path(), '/payment/payphone/checkout/' + request.payment_id.reference)

    def test_explicit_payphone_is_preserved(self):
        self.assertEqual(self.signup(gateway='payphone').gateway, 'payphone')

    def test_unknown_channel_is_rejected_without_creating_records(self):
        before = (self.signups.search_count([]), self.env['erpec.subscription'].search_count([]),
                  self.env['erpec.payphone.payment'].search_count([]))
        for gateway in ('fantasma', 'PAYPHONE', 'deuna_test', "payphone'; drop table x; --"):
            with self.assertRaises(ValidationError, msg=gateway), self.cr.savepoint():
                self.signup(gateway=gateway)
        after = (self.signups.search_count([]), self.env['erpec.subscription'].search_count([]),
                 self.env['erpec.payphone.payment'].search_count([]))
        self.assertEqual(before, after)

    def test_unavailable_explicit_channel_stops_with_its_reason(self):
        self.provider.sudo().unlink()
        with self.assertRaisesRegex(UserError, 'falta PayPhone'):
            self.signup(gateway='payphone')


@tagged('post_install', '-at_install')
class TestGatewayHttp(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env(context=dict(cls.env.context, no_reset_password=True))
        cls.owner = new_test_user(env, login='gw_http_a', password='EnsayoGW-local', groups='base.group_portal')
        cls.plan = env['erpec.plan'].create({
            'name': 'Oferta canal HTTP', 'code': 'GW-HTTP', 'erp': True, 'terms': 'Ensayo', 'price': 40, 'max_users': 2,
            'additional_user_price': 8, 'fiscal_reviewed': True, 'published': True,
            'option_ids': [Command.create({'capability_id': env.ref('erpec_suite.capability_assets').id})]})
        env['erpec.payphone.provider'].create({'company_id': env.company.id, 'token': 'TOKEN-SINTETICO', 'store_id': 'STORE-SINTETICO',
                                               'test_acknowledged': True, 'public_url': 'https://pruebas.sinkronet.com.ec'})

    def token(self):
        self.authenticate('gw_http_a', 'EnsayoGW-local')
        response = self.url_open('/autoservicio/contratar?plan_id=%s&user_quantity=2' % self.plan.id)
        self.assertEqual(response.status_code, 200)
        return response, html.fromstring(response.content)

    def values(self, token, key, **extra):
        return dict(SIGNUP_VALUES, plan_id=self.plan.id, user_quantity=2, period='monthly', request_key=key, csrf_token=token, **extra)

    def test_form_offers_only_available_channels_with_payphone_selected(self):
        response, doc = self.token()
        radios = doc.xpath('//input[@name="gateway"]')
        self.assertEqual([r.get('value') for r in radios], ['payphone'])
        self.assertIsNotNone(radios[0].get('checked'))
        self.assertIn('Solicitar pago', response.text)
        self.assertEqual(doc.xpath('//button[@type="submit" and contains(text(),"Solicitar pago")]/@disabled'), [])

    def test_post_without_channel_keeps_payphone(self):
        _, doc = self.token()
        token = doc.xpath('//input[@name="csrf_token"]/@value')[0]
        self.assertEqual(self.url_open('/autoservicio/solicitar', data=self.values(token, 'a' * 32)).status_code, 200)
        created = self.env['erpec.selfservice.request'].search([('request_key', '=', 'a' * 32)])
        self.assertEqual(created.gateway, 'payphone')

    def test_post_with_unknown_channel_is_refused_with_a_message(self):
        _, doc = self.token()
        token = doc.xpath('//input[@name="csrf_token"]/@value')[0]
        response = self.url_open('/autoservicio/solicitar', data=self.values(token, 'b' * 32, gateway='fantasma'))
        self.assertEqual(response.status_code, 400)
        self.assertIn('canal de pago', response.text)
        self.assertFalse(self.env['erpec.selfservice.request'].search_count([('request_key', '=', 'b' * 32)]))

    def test_progress_page_uses_the_channel_of_the_request(self):
        _, doc = self.token()
        token = doc.xpath('//input[@name="csrf_token"]/@value')[0]
        self.url_open('/autoservicio/solicitar', data=self.values(token, 'c' * 32, gateway='payphone'))
        created = self.env['erpec.selfservice.request'].search([('request_key', '=', 'c' * 32)])
        self.assertIn('enlace de PayPhone', self.url_open('/mi-servicio/alta/' + created.reference).text)
        created.payment_id._update({'state': 'prepared'})
        response = self.url_open('/mi-servicio/alta/' + created.reference)
        self.assertIn('/payment/payphone/checkout/' + created.payment_id.reference, response.text)

"""Autoservicio con DEUNA: PayPhone sigue por defecto, la elección explícita se respeta y nunca se sustituye en silencio."""
from unittest.mock import patch

from lxml import html
from odoo import Command, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.erpec_deuna.tests.common import API_KEY, API_SECRET, POINT_OF_SALE, PUBLIC_URL, WEBHOOK_SECRET
from odoo.addons.erpec_selfservice.tests.test_selfservice import SIGNUP_VALUES


def deuna_values(company, **extra):
    values = {'company_id': company.id, 'api_key': API_KEY, 'api_secret': API_SECRET, 'webhook_secret': WEBHOOK_SECRET,
              'point_of_sale': POINT_OF_SALE, 'public_url': PUBLIC_URL, 'sandbox_acknowledged': True, 'webhook_registered': True}
    values.update(extra)
    return values


class TestBridge(TransactionCase):
    def setUp(self):
        super().setUp()
        self.env = self.env(user=self.env.ref('base.user_admin'), su=False,
                            context=dict(self.env.context, allowed_company_ids=[self.env.company.id], no_reset_password=True))
        self.plan = self.env['erpec.plan'].create({'name': 'Plan puente', 'code': 'SS-DEUNA', 'erp': True,
                                                   'terms': 'Plan sintético', 'price': 49.0, 'published': True})
        self.env['erpec.payphone.provider'].create({
            'company_id': self.env.company.id, 'token': 'TOKEN-SINTETICO', 'store_id': 'STORE-SINTETICO',
            'test_acknowledged': True, 'public_url': 'https://pruebas.sinkronet.com.ec'})
        self.deuna = self.env['erpec.deuna.provider'].create(deuna_values(self.env.company, enabled=True))
        self.signups = self.env['erpec.selfservice.request']

    def signup(self, **values):
        with patch.object(self.env.cr, 'commit', return_value=None):
            return self.signups.create_from_signup(dict(SIGNUP_VALUES, plan_id=self.plan.id, **values))

    def counts(self):
        return (self.signups.search_count([]), self.env['erpec.subscription'].search_count([]),
                self.env['erpec.payphone.payment'].search_count([]), self.env['erpec.deuna.payment'].search_count([]))

    def test_catalog_lists_payphone_first_and_deuna_when_available(self):
        channels = self.signups._payment_channels(self.env.company)
        self.assertEqual([c['code'] for c in channels], ['payphone', 'deuna'])
        self.assertTrue(all(c['available'] for c in channels))

    def test_deuna_is_unavailable_until_configured_confirmed_and_enabled(self):
        for change in ({'enabled': False}, {'webhook_registered': False}, {'sandbox_acknowledged': False}):
            self.deuna.write(change)
            channel = {c['code']: c for c in self.signups._payment_channels(self.env.company)}['deuna']
            self.assertFalse(channel['available'], str(change))
            self.assertTrue(channel['reason'])
            self.deuna.write({'enabled': True, 'webhook_registered': True, 'sandbox_acknowledged': True})
        other = self.env['res.company'].create({'name': 'Sin DEUNA'})
        self.assertFalse({c['code']: c for c in self.signups._payment_channels(other)}['deuna']['available'])

    def test_without_choice_the_current_channel_payphone_is_used(self):
        request = self.signup()
        self.assertEqual(request.gateway, 'payphone')
        self.assertEqual(request.subscription_id.billing_owner, 'payphone_test')
        self.assertTrue(request.payment_id)
        self.assertFalse(request.deuna_payment_id)

    def test_explicit_deuna_choice_creates_a_deuna_payment_only(self):
        request = self.signup(gateway='deuna')
        self.assertEqual(request.gateway, 'deuna')
        self.assertEqual(request.subscription_id.billing_owner, 'deuna_test')
        self.assertFalse(request.payment_id)
        self.assertEqual(request.deuna_payment_id.state, 'queued')
        self.assertEqual(request.deuna_payment_id.amount, self.plan.price)
        self.assertEqual(request.gateway_payment(), request.deuna_payment_id)
        self.assertEqual(request.gateway_label(), 'DEUNA')
        self.assertEqual(request.gateway_checkout_path(), '/payment/deuna/checkout/' + request.deuna_payment_id.reference)
        self.assertEqual(request.state, 'awaiting_payment')
        self.assertEqual(self.env['erpec.payphone.payment'].search_count([('subscription_id', '=', request.subscription_id.id)]), 0)

    def test_explicit_deuna_never_falls_back_to_payphone_when_unavailable(self):
        for change in ({'enabled': False}, {'webhook_registered': False}):
            self.deuna.write(change)
            before = self.counts()
            with self.assertRaisesRegex(UserError, 'DEUNA no está disponible'), self.cr.savepoint():
                self.signup(gateway='deuna')
            self.assertEqual(before, self.counts(), 'no debe crear solicitud, contrato ni pago de otro canal')
            self.deuna.write({'enabled': True, 'webhook_registered': True})

    def test_deuna_without_configuration_record_is_unavailable_not_substituted(self):
        other = self.env['res.company'].create({'name': 'Sin DEUNA ni PayPhone'})
        self.env = self.env(context=dict(self.env.context, allowed_company_ids=[self.env.company.id, other.id]))
        with self.assertRaises(UserError):
            self.signups.with_company(other).create_from_signup(dict(SIGNUP_VALUES, plan_id=self.plan.id, gateway='deuna'))

    def test_unknown_channels_are_rejected(self):
        before = self.counts()
        for gateway in ('fantasma', 'DEUNA', 'deuna_test'):
            with self.assertRaises(ValidationError, msg=gateway), self.cr.savepoint():
                self.signup(gateway=gateway)
        self.assertEqual(before, self.counts())

    def test_return_page_leads_back_to_the_customer_service_page(self):
        request = self.signup(gateway='deuna')
        self.assertEqual(request.deuna_payment_id._return_link(), ('/mi-servicio', 'Volver a mi servicio'))

    def test_request_state_follows_the_deuna_payment_without_manual_invalidation(self):
        request = self.signup(gateway='deuna')
        payment = request.deuna_payment_id
        self.assertEqual(request.state, 'awaiting_payment')
        payment._update({'state': 'review'})
        self.assertEqual(request.state, 'failed')
        payment._update({'state': 'approved'})
        self.assertEqual(request.state, 'paid')

    def test_payphone_request_state_is_not_affected_by_the_bridge(self):
        request = self.signup()
        self.assertEqual(request.state, 'awaiting_payment')
        request.payment_id._update({'state': 'canceled'})
        self.assertEqual(request.state, 'failed')

    def activated_signup(self, login):
        """Alta propia con el contrato marcado como activado, base para solicitar renovaciones."""
        owner = new_test_user(self.env, login=login, groups='base.group_portal')
        with patch.object(self.env.cr, 'commit', return_value=None):
            first = self.signups._create_signup(dict(SIGNUP_VALUES, plan_id=self.plan.id), owner_user=owner)
        models.Model.write(first.subscription_id.sudo(), {'activated_at': fields.Datetime.now()})
        return owner, first

    def renewal(self, owner, first, **values):
        with patch.object(self.env.cr, 'commit', return_value=None):
            return self.signups._create_signup(dict(SIGNUP_VALUES, plan_id=self.plan.id, **values), owner_user=owner,
                                               customer=first.customer_id, previous=first.subscription_id)

    def test_pending_renewal_of_another_channel_is_reported_not_substituted(self):
        self.plan.write({'fiscal_reviewed': True,
                         'option_ids': [Command.create({'capability_id': self.env.ref('erpec_suite.capability_assets').id})]})
        for number, (pending_gateway, chosen, label) in enumerate((('deuna', 'payphone', 'DEUNA'), ('payphone', 'deuna', 'PayPhone'))):
            owner, first = self.activated_signup('renovacion_canal_%d' % number)
            pending = self.renewal(owner, first, gateway=pending_gateway)
            before = self.counts()
            with self.assertRaisesRegex(UserError, 'renovación pendiente.*%s' % label), self.cr.savepoint():
                self.renewal(owner, first, gateway=chosen)
            self.assertEqual(before, self.counts(), 'no debe crear contrato ni cobro en el otro canal')
            self.assertEqual(self.renewal(owner, first, gateway=pending_gateway), pending)

    def test_request_form_and_list_views_load(self):
        for view_type in ('form', 'list'):
            arch = self.signups.get_view(view_type=view_type)['arch']
            self.assertIn('gateway', arch)
        self.assertIn('deuna_payment_id', self.signups.get_view(view_type='form')['arch'])


@tagged('post_install', '-at_install')
class TestBridgeHttp(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env(context=dict(cls.env.context, no_reset_password=True))
        cls.owner = new_test_user(env, login='gwd_http_a', password='EnsayoGWD-local', groups='base.group_portal')
        cls.plan = env['erpec.plan'].create({
            'name': 'Oferta puente HTTP', 'code': 'GWD-HTTP', 'erp': True, 'terms': 'Ensayo', 'price': 40, 'max_users': 2,
            'additional_user_price': 8, 'fiscal_reviewed': True, 'published': True,
            'option_ids': [Command.create({'capability_id': env.ref('erpec_suite.capability_assets').id})]})
        env['erpec.payphone.provider'].create({'company_id': env.company.id, 'token': 'TOKEN-SINTETICO', 'store_id': 'STORE-SINTETICO',
                                               'test_acknowledged': True, 'public_url': 'https://pruebas.sinkronet.com.ec'})
        cls.deuna = env['erpec.deuna.provider'].create(deuna_values(env.company, enabled=True))

    def form(self):
        self.authenticate('gwd_http_a', 'EnsayoGWD-local')
        response = self.url_open('/autoservicio/contratar?plan_id=%s&user_quantity=2' % self.plan.id)
        self.assertEqual(response.status_code, 200)
        return html.fromstring(response.content)

    def values(self, doc, key, **extra):
        return dict(SIGNUP_VALUES, plan_id=self.plan.id, user_quantity=2, period='monthly', request_key=key,
                    csrf_token=doc.xpath('//input[@name="csrf_token"]/@value')[0], **extra)

    def test_form_shows_both_channels_with_payphone_selected(self):
        radios = {r.get('value'): r for r in self.form().xpath('//input[@name="gateway"]')}
        self.assertEqual(sorted(radios), ['deuna', 'payphone'])
        self.assertIsNotNone(radios['payphone'].get('checked'))
        self.assertIsNone(radios['deuna'].get('checked'))

    def test_form_hides_deuna_while_it_is_unavailable(self):
        self.deuna.enabled = False
        self.assertEqual([r.get('value') for r in self.form().xpath('//input[@name="gateway"]')], ['payphone'])

    def test_deuna_choice_end_to_end_and_progress_link(self):
        doc = self.form()
        self.assertEqual(self.url_open('/autoservicio/solicitar', data=self.values(doc, 'd' * 32, gateway='deuna')).status_code, 200)
        created = self.env['erpec.selfservice.request'].search([('request_key', '=', 'd' * 32)])
        self.assertEqual((created.gateway, created.subscription_id.billing_owner), ('deuna', 'deuna_test'))
        page = self.url_open('/mi-servicio/alta/' + created.reference).text
        self.assertIn('enlace de DEUNA', page)
        created.deuna_payment_id._update({'state': 'prepared'})
        self.assertIn('/payment/deuna/checkout/' + created.deuna_payment_id.reference,
                      self.url_open('/mi-servicio/alta/' + created.reference).text)

    def test_disabled_after_choosing_blocks_with_a_message_and_does_not_switch(self):
        doc = self.form()
        self.deuna.enabled = False
        response = self.url_open('/autoservicio/solicitar', data=self.values(doc, 'e' * 32, gateway='deuna'))
        self.assertEqual(response.status_code, 400)
        self.assertIn('DEUNA no está disponible', response.text)
        self.assertFalse(self.env['erpec.selfservice.request'].search_count([('request_key', '=', 'e' * 32)]))
        self.assertFalse(self.env['erpec.payphone.payment'].search_count([('subscription_id.name', 'ilike', 'Autoservicio')]))

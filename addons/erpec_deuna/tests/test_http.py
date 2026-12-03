"""Webhook y retorno públicos de DEUNA. Sin red; `payment/info` simulado. El cuerpo entrante nunca acredita un pago."""
import json
from datetime import timedelta
from unittest.mock import patch

from psycopg2 import errorcodes, errors

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, tagged

from odoo.addons.erpec_deuna.models.payment import Payment
from odoo.addons.erpec_deuna.models.provider import Provider

from .common import API_KEY, API_SECRET, POINT_OF_SALE, PUBLIC_URL, WEBHOOK_SECRET

PAYER = 'Persona Sintética Ordenante'


class ConcurrentUpdate(errors.SerializationFailure):
    """Fallo de serialización simulado con el código que PostgreSQL informaría."""
    pgcode = errorcodes.SERIALIZATION_FAILURE


@tagged('post_install', '-at_install')
class TestDeunaHttp(HttpCase):
    def setUp(self):
        super().setUp()
        company = self.env.company
        self.provider = self.env['erpec.deuna.provider'].sudo().create({
            'company_id': company.id, 'api_key': API_KEY, 'api_secret': API_SECRET, 'webhook_secret': WEBHOOK_SECRET,
            'point_of_sale': POINT_OF_SALE, 'public_url': PUBLIC_URL, 'sandbox_acknowledged': True,
            'webhook_registered': True, 'enabled': True})
        plan = self.env['erpec.plan'].sudo().create({'name': 'Plan HTTP DEUNA', 'code': 'DEUNA-HTTP', 'erp': True, 'terms': 'Ensayo'})
        self.contract = self.env['erpec.subscription'].sudo().create({
            'name': 'HTTP DEUNA', 'plan_id': plan.id, 'ends_on': fields.Date.today() + timedelta(days=10),
            'billing_owner': 'deuna_test', 'billing_reference': 'Ensayo', 'authorization': 'Ensayo'})
        self.payment = self.env['erpec.deuna.payment'].sudo().create({
            'subscription_id': self.contract.id, 'provider_id': self.provider.id, 'amount_without_tax': 1.0})
        self.key = self.provider.sudo().webhook_key
        self.url = '/payment/deuna/webhook/' + self.key

    def prepare(self, state='prepared'):
        self.payment._update({'state': state, 'contract_digest': self.payment._contract_digest(), 'transaction_id': 'TX-1',
                              'checkout_url': 'https://deuna.example/pay/abc'})

    def post(self, body=None, secret=WEBHOOK_SECRET, url=None, raw=None, headers=None):
        merged = {'Content-Type': 'application/json'}
        if secret is not None:
            merged[self.provider.webhook_header] = secret
        merged.update(headers or {})
        data = raw if raw is not None else json.dumps(body if body is not None else self.notification())
        return self.url_open(url or self.url, data=data, headers=merged)

    def notification(self, **values):
        data = {'status': 'SUCCESS', 'internalTransactionReference': self.payment.reference, 'amount': 1.0, 'payerName': PAYER}
        data.update(values)
        return data

    def info(self, **values):
        data = {'status': 'SUCCESS', 'internalTransactionReference': self.payment.reference, 'amount': 1.0,
                'currency': 'USD', 'posId': POINT_OF_SALE, 'transactionId': 'TX-1'}
        data.update(values)
        return data

    def test_unknown_malformed_or_unconfigured_routes_are_not_found(self):
        for url in ('/payment/deuna/webhook/' + 'f' * 32, '/payment/deuna/webhook/corta', '/payment/deuna/webhook/' + 'Z' * 32):
            self.assertEqual(self.post(url=url).status_code, 404, url)
        self.provider.sudo().webhook_registered = False
        self.assertEqual(self.post().status_code, 404)

    def test_get_is_not_allowed(self):
        self.assertEqual(self.url_open(self.url).status_code, 405)

    def test_missing_or_wrong_credential_is_rejected_without_effects(self):
        self.prepare()
        with patch.object(Provider, '_request') as call:
            for secret in (None, '', 'incorrecto', WEBHOOK_SECRET + 'x', WEBHOOK_SECRET[:-1], API_SECRET):
                response = self.post(secret=secret)
                self.assertEqual(response.status_code, 401, str(secret))
                self.assertEqual(response.json(), {'success': False})
            call.assert_not_called()
        self.assertEqual(self.payment.state, 'prepared')

    def test_credential_in_the_wrong_header_is_rejected(self):
        self.prepare()
        response = self.post(secret=None, headers={'x-api-key': WEBHOOK_SECRET, 'Authorization': 'Bearer ' + WEBHOOK_SECRET})
        self.assertEqual(response.status_code, 401)

    def test_bad_bodies_are_rejected(self):
        self.prepare()
        self.assertEqual(self.post(raw='no es json').status_code, 400)
        self.assertEqual(self.post(raw='[1,2]').status_code, 400)
        self.assertEqual(self.post(body={'status': 'SUCCESS'}).status_code, 400)
        for reference in ('x', 'SK' + 'g' * 16, 'SK0123456789ABCDEF0', '<script>', ''):
            self.assertEqual(self.post(body=self.notification(internalTransactionReference=reference)).status_code, 400, reference)
        self.assertEqual(self.post(raw=json.dumps(self.notification(padding='x' * 20000))).status_code, 413)
        self.assertEqual(self.payment.state, 'prepared')

    def test_notification_survives_the_automatic_retry_for_concurrent_updates(self):
        """Odoo repite la petición ante un fallo de serialización: el cuerpo debe seguir disponible en el segundo intento."""
        self.prepare()
        attempts = []
        original = Payment._notify

        def flaky(payment):
            attempts.append(payment.id)
            if len(attempts) == 1:
                raise ConcurrentUpdate('fallo de serialización simulado')
            return original(payment)

        with patch.object(Payment, '_notify', flaky), patch.object(Provider, '_request', return_value=self.info()):
            response = self.post()
        self.assertEqual(len(attempts), 2, 'la petición debe reintentarse una vez')
        self.assertEqual((response.status_code, response.json()), (200, {'success': True, 'stage': 'APPROVED'}))
        self.assertEqual(self.payment.state, 'approved')

    def test_non_success_notification_never_consults_or_activates(self):
        self.prepare()
        with patch.object(Provider, '_request') as call:
            for status in ('PENDING', 'FAILED', 'APPROVED', '', None):
                response = self.post(body=self.notification(status=status))
                self.assertEqual((response.status_code, response.json()['stage']), (200, 'NOT_SUCCESS'))
            call.assert_not_called()
        self.assertEqual(self.payment.state, 'prepared')

    def test_unknown_reference_and_unprepared_payment_are_acknowledged_without_effects(self):
        with patch.object(Provider, '_request') as call:
            response = self.post(body=self.notification(internalTransactionReference='SK0000000000000000'))
            self.assertEqual((response.status_code, response.json()['stage']), (200, 'CHECKOUT_NOT_FOUND'))
            response = self.post()
            self.assertEqual((response.status_code, response.json()['stage']), (200, 'NOT_PREPARED'))
            call.assert_not_called()
        self.assertEqual(self.payment.state, 'draft')

    def test_success_is_verified_with_payment_info_before_approval(self):
        self.prepare()
        with patch.object(Provider, '_request', return_value=self.info()) as call:
            response = self.post()
        self.assertEqual((response.status_code, response.json()), (200, {'success': True, 'stage': 'APPROVED'}))
        self.assertEqual(call.call_args.args[0], 'payment/info')
        self.assertEqual(self.payment.state, 'approved')
        self.assertFalse(self.contract.activated_at, 'la conciliación del contrato la hace la cola, no el webhook')
        self.assertNotIn(PAYER, response.text)

    def test_forged_success_with_unpaid_status_is_not_trusted(self):
        self.prepare()
        with patch.object(Provider, '_request', return_value=self.info(status='PENDING')):
            response = self.post(body=self.notification(amount=1.0))
        self.assertEqual(response.status_code, 502, 'DEUNA debe reintentar la notificación')
        self.assertNotEqual(self.payment.state, 'approved')

    def test_forged_amount_in_the_body_does_not_change_the_decision(self):
        self.prepare()
        with patch.object(Provider, '_request', return_value=self.info(amount=1.0)):
            response = self.post(body=self.notification(amount=0.01))
        self.assertEqual(response.json()['stage'], 'APPROVED')

    def test_mismatching_information_goes_to_review_without_activation(self):
        self.prepare()
        with patch.object(Provider, '_request', return_value=self.info(amount=0.5)):
            response = self.post()
        self.assertEqual((response.status_code, response.json()['stage']), (200, 'REVIEW'))
        self.assertEqual(self.payment.state, 'review')
        self.assertFalse(self.contract.activated_at)

    def test_lookup_failure_returns_5xx_so_deuna_retries(self):
        self.prepare()
        with patch.object(Provider, '_request', side_effect=ValidationError('DEUNA_CONNECTION: sin respuesta')):
            self.assertEqual(self.post().status_code, 502)
        self.assertEqual(self.payment.state, 'confirming')

    def test_repeated_notification_after_approval_does_not_call_deuna_again(self):
        self.prepare()
        with patch.object(Provider, '_request', return_value=self.info()):
            self.post()
        with patch.object(Provider, '_request') as call:
            response = self.post()
        self.assertEqual((response.status_code, response.json()['stage']), (200, 'APPROVED'))
        call.assert_not_called()

    def test_payment_of_another_provider_is_not_reachable_through_this_route(self):
        other_company = self.env['res.company'].sudo().create({'name': 'Otra organización HTTP'})
        other = self.env['erpec.deuna.provider'].sudo().create({
            'company_id': other_company.id, 'api_key': API_KEY, 'api_secret': API_SECRET, 'webhook_secret': WEBHOOK_SECRET + 'otro',
            'point_of_sale': POINT_OF_SALE, 'public_url': PUBLIC_URL, 'sandbox_acknowledged': True, 'webhook_registered': True})
        self.prepare()
        with patch.object(Provider, '_request') as call:
            response = self.post(url='/payment/deuna/webhook/' + other.sudo().webhook_key, secret=WEBHOOK_SECRET + 'otro')
            self.assertEqual(response.json()['stage'], 'CHECKOUT_NOT_FOUND')
            call.assert_not_called()

    def test_logs_never_contain_the_body_or_the_credential(self):
        self.prepare()
        with self.assertLogs('odoo.addons.erpec_deuna', level='INFO') as logs:
            self.post(secret='incorrecto', body=self.notification(payerName=PAYER))
            self.post(body=self.notification(internalTransactionReference='SK0000000000000000', payerName=PAYER))
        text = '\n'.join(logs.output)
        for forbidden in (PAYER, WEBHOOK_SECRET, API_KEY, API_SECRET, 'incorrecto', POINT_OF_SALE):
            self.assertNotIn(forbidden, text)
        self.assertIn('DEUNA_WEBHOOK_AUTH', text)

    def test_checkout_page_states(self):
        url = '/payment/deuna/checkout/' + self.payment.reference
        self.assertEqual(self.url_open(url).status_code, 404)
        self.assertEqual(self.url_open('/payment/deuna/checkout/' + 'a' * 18).status_code, 404)
        self.payment._update({'state': 'queued'})
        response = self.url_open(url)
        self.assertEqual(response.status_code, 202)
        self.assertIn('Preparando el pago', response.text)
        self.prepare()
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('https://deuna.example/pay/abc', response.text)
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertNotIn('/web/login', response.url)

    def test_return_page_informs_but_never_confirms(self):
        url = '/payment/deuna/return/' + self.payment.reference
        self.assertEqual(self.url_open(url).status_code, 404)
        self.assertEqual(self.url_open('/payment/deuna/return/<script>').status_code, 404)
        self.prepare()
        with patch.object(Provider, '_request') as call:
            response = self.url_open(url + '?status=SUCCESS&amount=1')
            self.assertEqual(response.status_code, 202)
            self.assertIn('Verificando', response.text)
            call.assert_not_called()
        self.assertEqual(self.payment.state, 'prepared')
        self.payment._update({'state': 'approved'})
        self.assertEqual(self.url_open(url).status_code, 200)
        self.payment._update({'state': 'review'})
        response = self.url_open(url)
        self.assertEqual(response.status_code, 409)
        self.assertNotIn(self.payment.sudo().checkout_url or 'sin-enlace', response.text)

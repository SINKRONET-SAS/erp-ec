"""Configuración privada y cliente HTTP de DEUNA: sin red, con `requests.post` simulado."""
from unittest.mock import MagicMock, patch

import requests
from psycopg2 import IntegrityError
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import new_test_user
from odoo.tools import mute_logger

from odoo.addons.erpec_deuna.models import provider as provider_module
from odoo.addons.erpec_deuna.models.provider import ConfigurationError

from .common import API_KEY, API_SECRET, DeunaCase, POINT_OF_SALE, WEBHOOK_SECRET


def response(status=200, data=None, raises=False):
    result = MagicMock()
    result.status_code = status
    if raises:
        result.json.side_effect = ValueError('no es JSON')
    else:
        result.json.return_value = data if data is not None else {}
    return result


class TestProvider(DeunaCase):
    def test_secrets_are_encrypted_and_never_read_back(self):
        provider = self.make_provider()
        for name, value in (('api_key', API_KEY), ('api_secret', API_SECRET), ('webhook_secret', WEBHOOK_SECRET)):
            stored = provider.sudo()[name + '_encrypted']
            self.assertTrue(stored.startswith('v2:'), name)
            self.assertNotIn(value, stored)
            self.assertFalse(provider[name], 'el campo de entrada nunca devuelve el secreto')
            self.assertTrue(provider[name + '_loaded'])
            self.assertEqual(provider._secret(name), value)

    def test_secret_is_bound_to_its_record_and_field(self):
        first = self.make_provider()
        second = self.make_provider(company_id=self.other_company().id)
        first.sudo().api_key_encrypted = second.sudo().api_key_encrypted
        with self.assertRaises(ConfigurationError):
            first._secret('api_key')

    def test_short_webhook_secret_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.make_provider(webhook_secret='corto')

    def test_incomplete_configuration_blocks_with_next_action(self):
        provider = self.env['erpec.deuna.provider'].create({'company_id': self.env.company.id, 'public_url': 'https://pruebas.sinkronet.com.ec'})
        self.assertFalse(provider.configured)
        self.assertFalse(provider.available)
        self.assertTrue(provider.status.startswith('Bloqueado:'))
        for needle in ('clave API', 'secreto API', 'punto de venta', 'secreto del webhook', 'Sandbox', 'Portal de Negocios'):
            self.assertIn(needle, provider.blocking)

    def test_complete_configuration_is_available_only_when_enabled(self):
        provider = self.make_provider()
        self.assertTrue(provider.configured)
        self.assertFalse(provider.blocking)
        self.assertFalse(provider.available)
        self.assertIn('apagado', provider.status)
        provider.enabled = True
        self.assertTrue(provider.available)
        self.assertIn('Sandbox', provider.status)
        provider.webhook_registered = False
        self.assertFalse(provider.available)
        self.assertIn('webhook', provider.blocking)

    def test_webhook_url_uses_the_public_domain_and_a_random_key(self):
        provider = self.make_provider()
        self.assertRegex(provider.sudo().webhook_key, r'^[0-9a-f]{32}$')
        self.assertEqual(provider.webhook_url, 'https://pruebas.sinkronet.com.ec/payment/deuna/webhook/' + provider.sudo().webhook_key)
        self.assertLessEqual(len(provider.webhook_url), 200)
        self.assertNotEqual(provider.sudo().webhook_key, self.make_provider(company_id=self.other_company('C2').id).sudo().webhook_key)

    def test_public_url_must_be_a_named_https_domain(self):
        for bad in ('http://pruebas.sinkronet.com.ec', 'https://127.0.0.1', 'https://[::1]', 'https://localhost',
                    'https://pruebas.sinkronet.com.ec/ruta', 'https://pruebas.sinkronet.com.ec?x=1',
                    'https://usuario:clave@pruebas.sinkronet.com.ec', 'https://' + 'a' * 190 + '.com.ec', ''):
            with self.assertRaises(ValidationError, msg=bad), self.cr.savepoint():
                self.make_provider(public_url=bad)

    def test_header_and_expiry_validation(self):
        for header in ('Mayuscula', 'ab', 'con espacio', 'x' * 65):
            with self.assertRaises(ValidationError, msg=header), self.cr.savepoint():
                self.make_provider(webhook_header=header)
        for minutes in (-1, 721):
            with self.assertRaises(ValidationError, msg=str(minutes)), self.cr.savepoint():
                self.make_provider(expiry_minutes=minutes)
        self.assertEqual(self.make_provider(expiry_minutes=30).expiry_minutes, 30)

    def test_one_configuration_per_company(self):
        self.make_provider()
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.cr.savepoint():
            self.make_provider()

    def test_only_system_administrators_configure(self):
        user = new_test_user(self.env, login='deuna_plain_user', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.env['erpec.deuna.provider'].with_user(user).create(self.provider_values())
        provider = self.make_provider()
        with self.assertRaises(AccessError):
            provider.with_user(user).write({'enabled': True})

    def test_request_goes_to_the_fixed_sandbox_host_with_credentials_in_headers(self):
        provider = self.make_provider(enabled=True)
        with patch.object(provider_module.requests, 'post', return_value=response(data={'status': '1'})) as call:
            data = provider._request('payment/request', {'amount': 1}, 'SK0123456789ABCDEF')
        self.assertEqual(data, {'status': '1'})
        url = call.call_args.args[0]
        self.assertEqual(url, 'https://apis-merchant.qa.deunalab.com/merchant/v1/payment/request')
        kwargs = call.call_args.kwargs
        self.assertFalse(kwargs['allow_redirects'])
        self.assertEqual(kwargs['headers']['x-api-key'], API_KEY)
        self.assertEqual(kwargs['headers']['x-api-secret'], API_SECRET)
        self.assertEqual(kwargs['json'], {'amount': 1})
        self.assertNotIn(POINT_OF_SALE, str(kwargs['headers']))

    def test_unknown_endpoints_are_refused_before_any_network_call(self):
        provider = self.make_provider(enabled=True)
        with patch.object(provider_module.requests, 'post') as call:
            for endpoint in ('payment/refund', '../admin', 'https://evil.example/x', ''):
                with self.assertRaises(ValidationError, msg=endpoint):
                    provider._request(endpoint, {})
        call.assert_not_called()

    def test_new_charges_need_the_channel_on_but_status_checks_do_not(self):
        provider = self.make_provider()
        with patch.object(provider_module.requests, 'post', return_value=response(data={'status': 'PENDING'})) as call:
            with self.assertRaises(ConfigurationError):
                provider._request('payment/request', {})
            call.assert_not_called()
            self.assertEqual(provider._request('payment/info', {}), {'status': 'PENDING'})

    def test_incomplete_configuration_never_calls_deuna(self):
        provider = self.make_provider(enabled=True)
        provider.sudo().api_key_loaded = False
        with patch.object(provider_module.requests, 'post') as call:
            with self.assertRaises(ConfigurationError):
                provider._request('payment/info', {})
        call.assert_not_called()

    def test_credential_rejection_is_distinguished(self):
        provider = self.make_provider(enabled=True)
        for status in (401, 403):
            with patch.object(provider_module.requests, 'post', return_value=response(status)):
                with self.assertRaisesRegex(ConfigurationError, 'DEUNA_CREDENTIALS'):
                    provider._request('payment/info', {})

    def test_other_http_errors_timeouts_and_bad_bodies_fail_safely(self):
        provider = self.make_provider(enabled=True)
        with patch.object(provider_module.requests, 'post', return_value=response(500)):
            with self.assertRaisesRegex(ValidationError, 'DEUNA_HTTP_500'):
                provider._request('payment/info', {})
        with patch.object(provider_module.requests, 'post', side_effect=requests.Timeout('lento')):
            with self.assertRaisesRegex(ValidationError, 'DEUNA_CONNECTION'):
                provider._request('payment/request', {})
        with patch.object(provider_module.requests, 'post', return_value=response(raises=True)):
            with self.assertRaisesRegex(ValidationError, 'DEUNA_CONNECTION'):
                provider._request('payment/info', {})
        with patch.object(provider_module.requests, 'post', return_value=response(data=['no es objeto'])):
            with self.assertRaisesRegex(ValidationError, 'DEUNA_RESPONSE'):
                provider._request('payment/info', {})

    def test_errors_do_not_leak_credentials_or_payload(self):
        provider = self.make_provider(enabled=True)
        with patch.object(provider_module.requests, 'post', side_effect=requests.ConnectionError('detalle interno')):
            with self.assertRaises(ValidationError) as caught:
                provider._request('payment/info', {'idTransacionReference': 'SK0123456789ABCDEF'})
        message = str(caught.exception)
        for secret in (API_KEY, API_SECRET, WEBHOOK_SECRET, POINT_OF_SALE, 'detalle interno'):
            self.assertNotIn(secret, message)

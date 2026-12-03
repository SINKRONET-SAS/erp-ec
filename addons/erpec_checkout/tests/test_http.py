"""Interfaz HTTP de extremo a extremo con los cuerpos que hoy envían SKNOMINA y el Facturador. SRI simulado."""
import json
from datetime import date, timedelta
from unittest.mock import patch

from odoo import Command
from odoo.tests.common import HttpCase, new_test_user, tagged

from odoo.addons.erpec_fiscal_sri import sri_client
from ..models.contract import MAX_BODY_BYTES
from .common import BUYER_RUC, CheckoutData, body

BASE = '/erpec/integrations/v1'


def sknomina_body(reference='SKN-TX-0001', issue_date=None):
    """Forma exacta de `fiscalInvoiceService.buildInvoicePayload` (SKNOMINA, contrato SNF26R1), con datos sintéticos."""
    return {
        'externalReference': reference,
        'customer': {'identificationType': '04', 'identification': BUYER_RUC, 'legalName': 'Cliente sintético integrado',
                     'email': 'cliente@example.com', 'address': 'Dirección sintética 123', 'phone': ''},
        'invoice': {
            'issueDate': str(issue_date or date.today() - timedelta(days=1)), 'currency': 'USD',
            'items': [{'code': 'SKNOMINA-plan', 'description': 'Servicio SaaS SKNOMINA - Plan sintético', 'quantity': 1,
                       'unitPrice': 100, 'discount': 0, 'vatRate': 15}],
            'payments': [{'method': '20', 'amount': 115, 'term': 0, 'timeUnit': 'dias'}],
            'metadata': {'tenantId': 'tenant-sintetico', 'paymentTransactionId': 987, 'planCode': 'plan', 'billingPeriod': '2026-12',
                         'provider': 'PAYPHONE', 'product': 'Servicio SaaS SKNOMINA - Plan sintético', 'productCode': 'SKNOMINA-plan',
                         'contractVersion': 'SNF26R1'}},
    }


@tagged('post_install', '-at_install')
class TestCheckoutHttp(CheckoutData, HttpCase):
    def setUp(self):
        super().setUp()
        self.prepare_checkout_data()
        self.app, self.token = self.make_app()

    def call(self, method='GET', path='/capabilities', value=None, token=None, headers=None, raw=None):
        merged = {'Authorization': 'Bearer ' + (self.token if token is None else token)}
        merged.update(headers or {})
        if method == 'GET':
            return self.url_open(BASE + path, headers=merged)
        merged.setdefault('Content-Type', 'application/json')
        data = raw if raw is not None else json.dumps(value)
        return self.url_open(BASE + path, data=data, headers=merged)

    def send(self, value, token=None, key=None, **extra):
        headers = {'Idempotency-Key': key or 'IDEM-' + value['externalReference']}
        headers.update(extra)
        return self.call('POST', '/checkouts', value, token, headers)

    def external_body(self, reference='FAC-0001'):
        return body(reference, externalDocument={'number': '001-001-000000045', 'accessKey': '1' * 49})

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        payload = response.json()
        self.assertEqual((payload['success'], payload['code'], payload['statusCode']), (False, code, status))
        self.assertTrue(payload['correlationId'])
        self.assertNotIn('Traceback', response.text)

    def test_capabilities_describe_the_application_and_require_its_key(self):
        response = self.call(headers={'X-Correlation-Id': 'correlacion-del-origen'})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()['data']
        self.assertEqual((data['application']['code'], data['fiscalAuthority'], data['gateways'], data['ready']),
                         (self.app.code, 'external', ['pasarela'], True))
        self.assertEqual(response.headers['X-Correlation-Id'], 'correlacion-del-origen')
        self.assertNotIn(self.token, response.text)
        self.assertNotIn('Set-Cookie', response.headers)
        self.assert_error(self.call(token=''), 401, 'API_KEY_INVALID')
        self.assert_error(self.call(token='skc_' + 'x' * 43), 401, 'API_KEY_INVALID')
        self.app.enabled = False
        self.assert_error(self.call(), 403, 'APP_DISABLED')

    def test_checkout_with_external_document_is_registered_once_and_queryable(self):
        first = self.send(self.external_body())
        self.assertEqual(first.status_code, 201, first.text)
        data = first.json()['data']
        self.assertEqual((data['estado'], data['rawStatus'], data['numero'], data['claveAcceso'], data['idempotent']),
                         ('received', 'completed', '001-001-000000045', '1' * 49, False))
        again = self.send(self.external_body())
        self.assertEqual((again.status_code, again.json()['data']['idempotent']), (200, True), again.text)
        self.assertEqual(again.json()['data']['facturaId'], data['facturaId'])
        self.assertEqual(self.orders.search_count([('app_id', '=', self.app.id)]), 1)
        status = self.call(path='/checkouts/FAC-0001')
        self.assertEqual((status.status_code, status.json()['data']['facturaId']), (200, data['facturaId']), status.text)
        self.assert_error(self.call(path='/checkouts/FAC-0001/ride'), 404, 'DOCUMENT_NOT_AVAILABLE')
        other, other_token = self.make_app()
        self.assert_error(self.call(path='/checkouts/FAC-0001', token=other_token), 404, 'NOT_FOUND')

    def test_sknomina_body_is_accepted_unchanged_and_documents_follow_authorization(self):
        journal = self.prepare_native('008')
        app, token = self.make_app(fiscal_authority='erp', journal_id=journal.id, contract_profile='snf26r1', auto_emit=True,
                                   gateway_ids=[Command.create({'code': 'payphone', 'journal_id': self.bank.id})])
        headers = {'Idempotency-Key': 'SKNOMINA-SKN-TX-0001', 'X-Correlation-Id': 'msf26-facturacion'}
        first = self.call('POST', '/checkouts', sknomina_body(), token, headers)
        self.assertEqual(first.status_code, 201, first.text)
        data = first.json()['data']
        self.assertEqual((data['estado'], data['rawStatus'], len(data['claveAcceso']), data['rideUrl']),
                         ('invoice_requested', 'completed', 49, None))
        self.assertTrue(data['facturadorRequestId'].startswith('ERPEC-'))
        # SKNOMINA recalcula la fecha en cada reintento: sigue siendo la misma venta.
        again = self.call('POST', '/checkouts', sknomina_body(issue_date=date.today()), token, headers)
        self.assertEqual((again.status_code, again.json()['data']['facturaId']), (200, data['facturaId']), again.text)
        order = self.orders.search([('app_id', '=', app.id)])
        self.assertEqual((len(order), order.transaction_id, order.gateway, order.move_id.amount_residual), (1, '987', 'payphone', 0))
        emission = order.move_id.ec_fiscal_emission_ids
        with patch.object(sri_client, 'enviar_recepcion', return_value=('RECIBIDA', [])):
            emission.action_process()
        emission._save(next_attempt=False)
        with patch.object(sri_client, 'consultar_autorizacion', return_value=('AUTORIZADO', self.authorized_response(emission), [])):
            emission.action_process()
        status = self.call(path='/checkouts/SKN-TX-0001', token=token).json()['data']
        self.assertEqual(status['estado'], 'invoice_authorized')
        self.assertTrue(status['rideUrl'].endswith(BASE + '/checkouts/SKN-TX-0001/ride'))
        ride = self.call(path='/checkouts/SKN-TX-0001/ride', token=token)
        self.assertEqual((ride.status_code, ride.headers['Content-Type']), (200, 'application/pdf'))
        self.assertTrue(ride.content.startswith(b'%PDF'))
        xml = self.call(path='/checkouts/SKN-TX-0001/xml', token=token)
        self.assertEqual(xml.status_code, 200)
        self.assertIn(emission.access_key.encode(), xml.content)
        self.assert_error(self.call(path='/checkouts/SKN-TX-0001/ride', token=''), 401, 'API_KEY_INVALID')
        self.assert_error(self.call(path='/checkouts/SKN-TX-0001/ride'), 404, 'NOT_FOUND')

    def test_blocked_checkout_is_kept_and_resending_after_the_fix_completes_it(self):
        value = self.external_body()
        value['collection']['gateway'] = 'nueva'
        blocked = self.send(value)
        self.assertEqual(blocked.status_code, 202, blocked.text)
        self.assertEqual(blocked.json()['data']['estado'], 'blocked')
        self.assertIn('no está registrada', blocked.json()['data']['mensaje'])
        self.env['erpec.checkout.gateway'].create({'app_id': self.app.id, 'code': 'nueva', 'journal_id': self.bank.id})
        fixed = self.send(value)
        self.assertEqual((fixed.status_code, fixed.json()['data']['rawStatus']), (200, 'completed'), fixed.text)

    def test_invalid_requests_get_structured_errors_and_create_nothing(self):
        good = self.external_body()
        headers = {'Idempotency-Key': 'IDEM-1'}
        self.assert_error(self.call('POST', '/checkouts', raw='{', headers=headers), 400, 'INVALID_JSON')
        self.assert_error(self.call('POST', '/checkouts', raw='{"externalReference": NaN}', headers=headers), 400, 'INVALID_JSON')
        self.assert_error(self.call('POST', '/checkouts', raw=' ' * (MAX_BODY_BYTES + 1), headers=headers), 413, 'PAYLOAD_TOO_LARGE')
        self.assert_error(self.call('POST', '/checkouts', good), 400, 'IDEMPOTENCY_KEY_REQUIRED')
        self.assert_error(self.send(dict(good, customer={})), 422, 'PAYLOAD_INVALID')
        self.assert_error(self.call(path='/checkouts/NO-EXISTE'), 404, 'NOT_FOUND')
        self.assertFalse(self.orders.search_count([('app_id', '=', self.app.id)]))
        self.assertEqual(self.send(good).status_code, 201)
        changed = self.external_body()
        changed['customer']['legalName'] = 'Otro nombre'
        self.assert_error(self.send(changed), 409, 'IDEMPOTENCY_PAYLOAD_CONFLICT')

    def test_rate_limit_and_internal_failures(self):
        with patch.object(type(self.env['erpec.checkout.order']), '_describe', side_effect=RuntimeError('detalle interno')):
            response = self.send(self.external_body())
        self.assert_error(response, 500, 'INTERNAL_ERROR')
        self.assertNotIn('detalle interno', response.text)
        self.assertFalse(self.orders.search_count([('app_id', '=', self.app.id)]))
        self.app.requests_per_minute = 1
        self.env.cr.execute('UPDATE erpec_checkout_app SET window_start=NULL WHERE id=%s', [self.app.id])
        self.assertEqual(self.call().status_code, 200)
        self.assert_error(self.call(), 429, 'RATE_LIMITED')

    def test_billing_users_see_the_inbox_and_the_invoice_explains_its_origin(self):
        self.send(self.external_body())
        order = self.orders.search([('app_id', '=', self.app.id)])
        biller = new_test_user(self.env, login='checkout_pantallas', groups='base.group_user,account.group_account_invoice')
        views = self.env['erpec.checkout.order'].with_user(biller).get_views([(False, 'list'), (False, 'form'), (False, 'search')])
        self.assertIn('action_process', views['views']['form']['arch'])
        row = order.with_user(biller).web_read({'reference': {}, 'app_id': {'fields': {'display_name': {}}}, 'fiscal_state': {},
                                                'fiscal_message': {}, 'move_id': {'fields': {'display_name': {}}}})[0]
        self.assertEqual(row['app_id']['display_name'], self.app.name)
        move = order.move_id.with_user(biller)
        self.assertIn('no lo emitas desde el ERP', move.ec_checkout_note)
        self.assertEqual(move.action_open_checkout()['res_id'], order.id)
        self.assertIn('ec_checkout_note', self.env['account.move'].get_view(self.env.ref('account.view_move_form').id, 'form')['arch'])
        self.assertTrue(self.app.endpoint_url.endswith(BASE + '/checkouts'))
        self.assertIn('action_generate_key', self.env['erpec.checkout.app'].get_view(False, 'form')['arch'])

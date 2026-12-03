"""Webhook y retorno públicos de DEUNA. Nunca reciben tarjetas y ni el navegador ni el webhook acreditan un pago."""
import hmac
import json
import logging
import re

from markupsafe import escape
from odoo import http
from odoo.exceptions import AccessError, ValidationError
from odoo.http import request

from ..models.contract import REFERENCE_RE, SUCCESS
from ..models.provider import ConfigurationError

_logger = logging.getLogger(__name__)
MAX_BODY = 16384
KEY_RE = re.compile(r'[0-9a-f]{32}')


def anchor(link, label):
    return '<p><a href="%s" rel="noopener">%s</a></p>' % (escape(link), escape(label))


def page(title, message, status=200, link=None, link_label='Continuar en DEUNA', back=None):
    action = (anchor(link, link_label) if link else '') + (anchor(*back) if back else '')
    body = ('<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>SK ERP · DEUNA</title><style>body{font:18px system-ui;background:#f3f6fa;color:#182738;padding:8vh 6vw}'
            'main{max-width:650px;margin:auto;background:white;padding:36px;border-radius:16px}a{color:#065bc4}</style>'
            '<main><p>SK ERP</p><h1>%s</h1><p>%s</p>%s</main></html>') % (escape(title), escape(message), action)
    return request.make_response(body, headers=[('Content-Type', 'text/html; charset=utf-8'),
            ('Cache-Control', 'no-store'), ('Referrer-Policy', 'origin'), ('X-Content-Type-Options', 'nosniff')], status=status)


def answer(status, payload):
    """Respuesta uniforme del webhook: solo códigos de resultado, nunca datos del pago ni del ordenante."""
    return request.make_json_response(payload, status=status, headers=[('Cache-Control', 'no-store')])


def find_payment(reference, provider=None):
    if not REFERENCE_RE.fullmatch(reference or ''):
        return request.env['erpec.deuna.payment']
    domain = [('reference', '=', reference)] + ([('provider_id', '=', provider.id)] if provider else [])
    return request.env['erpec.deuna.payment'].sudo().search(domain, limit=1)


class DeunaController(http.Controller):
    @http.route('/payment/deuna/checkout/<string:reference>', type='http', auth='public', methods=['GET'], sitemap=False)
    def checkout(self, reference, **kwargs):
        # Público a propósito: la referencia no es adivinable y la página solo muestra el enlace ya generado por DEUNA.
        payment = find_payment(reference)
        if payment and payment.state == 'queued':
            return page('Preparando el pago', 'Tu solicitud está guardada. Actualiza el estado en unos instantes; no envíes otra solicitud.',
                        202, link='/payment/deuna/checkout/' + payment.reference, link_label='Actualizar estado')
        if not payment or payment.state != 'prepared':
            return page('Enlace no disponible', 'Consulta el estado del pago en SK ERP.', 404)
        return page('Pago preparado', 'Confirma los datos antes de continuar. El pago se completará en la aplicación de DEUNA.',
                    link=payment.checkout_url)

    @http.route('/payment/deuna/return/<string:reference>', type='http', auth='public', methods=['GET'], sitemap=False)
    def payment_return(self, reference, **kwargs):
        # El retorno solo informa. La confirmación llega por el webhook y la consulta `payment/info` del servidor.
        payment = find_payment(reference)
        if not payment or payment.state in ('draft', 'queued'):
            return page('Pago no identificado', 'Revisa la referencia del pago en SK ERP.', 404)
        back = payment._return_link()
        if payment.state == 'approved':
            return page('Pago confirmado', 'DEUNA confirmó el importe y la transacción. La conciliación se procesará en SK ERP.', back=back)
        if payment.state == 'review':
            return page('Revisión necesaria', 'No se pudo verificar o aplicar esta transacción automáticamente. Revisa el pago en SK ERP; '
                        'no lo repitas.', 409, back=back)
        return page('Verificando tu pago', 'Todavía no recibimos la confirmación de DEUNA. Si ya pagaste, espera unos instantes y no repitas el pago.',
                    202, link='/payment/deuna/return/' + payment.reference, link_label='Actualizar estado', back=back)

    @http.route('/payment/deuna/webhook/<string:key>', type='http', auth='public', methods=['POST'], csrf=False, sitemap=False)
    def webhook(self, key, **kwargs):
        provider = (request.env['erpec.deuna.provider'].sudo().search([('webhook_key', '=', key)], limit=1)
                    if KEY_RE.fullmatch(key or '') else request.env['erpec.deuna.provider'])
        if not provider or not provider.configured:
            _logger.warning('Webhook DEUNA no disponible code=DEUNA_WEBHOOK_DISABLED status=404 correlationId=ruta')
            return answer(404, {'success': False})
        try:
            expected = provider._secret('webhook_secret')
        except ConfigurationError:
            _logger.error('Webhook DEUNA sin secreto legible code=DEUNA_WEBHOOK_CONFIG status=503 correlationId=ruta')
            return answer(503, {'success': False})
        received = request.httprequest.headers.get(provider.webhook_header, '')
        if not received or not hmac.compare_digest(received.encode('utf-8'), expected.encode('utf-8')):
            _logger.warning('Credencial de webhook DEUNA inválida code=DEUNA_WEBHOOK_AUTH status=401 correlationId=ruta')
            return answer(401, {'success': False})
        length = request.httprequest.content_length
        if length is not None and length > MAX_BODY:
            return answer(413, {'success': False})
        # El cuerpo se conserva: si hay un fallo de serialización, Odoo repite la petición y debe poder releerlo.
        raw = request.httprequest.get_data(cache=True)
        if len(raw) > MAX_BODY:
            return answer(413, {'success': False})
        try:
            notification = json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            return answer(400, {'success': False})
        reference = str(notification.get('internalTransactionReference') or '').strip() if isinstance(notification, dict) else ''
        if not REFERENCE_RE.fullmatch(reference):
            _logger.warning('Referencia de webhook DEUNA inválida code=DEUNA_WEBHOOK_REFERENCE status=400 correlationId=ruta')
            return answer(400, {'success': False})
        # El cuerpo (con datos personales) no se registra ni se usa para acreditar: solo identifica el pago.
        if str(notification.get('status') or '').upper() != SUCCESS:
            return answer(200, {'success': True, 'stage': 'NOT_SUCCESS'})
        payment = find_payment(reference, provider)
        if not payment:
            _logger.warning('Webhook DEUNA sin pago asociado code=DEUNA_CHECKOUT_NOT_FOUND status=200 correlationId=%s', reference)
            return answer(200, {'success': True, 'stage': 'CHECKOUT_NOT_FOUND'})
        payment = payment.with_user(request.env.ref('base.user_admin')).sudo().with_company(payment.company_id)
        try:
            state = payment._notify()
        except (ValidationError, AccessError):
            _logger.warning('Webhook DEUNA con pago no preparado code=DEUNA_NOT_PREPARED status=200 correlationId=%s', reference)
            return answer(200, {'success': True, 'stage': 'NOT_PREPARED'})
        request.env.ref('erpec_deuna.payment_cron').sudo()._trigger()
        if state == 'confirming':
            # La consulta no dio un resultado final: 502 para que DEUNA reintente la notificación.
            return answer(502, {'success': False})
        return answer(200, {'success': True, 'stage': state.upper()})

"""Interfaz HTTP 1.0 para aplicaciones de origen: sin sesión, autenticada por la clave de la aplicación.

La empresa, la autoridad fiscal y los destinos contables salen de la aplicación autenticada, nunca de lo recibido.
"""
import base64
import json
import logging
import re
import uuid

from psycopg2 import errors as pg_errors
from odoo import http
from odoo.exceptions import AccessError
from odoo.http import request

from ..models.contract import CONTRACT_VERSION, MAX_BODY_BYTES, MAX_ITEMS, REFERENCE_RE, CheckoutError
from ..models.processing import BASE_PATH, NATIVE_PAYMENT_CODES

_logger = logging.getLogger(__name__)
CORRELATION_RE = re.compile(r'[A-Za-z0-9._-]{8,64}')
DOCUMENTS = {'ride': ('ride_pdf', 'application/pdf', 'pdf'), 'xml': ('xml_authorized', 'application/xml', 'xml')}
ROUTE = {'type': 'http', 'auth': 'public', 'csrf': False, 'save_session': False, 'sitemap': False}


def respond(status, payload, correlation):
    return request.make_json_response(payload, status=status, headers=[
        ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff'), ('X-Correlation-Id', correlation)])


def failure(status, code, message, correlation):
    _logger.warning('Interfaz de checkout code=%s statusCode=%d correlationId=%s userId=%s', code, status, correlation, request.env.uid)
    return respond(status, {'success': False, 'code': code, 'statusCode': status, 'error': message, 'correlationId': correlation,
                            'data': {'code': code, 'mensaje': message}}, correlation)


def handle(operation):
    """Autentica, aplica los límites y traduce cualquier fallo a una respuesta estructurada sin detalles internos."""
    received = request.httprequest.headers.get('X-Correlation-Id', '')
    correlation = received if CORRELATION_RE.fullmatch(received) else uuid.uuid4().hex
    try:
        scheme, _, token = request.httprequest.headers.get('Authorization', '').partition(' ')
        app = request.env['erpec.checkout.app']._authenticate(token.strip() if scheme.lower() == 'bearer' else '')
        app._admit()
        return operation(app, correlation)
    except CheckoutError as error:
        return failure(error.status, error.code, str(error), correlation)
    except (pg_errors.SerializationFailure, pg_errors.DeadlockDetected, pg_errors.LockNotAvailable):
        # Odoo repite la petición completa.
        raise
    except AccessError as error:
        request.env.cr.rollback()
        return failure(403, 'NOT_ALLOWED', str(error), correlation)
    except Exception as error:
        request.env.cr.rollback()
        _logger.error('Fallo de la interfaz de checkout code=INTERNAL_ERROR statusCode=500 correlationId=%s userId=%s exceptionType=%s',
                      correlation, request.env.uid, type(error).__name__)
        return failure(500, 'INTERNAL_ERROR', 'Error interno del ERP. Informa la correlación a su administración.', correlation)


def reject_constant(value):
    raise ValueError('Número no admitido: ' + value)


def read_body():
    too_large = CheckoutError('PAYLOAD_TOO_LARGE', 'La solicitud supera %d KB.' % (MAX_BODY_BYTES // 1024), 413)
    length = request.httprequest.content_length
    if length is not None and length > MAX_BODY_BYTES:
        raise too_large
    # El cuerpo se conserva: ante un fallo de serialización Odoo repite la petición y debe poder releerlo.
    raw = request.httprequest.get_data(cache=True)
    if len(raw) > MAX_BODY_BYTES:
        raise too_large
    try:
        return json.loads(raw.decode('utf-8'), parse_constant=reject_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise CheckoutError('INVALID_JSON', 'El cuerpo debe ser JSON en UTF-8.', 400) from error


def find_order(app, reference):
    order = (request.env['erpec.checkout.order'].sudo().search([('app_id', '=', app.id), ('reference', '=', reference)], limit=1)
             if REFERENCE_RE.fullmatch(reference) else None)
    if not order:
        raise CheckoutError('NOT_FOUND', 'No existe un checkout con esa referencia para esta aplicación.', 404)
    return order


class CheckoutController(http.Controller):
    @http.route(BASE_PATH + '/capabilities', methods=['GET'], **ROUTE)
    def capabilities(self, **kwargs):
        def operation(app, correlation):
            limits = app._plan_limits()
            data = {'contractVersion': CONTRACT_VERSION, 'source': 'ERP_EC', 'ready': not app._missing(),
                    'application': {'code': app.code, 'name': app.name},
                    'company': {'name': app.company_id.name, 'identification': app.company_id.vat or None},
                    'fiscalAuthority': app.fiscal_authority, 'contractProfile': app.contract_profile, 'currency': 'USD',
                    'gateways': sorted(app.gateway_ids.mapped('code')), 'taxRates': sorted(app.tax_ids.mapped('amount')),
                    'paymentMethods': list(NATIVE_PAYMENT_CODES) if app.fiscal_authority == 'erp' else None,
                    'limits': {'requestsPerMinute': min(app.requests_per_minute, limits['rate']) if limits else app.requests_per_minute,
                               'maxBodyBytes': MAX_BODY_BYTES, 'maxItems': MAX_ITEMS}}
            return respond(200, {'success': True, 'data': data}, correlation)
        return handle(operation)

    @http.route(BASE_PATH + '/checkouts', methods=['POST'], **ROUTE)
    def create_checkout(self, **kwargs):
        def operation(app, correlation):
            body = read_body()
            key = request.httprequest.headers.get('Idempotency-Key', '').strip()
            with request.env.cr.savepoint():
                order, repeated = request.env['erpec.checkout.order']._receive(app, body, key, correlation)
            if order.state != 'completed':
                order._process()
            data = order._describe(repeated)
            # 201: registrada ahora; 200: ya estaba; 202: conservada, pero requiere revisión en el ERP.
            status = 202 if data['rawStatus'] != 'completed' else 200 if repeated else 201
            return respond(status, {'success': True, 'data': data}, correlation)
        return handle(operation)

    @http.route(BASE_PATH + '/checkouts/<string:reference>', methods=['GET'], **ROUTE)
    def checkout_status(self, reference, **kwargs):
        def operation(app, correlation):
            return respond(200, {'success': True, 'data': find_order(app, reference)._describe()}, correlation)
        return handle(operation)

    @http.route(BASE_PATH + '/checkouts/<string:reference>/<any(ride,xml):kind>', methods=['GET'], **ROUTE)
    def checkout_document(self, reference, kind, **kwargs):
        def operation(app, correlation):
            order = find_order(app, reference)
            field, mimetype, extension = DOCUMENTS[kind]
            emission = order._authorized_emission()
            content = emission[field] if emission else False
            if not content:
                raise CheckoutError('DOCUMENT_NOT_AVAILABLE', 'El documento todavía no está autorizado o no lo emitió el ERP.', 404)
            return request.make_response(base64.b64decode(content), headers=[
                ('Content-Type', mimetype), ('Content-Disposition', 'attachment; filename="%s.%s"' % (emission.access_key, extension)),
                ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff'), ('X-Correlation-Id', correlation)])
        return handle(operation)

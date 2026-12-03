"""Contrato 1.0 de entrada de cobros externos: validación y huella, sin acceso a base ni red.

La forma del cuerpo es la que ya envían SKNOMINA y SINKRONET Facturador (`externalReference`, `customer`, `invoice`).
El bloque `collection` declara el cobro; el perfil `snf26r1` lo deriva de `invoice.metadata` para esos orígenes.
"""
import copy
import hashlib
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from odoo.exceptions import ValidationError
from odoo.addons.erpec_base.money import cents

CONTRACT_VERSION = '1.0'
BASE_PATH = '/erpec/integrations/v1'
PROFILES = [('checkout', 'Cobros externos (bloque collection obligatorio)'),
            ('snf26r1', 'Compatibilidad SKNOMINA y Facturador (cobro tomado de metadata)')]
# La referencia forma parte de la ruta de consulta: no admite barras.
REFERENCE_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,63}')
IDEMPOTENCY_RE = re.compile(r'[\x21-\x7e]{1,128}')
GATEWAY_RE = re.compile(r'[a-z0-9][a-z0-9_-]{0,31}')
TRANSACTION_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}')
PAYMENT_CODE_RE = re.compile(r'[0-9]{2}')
EMAIL_RE = re.compile(r'[^@\s]+@[^@\s]+\.[^@\s]+')
IDENTIFICATION_LENGTH = {'04': 13, '05': 10}
IDENTIFICATION_TYPES = ('04', '05', '06')
PASSPORT_RE = re.compile(r'[A-Za-z0-9-]{3,20}')
MAX_BODY_BYTES = 65536
MAX_ITEMS = 200
MAX_PAYMENTS = 10
MAX_NUMBER = Decimal('1000000000')


class CheckoutError(ValidationError):
    """Error del contrato de cobros externos: código estable, estado HTTP y mensaje para quien integra."""

    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code = code
        self.status = status


def invalid(field, message):
    raise CheckoutError('PAYLOAD_INVALID', '%s: %s' % (field, message))


def block(value, field):
    if not isinstance(value, dict):
        invalid(field, 'se requiere un objeto.')
    return value


def text(value, field, limit, required=True):
    if value is None:
        value = ''
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        invalid(field, 'se requiere texto.')
    value = str(value).strip()
    if required and not value:
        invalid(field, 'es obligatorio.')
    if len(value) > limit or any(ord(char) < 32 and char not in '\t\n' for char in value):
        invalid(field, 'admite hasta %d caracteres sin caracteres de control.' % limit)
    return value


def decimal(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        invalid(field, 'se requiere un número.')
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        invalid(field, 'se requiere un número.')
    if not number.is_finite() or number < 0 or number > MAX_NUMBER or -number.as_tuple().exponent > 6:
        invalid(field, 'usa un número no negativo con un máximo de seis decimales.')
    return number


def money(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        invalid(field, 'se requiere un importe.')
    try:
        result = cents(value)
    except ValidationError as error:
        invalid(field, str(error))
    if not 0 < result <= int(MAX_NUMBER) * 100:
        invalid(field, 'el importe debe ser mayor que cero.')
    return result


def day(value, field):
    """Fecha ISO (o fecha y hora ISO, de la que se toma el día)."""
    value = text(value, field, 40, required=False)
    if not value:
        return False
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        invalid(field, 'usa el formato AAAA-MM-DD.')


def _customer(value):
    data = block(value, 'customer')
    identification = text(data.get('identification'), 'customer.identification', 20)
    kind = text(data.get('identificationType'), 'customer.identificationType', 2, required=False)
    if not kind:
        kind = {13: '04', 10: '05'}.get(len(identification) if identification.isdigit() else 0, '')
    if kind not in IDENTIFICATION_TYPES:
        invalid('customer.identificationType', 'se admite 04 (RUC), 05 (cédula) o 06 (pasaporte).')
    length = IDENTIFICATION_LENGTH.get(kind)
    if (length and (not identification.isdigit() or len(identification) != length)) or (not length and not PASSPORT_RE.fullmatch(identification)):
        invalid('customer.identification', 'no corresponde al tipo de identificación indicado.')
    email = text(data.get('email'), 'customer.email', 254, required=False)
    if email and not EMAIL_RE.fullmatch(email):
        invalid('customer.email', 'no es un correo válido.')
    return {'type': kind, 'identification': identification, 'name': text(data.get('legalName'), 'customer.legalName', 300),
            'address': text(data.get('address'), 'customer.address', 300), 'email': email,
            'phone': text(data.get('phone'), 'customer.phone', 32, required=False)}


def _items(value):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_ITEMS:
        invalid('invoice.items', 'envía de 1 a %d ítems.' % MAX_ITEMS)
    result = []
    for index, raw in enumerate(value):
        field = 'invoice.items[%d]' % index
        item = block(raw, field)
        quantity = decimal(item.get('quantity'), field + '.quantity')
        price = decimal(item.get('unitPrice'), field + '.unitPrice')
        discount = decimal(item.get('discount', 0) or 0, field + '.discount')
        rate = decimal(item.get('vatRate'), field + '.vatRate')
        if quantity <= 0:
            invalid(field + '.quantity', 'debe ser mayor que cero.')
        if discount > price:
            invalid(field + '.discount', 'es un importe por unidad y no puede superar el precio unitario.')
        if rate > 100:
            invalid(field + '.vatRate', 'no es una tarifa válida.')
        result.append({'code': text(item.get('code'), field + '.code', 64, required=False),
                       'description': text(item.get('description'), field + '.description', 500),
                       'quantity': quantity, 'unit_price': price, 'discount': discount, 'vat_rate': rate})
    return result


def _payments(value):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_PAYMENTS:
        invalid('invoice.payments', 'envía de 1 a %d formas de pago.' % MAX_PAYMENTS)
    methods, total = set(), 0
    for index, raw in enumerate(value):
        field = 'invoice.payments[%d]' % index
        payment = block(raw, field)
        method = text(payment.get('method'), field + '.method', 2)
        if not PAYMENT_CODE_RE.fullmatch(method):
            invalid(field + '.method', 'usa el código SRI de dos dígitos.')
        methods.add(method)
        total += money(payment.get('amount'), field + '.amount')
    if len(methods) != 1:
        invalid('invoice.payments', 'esta versión admite una sola forma de pago SRI por factura.')
    return methods.pop(), total


def _collection(body, metadata, profile, paid_total):
    declared = body.get('collection')
    if declared is None and profile == 'snf26r1':
        declared = {'gateway': str(metadata.get('provider') or '').strip().lower(),
                    'transactionId': metadata.get('paymentTransactionId'),
                    'amount': str(Decimal(paid_total) / 100), 'status': 'approved'}
    data = block(declared, 'collection')
    if str(data.get('status') or '').strip().lower() != 'approved':
        invalid('collection.status', 'solo se registran cobros con estado approved confirmado por el origen.')
    if str(data.get('currency') or 'USD').strip().upper() != 'USD':
        invalid('collection.currency', 'solo se admite USD.')
    gateway = text(data.get('gateway'), 'collection.gateway', 32).lower()
    transaction = text(data.get('transactionId'), 'collection.transactionId', 128)
    if not GATEWAY_RE.fullmatch(gateway):
        invalid('collection.gateway', 'usa minúsculas, números, guion o guion bajo.')
    if not TRANSACTION_RE.fullmatch(transaction):
        invalid('collection.transactionId', 'contiene caracteres no admitidos.')
    amount = money(data.get('amount'), 'collection.amount')
    if amount != paid_total:
        invalid('collection.amount', 'debe coincidir con la suma de invoice.payments.')
    return {'gateway': gateway, 'transaction_id': transaction, 'amount_cents': amount,
            'paid_on': day(data.get('paidAt'), 'collection.paidAt')}


def _external_document(value):
    if value is None:
        return False
    data = block(value, 'externalDocument')
    number = text(data.get('number'), 'externalDocument.number', 17)
    key = text(data.get('accessKey'), 'externalDocument.accessKey', 49)
    if not re.fullmatch(r'[0-9]{3}-[0-9]{3}-[0-9]{9}', number):
        invalid('externalDocument.number', 'usa el formato 001-001-000000001.')
    if not re.fullmatch(r'[0-9]{49}', key):
        invalid('externalDocument.accessKey', 'la clave de acceso tiene 49 dígitos.')
    return {'number': number, 'access_key': key}


def parse(body, profile):
    """Valida el cuerpo y devuelve los datos normalizados. Lanza `CheckoutError` con el campo y la corrección."""
    data = block(body, 'cuerpo')
    if len(json.dumps(data, ensure_ascii=False).encode('utf-8')) > MAX_BODY_BYTES:
        raise CheckoutError('PAYLOAD_TOO_LARGE', 'La solicitud supera %d KB.' % (MAX_BODY_BYTES // 1024), 413)
    reference = text(data.get('externalReference'), 'externalReference', 64)
    if not REFERENCE_RE.fullmatch(reference):
        invalid('externalReference', 'usa letras, números y . _ : -')
    invoice = block(data.get('invoice'), 'invoice')
    if str(invoice.get('currency') or 'USD').strip().upper() != 'USD':
        invalid('invoice.currency', 'solo se admite USD.')
    metadata = invoice.get('metadata') or {}
    block(metadata, 'invoice.metadata')
    payment_code, paid_total = _payments(invoice.get('payments'))
    return {'reference': reference, 'customer': _customer(data.get('customer')), 'items': _items(invoice.get('items')),
            'issue_date': day(invoice.get('issueDate'), 'invoice.issueDate'), 'payment_code': payment_code,
            'collection': _collection(data, metadata, profile, paid_total),
            'external_document': _external_document(data.get('externalDocument'))}


def digest(body):
    """Huella del contenido. La fecha de emisión se excluye: un reintento en otro día no es otra venta."""
    value = copy.deepcopy(body)
    if isinstance(value.get('invoice'), dict):
        value['invoice'].pop('issueDate', None)
    canonical = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()

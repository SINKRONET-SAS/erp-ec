"""Contrato DEUNA Negocios (Sandbox): validación de solicitudes y evaluación de respuestas, sin acceso a base ni red.

Los nombres de campos y estados siguen al adaptador móvil revisado (DEU26-R5) y al PDF técnico de DEUNA. El nombre
`idTransacionReference` se conserva tal cual lo escribe el contrato, aunque parezca un error tipográfico.
"""
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from odoo.exceptions import ValidationError

REFERENCE_RE = re.compile(r'SK[0-9A-F]{16}')  # 18 caracteres: DEUNA exige menos de 20.
FORMAT_LINK = '0'
MAX_DETAIL = 50
MAX_AMOUNT_CENTS = 10000000  # Techo de seguridad anti error de digitación (USD 100 000).
MAX_EXPIRY_MINUTES = 720  # Límite documentado para QR dinámico.
MAX_LINK_LENGTH = 2000
MAX_TRANSACTION_ID = 64
SUCCESS = 'SUCCESS'


class PaymentPending(ValidationError):
    """DEUNA todavía no informa un estado final: reintentar más tarde, no es un rechazo."""


class PaymentMismatch(ValidationError):
    """El resultado no corresponde a este pago: no reintentar, requiere revisión humana."""


def cents(value):
    """Convierte un importe a centavos exactos; rechaza negativos, no finitos y más de dos decimales."""
    try:
        result = Decimal(str(value)) * 100
    except (InvalidOperation, ValueError) as error:
        raise ValidationError('Usa importes numéricos con un máximo de dos decimales.') from error
    if not result.is_finite() or result != result.to_integral_value() or result < 0:
        raise ValidationError('Usa importes no negativos con un máximo de dos decimales.')
    return int(result)


def payment_request(reference, amount_cents, detail, point_of_sale, callback_url=None, expiry_minutes=0):
    """Cuerpo de `payment/request` para un cobro por enlace (formato 0) con QR dinámico."""
    if not REFERENCE_RE.fullmatch(reference or ''):
        raise ValidationError('DEUNA_REFERENCE: la referencia interna debe tener 18 caracteres válidos.')
    if type(amount_cents) is not int or not 0 < amount_cents <= MAX_AMOUNT_CENTS:
        raise ValidationError('DEUNA_AMOUNT: el importe debe ser mayor que cero y no superar USD %s.' % (MAX_AMOUNT_CENTS // 100))
    detail = (detail or '').strip()
    if not detail or len(detail) > MAX_DETAIL:
        raise ValidationError('DEUNA_DETAIL: el detalle debe tener entre 1 y %s caracteres.' % MAX_DETAIL)
    point_of_sale = (point_of_sale or '').strip()
    if not point_of_sale:
        raise ValidationError('DEUNA_POS: falta el punto de venta configurado.')
    payload = {
        'pointOfSale': point_of_sale, 'qrType': 'dynamic', 'amount': float(Decimal(amount_cents) / 100),
        'detail': detail, 'internalTransactionReference': reference, 'format': FORMAT_LINK,
    }
    if expiry_minutes:
        if type(expiry_minutes) is not int or not 1 <= expiry_minutes <= MAX_EXPIRY_MINUTES:
            raise ValidationError('DEUNA_EXPIRY: la expiración debe ser de 1 a %s minutos.' % MAX_EXPIRY_MINUTES)
        payload['expiredTime'] = expiry_minutes
    if callback_url:
        payload['callbackUrl'] = callback_url
    return payload


def payment_info_request(reference):
    """Cuerpo de `payment/info` por referencia interna (`idType` 1)."""
    if not REFERENCE_RE.fullmatch(reference or ''):
        raise ValidationError('DEUNA_REFERENCE: la referencia interna debe tener 18 caracteres válidos.')
    return {'idTransacionReference': reference, 'idType': '1'}


def parse_payment_response(data):
    """Valida la respuesta de `payment/request`: estado 1, enlace HTTPS sin credenciales y transactionId."""
    if not isinstance(data, dict) or str(data.get('status')) != '1':
        raise ValidationError('DEUNA_RESPONSE: DEUNA no aceptó la solicitud; consulta su portal.')
    link = data.get('deeplink')
    transaction_id = data.get('transactionId')
    parsed = urlsplit(link if isinstance(link, str) else '')
    if (not isinstance(link, str) or len(link) > MAX_LINK_LENGTH or parsed.scheme != 'https' or not parsed.hostname
            or parsed.username or parsed.password):
        raise ValidationError('DEUNA_LINK: respuesta inesperada; revisa la transacción en DEUNA antes de repetir.')
    if isinstance(transaction_id, bool) or not isinstance(transaction_id, (str, int)) \
            or not str(transaction_id).strip() or len(str(transaction_id)) > MAX_TRANSACTION_ID:
        raise ValidationError('DEUNA_RESPONSE: falta el identificador de la transacción.')
    return link, str(transaction_id).strip()


def evaluate_payment_info(data, reference, amount_cents, point_of_sale, expected_transaction_id=None):
    """Interpreta `payment/info`. Devuelve el `transactionId` si está pagado y coincide todo.

    Lanza `DEUNA_PENDING` si el estado no es final y `DEUNA_MISMATCH` si algún dato no coincide. Los datos personales
    del ordenante que pueda traer la respuesta no se leen ni se conservan.
    """
    if not isinstance(data, dict):
        raise ValidationError('DEUNA_RESPONSE: respuesta no válida de la consulta.')
    if str(data.get('status') or '').upper() != SUCCESS:
        raise PaymentPending('DEUNA_PENDING: DEUNA todavía no informa un pago exitoso.')
    try:
        received = cents(data.get('amount')) if not isinstance(data.get('amount'), bool) else None
    except ValidationError:
        received = None
    transaction_id = str(data.get('transactionId') or '').strip()
    if (str(data.get('internalTransactionReference') or '') != reference or received is None or received != amount_cents
            or str(data.get('currency') or '').upper() != 'USD' or str(data.get('posId') or '') != (point_of_sale or '')
            or not point_of_sale or len(transaction_id) > MAX_TRANSACTION_ID
            or (expected_transaction_id and transaction_id and transaction_id != expected_transaction_id)):
        raise PaymentMismatch('DEUNA_MISMATCH: el resultado no coincide con este pago. No se activó el contrato.')
    return transaction_id

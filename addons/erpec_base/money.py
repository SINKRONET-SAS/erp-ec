"""Importes monetarios exactos, sin acceso a base ni red."""
from decimal import Decimal, InvalidOperation

from odoo.exceptions import ValidationError


def cents(value):
    """Convierte un importe a centavos exactos; rechaza negativos, no finitos y más de dos decimales."""
    try:
        result = Decimal(str(value)) * 100
    except (InvalidOperation, ValueError) as error:
        raise ValidationError('Usa importes numéricos con un máximo de dos decimales.') from error
    if not result.is_finite() or result != result.to_integral_value() or result < 0:
        raise ValidationError('Usa importes no negativos con un máximo de dos decimales.')
    return int(result)

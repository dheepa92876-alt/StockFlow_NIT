from decimal import Decimal
from typing import Optional, Union, Any


class IncompatibleUnitsError(ValueError):
    """Raised when attempting to convert between incompatible physical dimensions or unknown units."""
    pass


# Canonical unit categories
MASS_UNITS = {'g', 'kg'}
VOLUME_UNITS = {'ml', 'l', 'litre', 'liter'}
COUNT_UNITS = {'piece', 'pcs', 'pc', 'packet', 'pkt', 'pkts', 'carton', 'ctn'}

# Normalization map
CANONICAL_MAP = {
    'g': 'g',
    'gram': 'g',
    'grams': 'g',
    'kg': 'kg',
    'kilogram': 'kg',
    'kilograms': 'kg',
    'ml': 'ml',
    'millilitre': 'ml',
    'milliliter': 'ml',
    'l': 'litre',
    'litre': 'litre',
    'liter': 'litre',
    'piece': 'piece',
    'pieces': 'piece',
    'pc': 'piece',
    'pcs': 'piece',
    'packet': 'packet',
    'packets': 'packet',
    'pkt': 'packet',
    'pkts': 'packet',
    'carton': 'carton',
    'cartons': 'carton',
    'ctn': 'carton',
}


def normalize_unit_code(unit: Any) -> str:
    """Normalize unit code from string or Unit model instance."""
    if hasattr(unit, 'code'):
        code = str(unit.code).strip().lower()
    else:
        code = str(unit).strip().lower()

    if code in CANONICAL_MAP:
        return CANONICAL_MAP[code]
    return code


def get_unit_dimension(unit_code: str) -> Optional[str]:
    """Return physical dimension ('MASS', 'VOLUME', 'COUNT') of canonical unit code."""
    if unit_code in ('g', 'kg'):
        return 'MASS'
    if unit_code in ('ml', 'litre'):
        return 'VOLUME'
    if unit_code in ('piece', 'packet', 'carton'):
        return 'COUNT'
    return None


def convert(qty: Union[Decimal, int, str, float], from_unit: Any, to_unit: Any, item: Any = None) -> Decimal:
    """
    Convert quantity between compatible units using Decimal.
    Rule 1: Use Decimal for ALL money and quantities. Never float.
    Rule 2: Base units are g, ml, piece.

    Supports:
      - kg <-> g (1 kg = 1000 g)
      - litre <-> ml (1 litre = 1000 ml)
      - carton <-> packet (1 carton = 20 packets, or item.packets_per_carton if provided)
      - piece, packet, carton conversions
      - Database UnitConversion lookup if available

    Raises IncompatibleUnitsError for incompatible dimensions (e.g. kg to ml).
    """
    if qty is None:
        raise ValueError("Quantity cannot be None")

    if not isinstance(qty, Decimal):
        qty = Decimal(str(qty))

    from_code = normalize_unit_code(from_unit)
    to_code = normalize_unit_code(to_unit)

    if from_code == to_code:
        return qty

    dim_from = get_unit_dimension(from_code)
    dim_to = get_unit_dimension(to_code)

    # 1. Fast built-in conversions within same physical dimension (0 DB queries)
    if dim_from == 'MASS' and dim_to == 'MASS':
        if from_code == 'kg' and to_code == 'g':
            return qty * Decimal('1000')
        if from_code == 'g' and to_code == 'kg':
            return qty / Decimal('1000')

    if dim_from == 'VOLUME' and dim_to == 'VOLUME':
        if from_code == 'litre' and to_code == 'ml':
            return qty * Decimal('1000')
        if from_code == 'ml' and to_code == 'litre':
            return qty / Decimal('1000')

    if dim_from == 'COUNT' and dim_to == 'COUNT':
        packets_per_carton = Decimal('20')
        if item is not None and getattr(item, 'packets_per_carton', None):
            packets_per_carton = Decimal(str(item.packets_per_carton))

        if from_code == 'carton' and to_code == 'packet':
            return qty * packets_per_carton
        if from_code == 'packet' and to_code == 'carton':
            return qty / packets_per_carton
        if from_code in ('packet', 'piece') and to_code in ('packet', 'piece'):
            return qty

    # 2. Check cached database UnitConversion for custom rules
    try:
        from masters.models import UnitConversion
        # Try item-specific conversion first
        item_id = getattr(item, 'id', None) if item else None
        if item_id:
            conv = UnitConversion.objects.filter(
                from_unit__code__iexact=from_code,
                to_unit__code__iexact=to_code,
                item_id=item_id
            ).first()
            if conv:
                return qty * conv.multiplier

            inv_conv = UnitConversion.objects.filter(
                from_unit__code__iexact=to_code,
                to_unit__code__iexact=from_code,
                item_id=item_id
            ).first()
            if inv_conv and inv_conv.multiplier != Decimal('0'):
                return qty / inv_conv.multiplier

        # Global conversion
        conv = UnitConversion.objects.filter(
            from_unit__code__iexact=from_code,
            to_unit__code__iexact=to_code,
            item__isnull=True
        ).first()
        if conv:
            return qty * conv.multiplier

        inv_conv = UnitConversion.objects.filter(
            from_unit__code__iexact=to_code,
            to_unit__code__iexact=from_code,
            item__isnull=True
        ).first()
        if inv_conv and inv_conv.multiplier != Decimal('0'):
            return qty / inv_conv.multiplier
    except Exception:
        pass

    if dim_from is None or dim_to is None or dim_from != dim_to:
        raise IncompatibleUnitsError(
            f"Cannot convert between incompatible units: '{from_unit}' ({dim_from}) and '{to_unit}' ({dim_to})"
        )
        if from_code == 'packet' and to_code == 'piece':
            return qty
        if from_code == 'piece' and to_code == 'packet':
            return qty

        # Carton <-> Piece
        if from_code == 'carton' and to_code == 'piece':
            return qty * packets_per_carton
        if from_code == 'piece' and to_code == 'carton':
            return qty / packets_per_carton

    raise IncompatibleUnitsError(f"No conversion available between '{from_unit}' and '{to_unit}'")

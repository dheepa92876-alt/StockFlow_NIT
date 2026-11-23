from decimal import Decimal, ROUND_HALF_UP
from typing import Union

TWOPLACES = Decimal('0.01')


def quantize_money(value: Union[Decimal, int, str, float]) -> Decimal:
    """
    Quantize monetary values to 2 decimal places (paise) using ROUND_HALF_UP.
    Rule 1: Use Decimal for ALL money and quantities. Never float.
    Money is rounded to paise with ROUND_HALF_UP.
    """
    if value is None:
        return Decimal('0.00')

    if isinstance(value, float):
        # Convert float via string representation to preserve literal digits
        dec_val = Decimal(str(value))
    elif not isinstance(value, Decimal):
        dec_val = Decimal(str(value))
    else:
        dec_val = value

    return dec_val.quantize(TWOPLACES, rounding=ROUND_HALF_UP)

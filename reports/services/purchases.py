from datetime import date
from typing import Any, Dict, Optional, Union

from inventory.services.purchase import purchase_register
from reports.services.helpers import parse_date_filter


def get_purchase_register_report(
    date_from: Optional[Union[date, str]] = None,
    date_to: Optional[Union[date, str]] = None,
) -> Dict[str, Any]:
    """
    Purchase Register derived strictly from posted Purchase invoices.
    """
    df = parse_date_filter(date_from)
    dt = parse_date_filter(date_to)

    result = purchase_register(date_from=df, date_to=dt)
    return {
        'rows': result.rows,
        'totals': result.totals,
    }

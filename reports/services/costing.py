from datetime import date
from typing import Any, Dict, Optional, Union

from production.services.costing import product_cost_summary
from reports.services.helpers import parse_date_filter


def get_cost_and_margin_report(
    date_from: Optional[Union[date, str]] = None,
    date_to: Optional[Union[date, str]] = None,
) -> Dict[str, Any]:
    """
    Cost per packet and margin per finished product variant.
    Derived from posted ProductionRun batches and ingredient ledger valuations.
    """
    df = parse_date_filter(date_from)
    dt = parse_date_filter(date_to)

    summary_list = product_cost_summary(date_from=df, date_to=dt)
    products = []
    for entry in summary_list:
        row = dict(entry)
        row['item'] = entry['product']
        products.append(row)

    return {
        'products': products,
        'date_from': df,
        'date_to': dt,
    }

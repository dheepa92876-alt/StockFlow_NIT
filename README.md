# StockFlow: Order-to-Audit system for a small food manufacturer

StockFlow is an Order-to-Audit management system engineered for a small South Indian food and snack manufacturing facility.

## Product Overview
Two loops meet at finished-goods stock in StockFlow:
1. **Sales Loop**: Order &rarr; Approval &rarr; GST Invoice &rarr; Dispatch &rarr; Payment
2. **Production Loop**: Purchase &rarr; Issue per BOM &rarr; Production Run &rarr; Variance &rarr; Cost per Packet

From order to audit, in one flow.

## Stack
- **Backend**: Django 6, SQLite (Postgres-ready settings)
- **Frontend**: Tailwind CSS, HTMX, Alpine.js
- **Testing**: pytest, pytest-django
- **Reports & Export**: openpyxl (Excel), xhtml2pdf (PDF)

## Architectural Principles (RULES.md)
- **Strict Decimal Precision**: Python `Decimal` for all money and quantities rounded to paise with `ROUND_HALF_UP`.
- **Base Units**: Stock quantities stored in base units (g, ml, piece), converted only at the edges.
- **Real-Time Stock Ledger**: Stock balance is strictly the sum of `StockMovement` entries; never cached or overwritten.
- **Row-Level Concurrency Locking**: All critical stock operations utilize `select_for_update()` inside `transaction.atomic()`.
- **Decoupled Services Layer**: Views contain zero business logic and delegate to service functions.
- **Immutable Audit Trail**: Posted records are never deleted; corrections use credit notes or reversing movements.
- **Mobile-First Responsive Interface**: 48px minimum tap targets, flat cards with 12px radius and 0.5px tan borders.

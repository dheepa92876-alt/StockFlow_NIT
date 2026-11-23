# Order-to-Audit System

An Order-to-Audit management system for a small South Indian snack factory.

## Overview
Two loops meet at finished-goods stock:
1. **Sales Loop**: Order &rarr; Approval &rarr; GST Invoice &rarr; Dispatch &rarr; Payment
2. **Production Loop**: Purchase &rarr; Issue per BOM &rarr; Production Run &rarr; Variance &rarr; Cost per Packet

## Stack
- **Backend**: Django 6, SQLite (Postgres-ready settings)
- **Frontend**: Tailwind CSS, HTMX, Alpine.js
- **Testing**: pytest, pytest-django
- **Reports & Export**: openpyxl (Excel), xhtml2pdf (PDF)

## Architectural Principles
- **Business Logic in Services**: All business operations live inside dedicated `services/` packages in each Django app.
- **Stock Real-Time Ledger**: Stock is never cached or stored as an overwritten balance; it is computed as the sum of immutable ledger entries (`StockMovement`).
- **Precision**: All financial and quantity calculations use Python `Decimal` rounded to paise (`ROUND_HALF_UP`).
- **Base Units**: Stock quantities stored in base units (grams, milliliters, pieces).
- **Concurrency Protection**: Stock checks and movements lock rows with `select_for_update()` inside `transaction.atomic()`.
- **Auditability**: Posted records are never deleted; corrections use credit notes or reversing movements. All edits are logged.

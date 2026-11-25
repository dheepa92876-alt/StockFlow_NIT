#!/bin/sh
set -e

echo "=== StockFlow Initialization ==="

echo "1. Applying database migrations..."
python manage.py migrate --noinput

echo "2. Initializing demo accounts (salesmanA, salesmanB, admin, production, accountant, owner)..."
python manage.py create_demo_users

echo "3. Seeding Section 5 benchmark data (idempotent)..."
python manage.py seed_benchmark

echo "4. Seeding rich demo catalog (12 products, 17 customers, 12 suppliers)..."
python manage.py seed_demo_catalog

echo "5. Launching StockFlow server on http://0.0.0.0:8000..."
exec python manage.py runserver 0.0.0.0:8000

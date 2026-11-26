#!/usr/bin/env bash
# Exit on error
set -o errexit

echo "=== 1/5: Installing Python dependencies ==="
pip install -r requirements.txt

echo "=== 2/5: Compiling and collecting static files with WhiteNoise ==="
python manage.py collectstatic --no-input

echo "=== 3/5: Applying PostgreSQL database migrations ==="
python manage.py migrate --no-input

echo "=== 4/5: Ensuring demo users exist ==="
python manage.py create_demo_users

echo "=== 5/5: Seeding benchmark and demo catalog ==="
python manage.py seed_benchmark
python manage.py seed_demo_catalog

echo "=== StockFlow Build Completed Successfully ==="

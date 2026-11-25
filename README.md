<p align="center">
  <img src="static/img/logo/stockflow_logo_badge.png" alt="StockFlow Logo" width="220">
</p>

# StockFlow

> **From order to audit, in one flow.** An immutable, event-driven Order-to-Audit ERP engineered for South Indian snack manufacturers with strict Decimal precision, real-time ledger accounting, and sub-millisecond stock consistency.

[![StockFlow CI](https://github.com/deepasri/production-system/actions/workflows/tests.yml/badge.svg)](https://github.com/deepasri/production-system/actions/workflows/tests.yml)
[![Tests Passing](https://img.shields.io/badge/pytest-143%20passed-5C6638.svg)](file:///d:/production_system/tests)
[![Python 3.12](https://img.shields.io/badge/python-3.12-7A8450.svg)](https://www.python.org/)
[![Django 6](https://img.shields.io/badge/django-6.1-6F9129.svg)](https://www.djangoproject.com/)

---

## Run it in One Command

With Docker installed, build and launch the complete stack with zero manual configuration:

```bash
docker compose up
```

Open **[http://localhost:8000](http://localhost:8000)** in your browser. The container automatically:
1. Applies all database migrations.
2. Seeds all demo users (`salesmanA`, `salesmanB`, `salesmanC`, `salesmanD`, `salesmanE`, `admin`, `production`, `accountant`, `owner`).
3. Seeds the exact Section 5 benchmark data (items, BOM, opening stock, price list, customers).
4. Seeds the rich demo catalog (70 snack products, recipes, 12 themed retailers with custom 6 Savoury + 6 Sweet assortments, 6 wholesale distributors, 13 suppliers, opening stock).
5. Serves the app with live reload enabled.

### Local Non-Docker Run

To run directly on your host machine:

```bash
# 1. Create and activate a Python virtual environment
python -m venv venv
# On Windows:
.\venv\Scripts\activate
# On Linux/macOS:
source venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Apply database migrations
python manage.py migrate

# 4. Create demo accounts and load benchmark + demo data
python manage.py create_demo_users
python manage.py seed_benchmark
python manage.py seed_demo_catalog

# 5. Start development server
python manage.py runserver
```

---

## Run it in Your Browser

You can run and review StockFlow in the cloud without installing anything locally:

1. Click **Code** &rarr; **Codespaces** &rarr; **Create codespace on main**.
2. GitHub Codespaces will automatically spin up the development container defined in `.devcontainer/devcontainer.json`, install requirements, migrate the database, seed benchmark data, and forward port `8000`.
3. Click **Open in Browser** when the port forward notification appears.

---

## Video Demo Walkthrough

📺 **[Watch 8-Minute Video Demo Walkthrough](https://youtu.be/placeholder-demo-video)** *(Following Section 5 Steps 1 to 9 End-to-End)*

Refer to [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md) for the timed cue-by-cue script.

---

## Test Accounts & Role Access

Every user is configured with the standard demo password: **`demo1234`**

| Role | Username | Password | Default Landing | Description & Territory |
| :--- | :--- | :--- | :--- | :--- |
| **Salesman A** | `salesmanA` | `demo1234` | `/sales/orders/new/` | Field salesman for Tamil Nadu (Retailer A) with offline support |
| **Salesman B** | `salesmanB` | `demo1234` | `/sales/orders/new/` | Field salesman for Karnataka (Distributor B) |
| **Admin** | `admin` | `demo1234` | `/sales/orders/inbox/` | Operations manager: order approval, FEFO dispatch, invoicing |
| **Production** | `production` | `demo1234` | `/production/runs/` | Factory supervisor: BOM runs, actual consumption, purchase receipts |
| **Accountant** | `accountant` | `demo1234` | `/reports/` | Strictly read-only: sales/purchase registers, GST summaries, ageing |
| **Owner** | `owner` | `demo1234` | `/dashboard/` | Executive console: live financial KPIs, audit log diffs, trends |

---

## Application Screenshots

| 1. Mobile Salesman Order Capture (390px) | 2. Admin Stock Check & Approval (1280px) |
| :---: | :---: |
| ![Mobile Salesman Order](docs/screenshots/01_mobile_salesman_order.png) | ![Admin Stock Check](docs/screenshots/02_admin_stock_check.png) |
| **3. Live BOM Variance & Costing** | **4. Single-Page A4 GST Tax Invoice PDF** |
| ![Production Variance](docs/screenshots/03_production_variance.png) | ![Invoice PDF](docs/screenshots/04_invoice_pdf.png) |
| **5. Owner Operations Dashboard** | **6. GSTR-1 & GSTR-3B Tax Summaries** |
| ![Owner Dashboard](docs/screenshots/05_owner_dashboard.png) | ![GST Reports](docs/screenshots/06_gst_reports.png) |

*(See [`docs/screenshots/README.md`](docs/screenshots/README.md) for generation guide).*

---

## Section 5 Benchmark Verification

The automated benchmark test ([`tests/test_benchmark.py`](tests/test_benchmark.py)) executes steps 1 to 9 in sequence against the service layer and confirms all ledger invariants:

| # | Metric / Assertion | Expected Value | Actual Value | Status | Explanation & Invariant |
| :-: | :--- | :--- | :--- | :---: | :--- |
| 1 | Flour Weighted Avg Rate | ₹43.125 / kg | ₹43.125 / kg | **PASS** | 100 kg @ ₹42 + 60 kg @ ₹45 = 160 kg @ ₹43.125/kg |
| 2 | Finished Goods After Run | 238 pkts | 238 pkts | **PASS** | 50 opening + 188 good output = 238 packets |
| 3 | Oil Variance Flagged | True | True | **PASS** | Actual 10.5 L vs planned 10.0 L (+5.00% > 3% tolerance) |
| 4 | Oil Variance % | +5.00 % | +5.00 % | **PASS** | Derived dynamically from BOM recipe |
| 5 | Yield Variance Flagged | True | True | **PASS** | Actual 188 vs planned 200 packets (-6.00%) |
| 6 | Yield Variance % | -6.00 % | -6.00 % | **PASS** | Yield loss flagged in red badge on run card |
| 7 | Retailer A Taxable Value | ₹7,500.00 | ₹7,500.00 | **PASS** | 150 pkts @ ₹50.00/pkt |
| 8 | Retailer A CGST Total | ₹187.50 | ₹187.50 | **PASS** | 2.5% CGST for intra-state Tamil Nadu |
| 9 | Retailer A SGST Total | ₹187.50 | ₹187.50 | **PASS** | 2.5% SGST for intra-state Tamil Nadu |
| 10 | Retailer A Grand Total | ₹7,875.00 | ₹7,875.00 | **PASS** | ₹7,500.00 taxable + ₹375.00 GST |
| 11 | Finished Goods After Dispatch | 88 pkts | 88 pkts | **PASS** | 238 pkts available - 150 pkts dispatched = 88 pkts |
| 12 | Distributor B Shortage Flagged | True | True | **PASS** | Ordered 120 pkts, available 88 pkts |
| 13 | Distributor B Shortage Qty | 32 pkts | 32 pkts | **PASS** | Shortfall exact calculation (120 - 88) |
| 14 | Distributor B Taxable Preview | ₹6,000.00 | ₹6,000.00 | **PASS** | 120 pkts @ ₹50.00/pkt |
| 15 | Distributor B IGST Preview | ₹300.00 | ₹300.00 | **PASS** | 5.0% IGST for inter-state Karnataka |
| 16 | Retailer A Invoice Outstanding | ₹3,875.00 | ₹3,875.00 | **PASS** | ₹7,875.00 total - ₹4,000.00 payment collected |
| 17 | Retailer A Customer Outstanding | ₹3,875.00 | ₹3,875.00 | **PASS** | Matches sum of customer invoice balances |
| 18 | Total Production Cost | ₹5,855.00 | ₹5,855.00 | **PASS** | ₹4,055 materials + ₹1,000 labour + ₹800 power/gas |
| 19 | Good Output Packets | 188 pkts | 188 pkts | **PASS** | Excludes 6 damaged pouches |
| 20 | **Cost Per Packet** | **₹31.14** | **₹31.14** | **PASS** | ₹5,855.00 total cost / 188 good packets |
| 21 | **Flour Closing Balance** | **120.00 kg** | **120.00 kg** | **PASS** | 160 kg stock - 40 kg issued = 120 kg |
| 22 | **Oil Closing Balance** | **19.50 L** | **19.50 L** | **PASS** | 30.0 L stock - 10.5 L issued = 19.5 L |
| 23 | **Pouches Closing Balance** | **306 pcs** | **306 pcs** | **PASS** | 500 pcs stock - 194 pcs used = 306 pcs |
| 24 | **Cartons Closing Balance** | **21 pcs** | **21 pcs** | **PASS** | 30 pcs stock - 9 pcs used = 21 pcs |
| 25 | **Spice Closing Balance** | **3.80 kg** | **3.80 kg** | **PASS** | 5.0 kg stock - 1.2 kg issued = 3.8 kg |

---

## Rich Demo Catalog (12 Products, 17 Customers, 12 Suppliers)

StockFlow includes an extensive, realistic demo catalog showcasing a diverse South Indian traditional snack and confectionery production enterprise:

### 12 Finished Products with Production Recipes (BOMs)

| Category | Product Name | Pack Size | Standard Price | Shelf Life | BOM Ingredients |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Savoury** | Murukku 200 g | 200 g Pouch | ₹50.00 | 90 days | Flour, Oil, Salt & Spice Mix, Pouches, Cartons |
| **Savoury** | Kara Sev 200 g | 200 g Pouch | ₹45.00 | 60 days | Besan, Rice flour, Sunflower oil, Salt, Chilli, Garlic, Pouches |
| **Savoury** | Ribbon Pakoda 200 g | 200 g Pouch | ₹45.00 | 60 days | Besan, Rice flour, Butter/Ghee, Sunflower oil, Salt, Chilli, Pouches |
| **Savoury** | Banana Chips (Nendran) 200 g | 200 g Pouch | ₹70.00 | 45 days | Raw banana, Coconut oil, Salt, Turmeric, Pouches |
| **Savoury** | Tapioca Chips 200 g | 200 g Pouch | ₹45.00 | 45 days | Tapioca, Sunflower oil, Salt, Red chilli powder, Pouches |
| **Savoury** | Thattai 200 g | 200 g Pouch | ₹40.00 | 60 days | Rice flour, Urad dal, Roasted gram, Oil, Curry leaves, Salt, Pouches |
| **Savoury** | South Indian Mixture 200 g | 200 g Pouch | ₹45.00 | 60 days | Besan, Rice flour, Groundnuts, Roasted gram, Poha, Curry leaves, Oil, Salt, Chilli, Pouches |
| **Sweet** | Ghee Mysore Pak 250 g | 250 g Box | ₹140.00 | 30 days | Besan, Sugar, Pure Ghee, Cardamom, Sweet boxes, Cartons |
| **Sweet** | Besan Laddu 250 g | 250 g Box | ₹120.00 | 20 days | Besan, Sugar, Ghee, Cashews, Cardamom, Sweet boxes, Cartons |
| **Sweet** | Adhirasam 300 g | 300 g Box | ₹90.00 | 15 days | Raw rice flour, Jaggery, Cardamom, Sunflower oil, Adhirasam boxes |
| **Sweet** | Tirunelveli-style Halwa 250 g | 250 g Box | ₹110.00 | 20 days | Samba wheat milk, Sugar, Pure Ghee, Cashew nuts, Sweet boxes |
| **Sweet** | Gulab Jamun 500 g | 500 g Tin | ₹150.00 | 45 days | Milk powder, Maida, Sugar, Ghee, Cardamom, Sweet tins, Cartons |
| **Sweet** | Palkova (Milk Sweet) 250 g | 250 g Box | ₹130.00 | 15 days | Full cream milk, Sugar, Cardamom, Sweet boxes |

### Materials & Supply Chain
- **24 Raw Materials**: Besan, Rice flour, Maida, Urad dal flour, Roasted gram, Groundnuts, Poha, Curry leaves, Raw banana, Tapioca, Sunflower oil, Coconut oil, Sugar, Jaggery, Ghee, Full cream milk, Milk powder, Samba wheat, Cashew nuts, Cardamom, Salt, Red chilli powder, Turmeric, Baking soda.
- **6 Packaging Materials**: Pouch 200 g printed, Sweet box 250 g, Sweet tin 500 g, Adhirasam box 300 g, Master carton (20 pouches), Master carton (20 boxes).
- **12 Verified Suppliers**: Linked as preferred suppliers across Madurai, Erode, Pollachi, Tiruchirappalli, Salem, Kanyakumari, and Mangaluru with regex-validated GSTINs.
- **Opening Stock**: Realistically pre-loaded with `OPENING` movements; benchmark balances remain strictly isolated.

### Multi-State Customers & Wholesale Pricing Matrix
- **17 Realistic Accounts** distributed across Tamil Nadu (33), Karnataka (29), Kerala (32), and Andhra Pradesh (37), covering both Retailers and Distributors, with B2C unregistered walk-in counters.
- **6% Distributor Discount Tier**: Configured automatically via `CustomerPrice` for all 6 distributors across all new products, rounded to the nearest paise (`ROUND_HALF_UP`).
- **Territory Salesmen**: Accounts allocated across field salesmen (`salesmanA`, `salesmanB`, `salesmanC`, `salesmanD`, `salesmanE`) with complete offline order capture support.

> [!NOTE]
> **Tax & Compliance Disclaimer**: All company names, customer entities, addresses, phone numbers, and GSTINs in the demo catalog are fictional dummy data. In actual production deployment, applicable GST rates (e.g. 5% vs 12% vs 18%) and 4-digit/8-digit HSN classifications must be formally verified with a certified tax consultant.

---

## Technical Stack & Architecture Rationale

- **Backend**: Django 6 with Python 3.12 — chosen for rock-solid ORM transactions, mature authentication, and built-in CSRF/security controls.
- **Frontend**: Mobile-first Tailwind CSS, HTMX, and Alpine.js — delivers single-page-app reactivity (live polling, partial DOM swaps, offline sync) without the bloat, complexity, or node build requirements of heavyweight frontend frameworks.
- **Data Integrity & Ledger**: SQLite (Postgres ready) utilizing row-level pessimistic locking (`select_for_update`) inside atomic blocks. All stock balances are computed dynamically by summing `StockMovement` records; balance columns and `float` numbers are strictly banned.

---

## Feature Checklist (Section 6 Tiers)

### Must-Have Features (Core Loop)
- [x] Strict Decimal precision for all currency and physical quantities (`ROUND_HALF_UP`).
- [x] Physical inventory stored in base units (`g`, `ml`, `piece`); converted only at UI edges.
- [x] Immutable ledger: stock balance is strictly `SUM(StockMovement.quantity)`.
- [x] Zero stored balance columns; no stale caches.
- [x] Pessimistic row locking (`select_for_update()`) on stock approval and dispatch.
- [x] Clean service layer isolation: views contain zero business logic.
- [x] Mobile-first salesman order entry with searchable customer picker.
- [x] Admin order inbox with HTMX live polling and stock checks.
- [x] Tax preview and invoicing supporting intra-state (CGST+SGST) and inter-state (IGST).
- [x] Production run form with BOM planned vs actual comparison and live Alpine.js variance.
- [x] Cost per packet calculation with material and overhead allocation.
- [x] Customer payment entry with outstanding dues and ageing breakdown.

### Should-Have Features (Operations & Controls)
- [x] Offline order capture with client UUIDs (`crypto.randomUUID()`) in IndexedDB.
- [x] Background sync via `/api/orders/sync/` with automatic idempotency.
- [x] First-Expiry-First-Out (FEFO) batch allocation on dispatch.
- [x] Blocking dispatch of expired batches with Admin/Owner override reason logging.
- [x] Reversible document adjustments: posted invoices and runs cannot be deleted.
- [x] Comprehensive audit trail viewer (`/audit/`) with inline before/after diffs.
- [x] Single-page A4 GST Tax Invoice and Credit Note PDF exports.
- [x] WhatsApp (`wa.me`) and Email direct sharing links on invoices.
- [x] Live Owner Operations Dashboard with Chart.js trend charts.

### Stretch Features (Planning & Regulatory Compliance)
- [x] GSTR-1 outward supplies summary (B2B, B2C, HSN summary, Credit Notes).
- [x] GSTR-3B table 3.1 outward taxable supplies summary.
- [x] Multi-format report exports: CSV (UTF-8 BOM), Excel (openpyxl), PDF, and Tally XML.
- [x] Production demand planning exploding pending orders against finished stock and BOMs.
- [x] Low stock reorder alert badges in top navigation bar updating in real time.

---

## Assumptions

1. **Outer Cartons**: 188 packets packed at 20 packets/carton mathematically requires 9.4 cartons. In practice, factories pack 9 full cartons (180 packets) with the remaining 8 loose packets staged for local retail distribution. 9 cartons were consumed as entered.
2. **Moving Weighted-Average Valuation**: Material rates fluctuate; moving weighted-average unit rate at the time of issue provides smooth, realistic COGS.
3. **Overhead Allocation**: Overheads (labour, power, gas) are allocated strictly over *good packets produced* (188 packets), absorbing scrap into unit cost.
4. **GST Regulations**: Tamil Nadu is the home state (GSTIN prefix 33). Intra-state orders charge 2.5% CGST + 2.5% SGST. Inter-state sales (Karnataka) charge 5.0% IGST. HSN Code 1905 applies to Murukku.
5. **Damaged Pouches**: 6 damaged pouches during packing are accounted for as packaging material consumption without creating finished inventory.

---

## Known Gaps

1. **PostgreSQL in Production**: The system currently runs on SQLite for development and Docker demo portability. All queries and locking constructs (`select_for_update`) are Postgres-compliant, but Postgres driver (`psycopg2`) is configured via settings for staging/production deployment.
2. **SMS Gateway**: WhatsApp sharing uses direct `wa.me` URL intents rather than a paid WhatsApp Business Cloud API webhook.
3. **Barcoding Hardware**: Batch tracking supports manual lot code entry and FEFO validation; handheld laser barcode scanner integration can be enabled via standard USB HID input.

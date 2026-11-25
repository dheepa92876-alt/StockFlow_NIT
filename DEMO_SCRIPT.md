# StockFlow — 8-Minute Video Demo Script

**Theme**: From Order to Audit, in One Flow  
**Total Duration**: 08:00 Minutes  
**Target Flow**: Section 5 Steps 1 through 9 End-to-End Walkthrough  
**Hardware Views**: Mobile Screen (390px viewport) & Desktop Administrator Console (1280px)

---

### Timeline Overview
- **00:00 - 00:45**: Introduction & Architecture Philosophy
- **00:45 - 01:45**: Step 1 — Purchase Receipt (Flour 60 kg @ ₹45/kg) & Weighted Average Costing
- **01:45 - 03:00**: Steps 2 & 3 — Production Run, Live BOM Variance & Unit Costing (PR-001)
- **03:00 - 04:30**: Step 4 — Mobile Salesman Order Creation & Offline Sync Demo
- **04:30 - 05:45**: Steps 5 & 6 — Admin Order Inbox, Stock Check, Approval, GST Invoice & PDF Generation
- **05:45 - 06:45**: Step 7 — FEFO Dispatch & Distributor B Shortage Handling
- **06:45 - 07:30**: Step 8 — Payment Collection & Outstanding Ledger Update
- **07:30 - 08:00**: Step 9 — Owner Dashboard, Audit Viewer & Closing Reconciliation Invariants

---

### Detailed Script & Visual Cues

#### 00:00 - 00:45 | Introduction & Stack
- **Visual**: StockFlow Login Screen (`/login/`) centered on vanilla background with the tagline *"From order to audit, in one flow."*
- **Spoken**:
  > *"Welcome to StockFlow — an event-driven, immutable Order-to-Audit system built for South Indian snack manufacturers. StockFlow enforces two cardinal rules: all money and quantities are strict Python Decimals, and stock is never stored as a mutable balance number. Every stock balance is derived dynamically in real time from an append-only ledger of StockMovements. Today, we'll demonstrate the entire factory lifecycle following Section 5 benchmark steps 1 to 9."*

---

#### 00:45 - 01:45 | Step 1: Purchase Receipt & Weighted-Average Rate
- **Role**: `production` / `admin`
- **Visual**: Navigate to **Receipts (Purchases)** &rarr; Click **New Purchase Receipt**.
- **Action**:
  - Supplier: Select **Trichy Flour Mills**.
  - Supplier Invoice: Enter `PO-BENCH-001`.
  - Item: Select **Flour**, Quantity: `60 kg`, Rate: `₹45.00/kg`, GST: `5%`.
  - Click **Save & Post Receipt**.
- **Numbers to Point Out on Screen**:
  - Prior Opening Flour: `100 kg @ ₹42.00/kg = ₹4,200.00`.
  - New Receipt: `60 kg @ ₹45.00/kg = ₹2,700.00`.
  - Total Flour in Stock: `160 kg`.
  - **Moving Weighted-Average Rate**: `₹43.125 / kg` (or `₹0.043125 / g` in base units).
- **Spoken**:
  > *"Notice how the ledger updates instantly. With 100 kg opening at ₹42 and 60 kg purchased at ₹45, our moving weighted-average flour rate is exactly ₹43.125 per kg."*

---

#### 01:45 - 03:00 | Steps 2 & 3: Production Run, BOM Variance & Costing
- **Role**: `production`
- **Visual**: Navigate to **Production Runs** &rarr; **New Production Run**.
- **Action**:
  - Product: **Murukku 200 g**, Batch Count: `1` (Planned output: `200 packets`).
  - Actual Raw Material Consumption:
    - Flour: `40 kg` (Planned: 40 kg &rarr; Variance: `0.00%`, badge olive OK).
    - Oil: `10.5 L` (Planned: 10 L &rarr; Variance: `+5.00%`, badge **RED** beyond 3% tolerance).
    - Spice mix: `1.2 kg` (Planned: 1.2 kg &rarr; Variance: `0.00%`, badge olive OK).
  - Packaging Consumption:
    - Pouches used: `194` (188 good packets + 6 damaged pouches).
    - Cartons used: `9 cartons` (188 packets / 20 = 9.4; 9 full cartons entered).
  - Overheads: Labour: `₹1,000.00`, Power/Gas: `₹800.00`.
  - Actual Good Output: `188 packets`.
  - Click **Save & Post Production Run**.
- **Numbers to Point Out on Screen**:
  - Yield Variance: `188 vs 200 = -6.00%` (prominently flagged in Red).
  - Oil Variance: `+5.00%` (flagged in Red).
  - Material Cost: `₹4,055.00`.
  - Overhead Cost: `₹1,800.00` (`₹1,000` labour + `₹800` gas).
  - Total Production Cost: `₹5,855.00`.
  - **Unit Cost per Packet**: `₹5,855.00 / 188 = ₹31.14` (in JetBrains Mono).
  - Finished Goods Stock: `50 opening + 188 = 238 packets`.
- **Spoken**:
  > *"As the supervisor enters data, Alpine.js flags the 5% oil spike and the -6% yield drop in real time. Total cost of ₹5,855 allocated strictly over the 188 good packets yields an exact unit cost of ₹31.14 per packet."*

---

#### 03:00 - 04:30 | Step 4: Mobile Salesman View & Offline Order Capture
- **Role**: `salesmanA`
- **Visual**: Switch to Mobile Viewport (390px). Navigate to **New Sales Order**.
- **Action**:
  - Show customer picker filtered strictly to Salesman's territory accounts (with instant search by name, city, GSTIN).
  - Showcase Category Filtering: Click **Savoury** and **Sweets** filter chips to instantly filter the 12 snack & confectionery catalog items in real-time.
  - Search box: Type "chips" to filter Banana Chips and Tapioca Chips with pack sizes ("200 g Packet", "250 g Box").
  - Add product: **Murukku 200 g** @ `₹50.00`.
  - Stepper: Increase quantity to `150 packets`.
  - Running Total in sticky bar: `₹7,500.00`.
  - **Offline Demonstration**:
    - Disconnect network in browser DevTools.
    - Status pill turns amber: `Offline`.
    - Click **Submit Order** &rarr; Captured into client IndexedDB with `crypto.randomUUID()`.
    - Header shows amber badge: `1 pending sync`.
    - Reconnect network &rarr; Status pill turns to `Online`.
    - Click **Sync now** &rarr; Order syncs to `/api/orders/sync/` idempotently without duplicates.
    - Status badge updates to `Submitted`.
- **Spoken**:
  > *"Salesmen in the field often experience spotty connectivity. StockFlow caches product catalog and prices in IndexedDB, queues orders offline with unique client UUIDs, and syncs automatically when connection restores."*

---

#### 04:30 - 05:45 | Steps 5 & 6: Order Inbox, Stock Check, Approval & Invoice PDF
- **Role**: `admin`
- **Visual**: Switch to Desktop Console (1280px). Open **Order Inbox**.
- **Action**:
  - Live HTMX polling refreshes the waiting order `SO-0001` from Retailer A.
  - Open Order Detail:
    - Stock Check Panel: Ordered `150 pkts`, Available `238 pkts` &rarr; Banner shows olive **Stock OK**.
    - Tax Preview: Intra-state Tamil Nadu &rarr; CGST 2.5% (`₹187.50`), SGST 2.5% (`₹187.50`).
  - Click **Approve Order**.
  - Click **Create Invoice** &rarr; Generated Invoice `TN-2026-0001`.
  - Click **Download PDF**:
    - Show single-page A4 layout in matcha-dark header `#5C6638`.
    - Point out GSTIN, bank details, tax breakdown, and footer *"Generated by StockFlow"*.
  - Show WhatsApp (`wa.me`) and Email direct share buttons.
- **Numbers to Point Out on Screen**:
  - Taxable Value: `₹7,500.00`.
  - CGST: `₹187.50`, SGST: `₹187.50`.
  - **Grand Total**: `₹7,875.00`.

---

#### 05:45 - 06:45 | Step 7: FEFO Dispatch & Distributor B Shortage Handling
- **Role**: `admin`
- **Visual**: Open Invoice `TN-2026-0001` &rarr; Click **Record Dispatch**.
- **Action**:
  - Allocate batch using First-Expiry-First-Out (FEFO).
  - Post Dispatch &rarr; Finished stock decreases: `238 - 150 = 88 packets`.
  - Now show **Distributor B Order** (Salesman B, Karnataka):
    - Ordered: `120 packets`.
    - Available Stock: `88 packets`.
    - Stock Check: Shortage flagged in Red: **Short by 32 packets**.
    - Tax Preview: Inter-state (Karnataka) &rarr; IGST 5% (`₹300.00`), CGST `₹0.00`, SGST `₹0.00`.
    - Click **Approve Available Quantity (88 pkts)**.
- **Spoken**:
  > *"Notice how StockFlow prevents phantom inventory. Distributor B's order is approved strictly for the 88 available packets, leaving 0 finished packets without going negative."*

---

#### 06:45 - 07:30 | Step 8: Payment Collection & Customer Ledger
- **Role**: `admin` / `accountant`
- **Visual**: Open Invoice `TN-2026-0001` &rarr; Click **Record Payment**.
- **Action**:
  - Total Invoice Amount: `₹7,875.00`.
  - Enter Payment Received: `₹4,000.00` via NEFT/UPI.
  - Submit Payment.
- **Numbers to Point Out on Screen**:
  - Invoice Outstanding: `₹7,875.00 - ₹4,000.00 = ₹3,875.00`.
  - Retailer A Total Outstanding: `₹3,875.00`.
  - Ageing Bucket: `0-30 Days: ₹3,875.00`.

---

#### 07:30 - 08:00 | Step 9: Owner Dashboard & Final Invariant Check
- **Role**: `owner`
- **Visual**: Navigate to **Operations Dashboard** (`/dashboard/`).
- **Action**:
  - Point to live KPI cards, sales trend chart in `#4D6A42`, and cost vs selling price stacked bars.
  - Review Audit Trail Viewer (`/audit/`) showing full history of actions.
  - Display the final benchmark inventory balances:
    - Flour: `120.00 kg`
    - Cooking Oil: `19.50 L`
    - Pouches: `306 pcs`
    - Cartons: `21 pcs`
    - Finished Goods: `238 pkts` then `88 pkts`
    - Invoice Total: `₹7,875.00`
    - Outstanding: `₹3,875.00`
    - Unit Cost per Packet: `₹31.14`
- **Spoken**:
  > *"Every calculation across StockFlow is 100% deterministic, provable by automated tests, and reconciles back to the underlying immutable ledger. Thank you."*

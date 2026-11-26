# StockFlow — Architecture & Design Note

**StockFlow** is an immutable, event-driven Order-to-Audit ERP engineered specifically for South Indian snack manufacturers. It enforces strict mathematical determinism, real-time ledger accounting, and sub-millisecond stock consistency across the entire supply chain.

---

## 1. Data Model (Entity-Relationship Diagram)

```mermaid
erDiagram
    COMPANY_SETTINGS ||--o{ CUSTOMER : manages
    USER ||--o{ ORDER : creates_as_salesman
    CUSTOMER ||--o{ ORDER : places
    ORDER ||--|{ ORDER_LINE : contains
    ORDER ||--o| INVOICE : generates
    INVOICE ||--|{ INVOICE_LINE : contains
    INVOICE ||--o| DISPATCH : fulfills
    DISPATCH ||--|{ DISPATCH_LINE : records
    INVOICE ||--o{ PAYMENT : collects
    INVOICE ||--o{ CREDIT_NOTE : adjusts
    
    ITEM ||--o{ STOCK_MOVEMENT : tracks_ledger
    ITEM ||--o{ BOM : defines_recipe
    BOM ||--|{ BOM_LINE : requires
    ITEM ||--o{ BOM_PRODUCT_LINK : links_pack_sizes
    
    BOM ||--o{ PRODUCTION_RUN : executes
    PRODUCTION_RUN ||--|{ PRODUCTION_RUN_LINE : records_consumption
    
    USER ||--o{ AUDIT_LOG : audits
```

---

## 2. Stock and BOM Consumption Computation from Ledger

- **Strict Ledger Invariant (Rule 3 & 4)**: Physical inventory is never stored as a mutable balance column. Any query for item inventory calls `inventory.services.get_balance(item)`:
  $$\text{Stock Balance} = \sum \text{StockMovement.quantity}$$
  Positive movements represent additions (`PURCHASE`, `PRODUCTION_RECEIPT`, `OPENING`, `CREDIT_NOTE_RETURN`), while negative movements represent withdrawals (`PRODUCTION_ISSUE`, `DISPATCH`, `DAMAGED_SCRAP`).
- **BOM Explosion & Material Consumption**:
  During a production run of $B$ batches, standard recipe requirements are derived from `BOMLine.qty_per_batch`. Supervisors enter actual quantities consumed, which are immediately posted as individual negative `StockMovement` rows tagged with source document type `PRODUCTION_RUN`.

---

## 3. Unit Conversion Architecture

- **Base Unit Storage (Rule 2)**: All inventory quantities are stored exclusively in canonical base units:
  - **Mass**: Grams (`g`)
  - **Volume**: Millilitres (`ml`)
  - **Count**: Pieces / Packets (`piece`, `packet`)
- **Edge Conversion**: Conversions occur exclusively at input forms and reporting outputs using `core.services.units.convert(qty, from_unit, to_unit, item)`:
  - $1\text{ kg} = 1,000\text{ g}$
  - $1\text{ L} = 1,000\text{ ml}$
  - $1\text{ carton} = 20\text{ packets}$ (or `item.packets_per_carton`)

---

## 4. Variance Detection Logic

- **BOM Recipe Tolerance**:
  Each BOM defines an allowable variance threshold (default $\pm 3.00\%$).
- **Percentage Variance Formula**:
  $$\text{Variance \%} = \left( \frac{\text{Actual Qty} - \text{Planned Qty}}{\text{Planned Qty}} \right) \times 100$$
- **Yield Variance**:
  $$\text{Yield Variance \%} = \left( \frac{\text{Good Output Packets} - \text{Planned Expected Packets}}{\text{Planned Expected Packets}} \right) \times 100$$
  If $|\text{Variance \%}| > \text{tolerance}$, the system automatically flags the line and run, highlighting the variance badge in danger red (`#FEE2E2` / `#7F1D1D`) on supervisor forms, management reports, and the Owner Dashboard.

---

## 5. Costing Methodology: Weighted-Average Inventory & Overhead Allocation

- **Moving Weighted-Average Material Valuation**:
  Raw material issue cost is evaluated using moving weighted-average unit rate at the exact moment of issue:
  $$\text{Weighted Rate} = \frac{\sum (\text{Receipt Quantity} \times \text{Receipt Rate})}{\sum \text{Receipt Quantity}}$$
  *Justification*: In snack food production, agricultural commodities (flour, edible oils, spices) exhibit volatile market pricing. FIFO introduces arbitrary batch spikes, whereas weighted-average ensures smooth, realistic cost-of-goods-sold (COGS) reflecting actual factory acquisition costs.
- **Per-Good-Packet Overhead Allocation**:
  Total production cost is computed as:
  $$\text{Total Cost} = \text{Material Cost} + \text{Labour Cost} + \text{Power/Gas Overheads}$$
  $$\text{Unit Cost per Packet} = \frac{\text{Total Cost}}{\text{Good Packets Output}}$$
  *Justification*: Overhead cannot be capitalized into scrap or damaged pouches. Allocating total overhead exclusively over sellable *good packets* absorbs line losses into unit cost, providing true margin visibility when pricing wholesale distributors and retail customers.

---

## 6. Concurrency & Audit Architecture

- **Pessimistic Row-Locking (Rule 5)**:
  Every critical stock allocation (Order Approval, Dispatch FEFO batch assignment, Production run posting) runs inside a database transaction (`transaction.atomic()`) with `select_for_update()` applied to the affected `Item` and `StockMovement` records. This eliminates race conditions where two simultaneous salesmen or admins claim the same physical inventory.
- **Append-Only Immutability (Rule 7 & 8)**:
  Posted invoices, production runs, and purchases cannot be updated or deleted. Corrections are handled strictly through reversing ledger movements and GST credit notes. Every state transition and modification writes a timestamped record with user ID and before/after state diff to `AuditLog`.

---

## 7. Multi-Pack Size Architecture (Reusing One BOM)

A single master recipe (e.g. standard Murukku mix batch yielding 200 kg of fried dough) can support multiple packaging SKUs (e.g., 200 g pouch, 500 g pouch, 1 kg tin) through the `BOMProductLink` relation:
- The base `BOM` defines raw ingredient consumption per batch (e.g. 40 kg flour, 10 L oil).
- `BOMProductLink` links distinct finished SKUs to the BOM, specifying the packaging materials (200 g pouch vs 500 g pouch) and expected unit yield ($200\text{ kg} / 0.2\text{ kg} = 1,000\text{ pkts}$ vs $200\text{ kg} / 0.5\text{ kg} = 400\text{ pkts}$).
- This prevents recipe duplication across packaging variations while keeping inventory accounting 100% deterministic.

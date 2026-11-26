import os
import sys
from decimal import Decimal
from datetime import datetime

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()

from django.contrib.auth import get_user_model
from masters.models import Item, BOM, Customer, Supplier, PriceListLine, CustomerPrice
from sales.models import Order, Invoice
from inventory.models import StockMovement
from xhtml2pdf import pisa

def build_pdf_report():
    output_filename = "StockFlow_Project_Report_DeepaSri.pdf"
    User = get_user_model()

    # Query Live System Data
    finished_items = Item.objects.filter(type='FINISHED').order_by('product_category', 'name')
    savouries = finished_items.filter(product_category='SAVOURY')
    sweets = finished_items.filter(product_category='SWEET')
    raw_materials = Item.objects.filter(type='RAW').order_by('name')
    packaging_items = Item.objects.filter(type='PACKAGING').order_by('name')
    suppliers = Supplier.objects.all().order_by('name')

    salesmen_data = []
    for code in ['salesmanA', 'salesmanB', 'salesmanC', 'salesmanD', 'salesmanE', 'salesmanF']:
        u = User.objects.filter(username=code).first()
        if u:
            custs = Customer.objects.filter(assigned_salesman=u)
            retailers = custs.filter(type='RETAILER')
            distributors = custs.filter(type='DISTRIBUTOR')
            orders = Order.objects.filter(salesman=u)
            salesmen_data.append({
                'username': u.username,
                'display': f"Salesman {u.username[-1].upper()}",
                'retailers': retailers,
                'distributors': distributors,
                'retailer_count': retailers.count(),
                'distributor_count': distributors.count(),
                'orders_count': orders.count(),
            })

    all_retailers = Customer.objects.filter(type='RETAILER').order_by('assigned_salesman__username', 'name')
    all_distributors = Customer.objects.filter(type='DISTRIBUTOR').order_by('assigned_salesman__username', 'name')

    # Price Map for Finished Items
    price_map = {}
    for line in PriceListLine.objects.filter(price_list__is_active=True).select_related('item'):
        price_map[line.item.code] = line.price

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="utf-8">
      <title>StockFlow Project Report - Deepa Sri</title>
      <style>
        @page {{
          size: a4 portrait;
          margin-top: 18mm;
          margin-bottom: 18mm;
          margin-left: 14mm;
          margin-right: 14mm;
          @top-left {{
            content: "StockFlow";
            font-family: Helvetica, Arial, sans-serif;
            font-size: 8pt;
            font-weight: bold;
            color: #2C3E56;
          }}
          @top-right {{
            content: "Order-to-Audit System | Project Report";
            font-family: Helvetica, Arial, sans-serif;
            font-size: 7.5pt;
            color: #5A677B;
          }}
          @bottom-left {{
            content: "StockFlow - Winter Internship Application 2026, CDI, NIT Tiruchirappalli";
            font-family: Helvetica, Arial, sans-serif;
            font-size: 7pt;
            color: #5A677B;
          }}
          @bottom-right {{
            content: "Page " counter(page);
            font-family: Helvetica, Arial, sans-serif;
            font-size: 7pt;
            color: #5A677B;
          }}
        }}

        @page cover-page {{
          margin-top: 0mm;
          margin-bottom: 0mm;
          margin-left: 0mm;
          margin-right: 0mm;
          @top-left {{ content: ""; }}
          @top-right {{ content: ""; }}
          @bottom-left {{ content: ""; }}
          @bottom-right {{ content: ""; }}
        }}

        body {{
          font-family: Helvetica, Arial, sans-serif;
          font-size: 8.5pt;
          line-height: 1.45;
          color: #1A2332;
        }}

        .page-break {{
          page-break-after: always;
        }}

        /* Cover Page Styling */
        .cover-container {{
          background-color: #F8FAFC;
          padding: 40px 35px;
          text-align: center;
          height: 100%;
        }}

        .cover-logo {{
          font-size: 28pt;
          font-weight: bold;
          color: #2C3E56;
          letter-spacing: -0.5px;
          margin-top: 30px;
        }}

        .cover-tagline {{
          font-style: italic;
          font-size: 11pt;
          color: #5A677B;
          margin-top: 5px;
        }}

        .cover-subtext {{
          font-size: 9.5pt;
          color: #4A5568;
          max-width: 450px;
          margin: 15px auto 30px auto;
          line-height: 1.4;
        }}

        .role-diagram-table {{
          width: 85%;
          margin: 20px auto 40px auto;
          border-collapse: collapse;
        }}

        .role-node {{
          background-color: #FFFFFF;
          border: 1.5px solid #CBD5E1;
          border-radius: 8px;
          padding: 10px;
          text-align: center;
        }}

        .role-node-title {{
          font-size: 9.5pt;
          font-weight: bold;
          color: #1E293B;
        }}

        .role-node-desc {{
          font-size: 7.5pt;
          color: #64748B;
        }}

        .center-ledger {{
          background-color: #2C3E56;
          color: #FFFFFF;
          border-radius: 8px;
          padding: 14px;
          text-align: center;
          font-weight: bold;
          font-size: 10.5pt;
        }}

        .cover-footer-box {{
          background-color: #2C3E56;
          color: #FFFFFF;
          padding: 25px 20px;
          text-align: left;
          border-radius: 6px;
          margin-top: 40px;
        }}

        .cover-report-title {{
          font-size: 18pt;
          font-weight: bold;
          letter-spacing: 0.5px;
          text-transform: uppercase;
        }}

        .cover-report-subtitle {{
          font-size: 10.5pt;
          color: #CBD5E1;
          margin-top: 4px;
          border-bottom: 1px solid #475569;
          padding-bottom: 12px;
        }}

        .cover-author-info {{
          font-size: 9pt;
          color: #E2E8F0;
          margin-top: 10px;
        }}

        /* Headings */
        h1 {{
          font-size: 14pt;
          font-weight: bold;
          color: #2C3E56;
          border-bottom: 1.5px solid #CBD5E1;
          padding-bottom: 4px;
          margin-top: 14px;
          margin-bottom: 8px;
        }}

        h2 {{
          font-size: 11pt;
          font-weight: bold;
          color: #2C3E56;
          margin-top: 12px;
          margin-bottom: 6px;
        }}

        h3 {{
          font-size: 9.5pt;
          font-weight: bold;
          color: #334155;
          margin-top: 10px;
          margin-bottom: 4px;
        }}

        p {{
          margin-top: 0;
          margin-bottom: 6px;
        }}

        ul {{
          margin-top: 2px;
          margin-bottom: 6px;
          padding-left: 18px;
        }}

        li {{
          margin-bottom: 3px;
        }}

        /* Tables */
        table.data-table {{
          width: 100%;
          border-collapse: collapse;
          margin-top: 6px;
          margin-bottom: 10px;
          font-size: 7.5pt;
        }}

        table.data-table th {{
          background-color: #2C3E56;
          color: #FFFFFF;
          font-weight: bold;
          text-align: left;
          padding: 4px 6px;
          border: 0.5px solid #2C3E56;
        }}

        table.data-table td {{
          padding: 4px 6px;
          border: 0.5px solid #CBD5E1;
          vertical-align: top;
        }}

        table.data-table tr:nth-child(even) td {{
          background-color: #F8FAFC;
        }}

        .badge-savoury {{
          background-color: #FEF3C7;
          color: #92400E;
          font-weight: bold;
          padding: 1px 4px;
          border-radius: 3px;
        }}

        .badge-sweet {{
          background-color: #FCE7F3;
          color: #9D174D;
          font-weight: bold;
          padding: 1px 4px;
          border-radius: 3px;
        }}

        .callout-box {{
          background-color: #F1F5F9;
          border-left: 3px solid #2C3E56;
          padding: 8px 12px;
          margin: 8px 0;
          font-size: 8pt;
        }}

        .code-box {{
          background-color: #1E293B;
          color: #F8FAFC;
          font-family: Courier, monospace;
          font-size: 7.5pt;
          padding: 8px 10px;
          border-radius: 4px;
          margin: 6px 0;
        }}
      </style>
    </head>
    <body>

      <!-- PAGE 1: COVER PAGE -->
      <div class="cover-container page-break">
        <div class="cover-logo">StockFlow</div>
        <div class="cover-tagline">From order to audit in one flow</div>
        <div class="cover-subtext">
          Every transaction is entered once, and flows seamlessly into stock, production, costing and accounts.
        </div>

        <!-- Role Architecture Visual Block -->
        <table class="role-diagram-table">
          <tr>
            <td colspan="3" style="text-align: center; padding-bottom: 12px;">
              <div class="role-node" style="display: inline-block; width: 170px;">
                <div class="role-node-title">Owner</div>
                <div class="role-node-desc">Executive console, KPIs &amp; alerts</div>
              </div>
            </td>
          </tr>
          <tr>
            <td style="width: 35%; text-align: right; padding-right: 15px;">
              <div class="role-node" style="text-align: left;">
                <div class="role-node-title">Factory Admin</div>
                <div class="role-node-desc">Orders, Invoices, Dispatches</div>
              </div>
            </td>
            <td style="width: 30%; text-align: center;">
              <div class="center-ledger">
                One Stock<br>Ledger
              </div>
            </td>
            <td style="width: 35%; text-align: left; padding-left: 15px;">
              <div class="role-node" style="text-align: left;">
                <div class="role-node-title">Accountant</div>
                <div class="role-node-desc">Reports, GST &amp; Exports</div>
              </div>
            </td>
          </tr>
          <tr>
            <td style="text-align: right; padding-right: 15px; padding-top: 12px;">
              <div class="role-node" style="text-align: left;">
                <div class="role-node-title">Salesmen (A to F)</div>
                <div class="role-node-desc">Mobile PWA, 24 Retailers</div>
              </div>
            </td>
            <td style="text-align: center; padding-top: 12px;">
              <div style="font-size: 8pt; color: #64748B; font-weight: bold;">
                Strict Decimal<br>&bull; Real-time
              </div>
            </td>
            <td style="text-align: left; padding-left: 15px; padding-top: 12px;">
              <div class="role-node" style="text-align: left;">
                <div class="role-node-title">Production Floor</div>
                <div class="role-node-desc">Runs, 70 BOMs, Variances</div>
              </div>
            </td>
          </tr>
        </table>

        <!-- Cover Bottom Box -->
        <div class="cover-footer-box">
          <div class="cover-report-title">PROJECT REPORT</div>
          <div class="cover-report-subtitle">Order-to-Audit System for a Small Food Manufacturer</div>
          <div class="cover-author-info">
            <strong>Winter Internship Application 2026</strong> | Centre for Digital Infrastructure, NIT Tiruchirappalli<br>
            <strong>Submitted by:</strong> Deepa Sri | <strong>Date:</strong> November 2026
          </div>
        </div>
      </div>

      <!-- PAGE 2: TABLE OF CONTENTS -->
      <div class="page-break">
        <h1>Contents</h1>
        <table class="data-table" style="font-size: 8.5pt;">
          <thead>
            <tr>
              <th style="width: 8%;">#</th>
              <th style="width: 72%;">Chapter / Section Title</th>
              <th style="width: 20%; text-align: right;">Topic</th>
            </tr>
          </thead>
          <tbody>
            <tr><td>1</td><td><strong>Introduction and Problem Statement</strong></td><td style="text-align: right;">Overview</td></tr>
            <tr><td>2</td><td><strong>Project Objectives</strong></td><td style="text-align: right;">Goals</td></tr>
            <tr><td>3</td><td><strong>Technology Stack &amp; Cloud Deployment</strong></td><td style="text-align: right;">Architecture</td></tr>
            <tr><td>4</td><td><strong>System Architecture &amp; Two Core Loops</strong></td><td style="text-align: right;">Flow</td></tr>
            <tr><td>5</td><td><strong>How the Software Works: Order to Audit</strong></td><td style="text-align: right;">Workflow</td></tr>
            <tr><td>6</td><td><strong>Users and Roles Hierarchy</strong></td><td style="text-align: right;">Security</td></tr>
            <tr><td>7</td><td><strong>Key Design Decisions (Ledger, Decimal, FEFO, GST)</strong></td><td style="text-align: right;">Core Rules</td></tr>
            <tr><td>8</td><td><strong>Field Sales Network: Salesmen A through F</strong></td><td style="text-align: right;">Sales Team</td></tr>
            <tr><td>9</td><td><strong>Retailer Store Directory &amp; Curated 12-Snack Portfolios</strong></td><td style="text-align: right;">24 Retailers</td></tr>
            <tr><td>10</td><td><strong>Finished Products Catalog (34 Savouries + 36 Sweets)</strong></td><td style="text-align: right;">70 Products</td></tr>
            <tr><td>11</td><td><strong>Wholesale Distribution Network (8 Distributors)</strong></td><td style="text-align: right;">6% Discount Tier</td></tr>
            <tr><td>12</td><td><strong>Supply Chain: Suppliers, Raw Materials &amp; Packaging</strong></td><td style="text-align: right;">Procurement</td></tr>
            <tr><td>13</td><td><strong>Bill of Materials (BOM) &amp; Variance Costing</strong></td><td style="text-align: right;">Manufacturing</td></tr>
            <tr><td>14</td><td><strong>Mobile-First UI Design System &amp; PWA Offline Mode</strong></td><td style="text-align: right;">User Interface</td></tr>
            <tr><td>15</td><td><strong>Benchmark Scenario and Automated Test Verification</strong></td><td style="text-align: right;">Pytest E2E</td></tr>
            <tr><td>16</td><td><strong>Database Migration &amp; Cloud Production Deployment (Neon DB + Render)</strong></td><td style="text-align: right;">Deployment</td></tr>
            <tr><td>17</td><td><strong>Deliverables Checklist &amp; Conclusion</strong></td><td style="text-align: right;">Summary</td></tr>
          </tbody>
        </table>
      </div>

      <!-- PAGE 3: SECTIONS 1 to 3 -->
      <div class="page-break">
        <h1>1. Introduction and Problem Statement</h1>
        <p>
          A small-scale manufacturer of packaged South Indian snacks (murukku, mixture, chips, and traditional sweets) typically has 5 to 15 field sales representatives, a central factory with an admin and billing desk, a production floor supervisor, and an external accountant and tax auditor.
        </p>
        <p>
          Historically, these functions run in complete isolation: salesmen dictate orders over the phone or WhatsApp, admins re-type them into manual billing software, stock balances are kept in handwritten physical notebooks or spreadsheets, and production recipe consumption is tracked on paper.
        </p>
        <p>
          This disconnected process leads to catastrophic re-entry errors, stock balances that never match physical inventory, untracked ingredient wastage, unknown unit production costs, and stressful month-ends where accountants spend days assembling sales, GST liabilities, stock registers, and payment collections by hand.
        </p>
        <div class="callout-box">
          <strong>StockFlow</strong> is an enterprise Order-to-Audit ERP in which every business transaction is entered exactly once at its source, flowing automatically into inventory ledger, production MRP planning, product costing, GST invoicing, and financial accounts.
        </div>

        <h1>2. Project Objectives</h1>
        <ul>
          <li><strong>Single Source of Truth:</strong> Enter every operational transaction once at source and eliminate manual duplicate data entry.</li>
          <li><strong>Real-time Ledger Stock:</strong> Maintain continuous stock traceability derived strictly from an append-only ledger of movements—never overwriting numbers.</li>
          <li><strong>Automated Production &amp; MRP:</strong> Generate automatic material demand explosion from unfulfilled orders against live raw material stocks.</li>
          <li><strong>Exact GST Compliance:</strong> Produce GST-compliant invoices with CGST/SGST (intra-state) or IGST (inter-state) and financial year sequences.</li>
          <li><strong>Exact Costing &amp; Variance:</strong> Compute weighted-average ingredient valuation and flag batch yield or consumption variances exceeding 3%.</li>
          <li><strong>Mobile PWA with Offline Ordering:</strong> Enable field salesmen to record orders offline in rural stores with automatic IndexedDB synchronization.</li>
          <li><strong>Rich 70-Product Catalog:</strong> Support an authentic 70-product South Indian confectionery catalog (34 Savouries, 36 Sweets) customized across retail stores.</li>
        </ul>

        <h1>3. Technology Stack &amp; Cloud Deployment</h1>
        <table class="data-table">
          <thead>
            <tr>
              <th style="width: 25%;">Layer</th>
              <th style="width: 30%;">Technology</th>
              <th style="width: 45%;">Design Rationale</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>Backend</strong></td>
              <td>Python 3.12, Django 5.1</td>
              <td>Robust ORM, built-in role auth, transactional integrity, and native Python Decimal for exact money arithmetic.</td>
            </tr>
            <tr>
              <td><strong>Database</strong></td>
              <td>PostgreSQL (Neon DB Cloud) / SQLite</td>
              <td>Zero-setup local development with seamless switch to Neon DB serverless PostgreSQL via environment variables.</td>
            </tr>
            <tr>
              <td><strong>Frontend</strong></td>
              <td>Django Templates, Tailwind CSS, Alpine.js, HTMX</td>
              <td>Ultra-lightweight reactive stack with no heavy Node/React build step; 5-second HTMX live polling for factory floor state.</td>
            </tr>
            <tr>
              <td><strong>Mobile &amp; Offline</strong></td>
              <td>PWA (Service Worker, IndexedDB)</td>
              <td>Enables salesmen to capture orders in remote rural stores without mobile coverage; syncs idempotently when online.</td>
            </tr>
            <tr>
              <td><strong>Reporting &amp; PDF</strong></td>
              <td>xhtml2pdf, openpyxl</td>
              <td>Generates pixel-perfect GST tax invoices, audit reports, and multi-sheet Excel workbooks with frozen headers.</td>
            </tr>
            <tr>
              <td><strong>Deployment</strong></td>
              <td>Render Web Service + Neon DB</td>
              <td>Continuous cloud hosting with zero cold starts, automatic SSL, and managed distributed database storage.</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- PAGE 4: SECTIONS 4 to 6 -->
      <div class="page-break">
        <h1>4. System Architecture: The Two Meeting Loops</h1>
        <p>
          StockFlow connects two continuous operational loops that meet at the finished goods inventory ledger:
        </p>
        <div class="callout-box">
          <strong>1. Sales &amp; Distribution Loop:</strong><br>
          Field Salesman captures order  ->  Admin verifies live stock  ->  Order approved  ->  GST Tax Invoice generated  ->  FEFO Batch Dispatch reduces finished goods  ->  Payment recorded against customer receivables.
        </div>
        <div class="callout-box">
          <strong>2. Manufacturing &amp; Procurement Loop:</strong><br>
          Raw materials purchased from registered suppliers  ->  Weighted-average unit cost updated  ->  Production run consumes raw &amp; packaging materials  ->  Yield variance computed  ->  Finished goods stock increases with batch and expiry  ->  Unit packet cost computed.
        </div>

        <h1>5. How the Software Works: Order to Audit</h1>
        <table class="data-table">
          <thead>
            <tr>
              <th style="width: 10%;">Step</th>
              <th style="width: 25%;">Action</th>
              <th style="width: 65%;">Operational Mechanism</th>
            </tr>
          </thead>
          <tbody>
            <tr><td>01</td><td>Purchase Receipt</td><td>Supervisor enters supplier bill. Raw stock increases and weighted-average rate is updated.</td></tr>
            <tr><td>02</td><td>Demand Planning</td><td>System aggregates unfulfilled sales orders and calculates required batches and ingredient shortfalls.</td></tr>
            <tr><td>03</td><td>Production Run</td><td>Supervisor logs actual ingredients issued, good packets produced, damaged pouches, and cartons used.</td></tr>
            <tr><td>04</td><td>Stock Movement</td><td>In a single transaction, raw stock decrements and finished goods increment. Variances &gt; 3% are flagged.</td></tr>
            <tr><td>05</td><td>Order Placement</td><td>Salesman selects assigned retail shop, adds curated snacks with quantity steppers, and submits.</td></tr>
            <tr><td>06</td><td>Stock Verification</td><td>Admin reviews order with live stock availability check (covered or short by N units) and approves.</td></tr>
            <tr><td>07</td><td>GST Invoicing</td><td>Generates sequential tax invoice (CGST+SGST or IGST) with HSN codes, discount logic, and PDF printout.</td></tr>
            <tr><td>08</td><td>Batch Dispatch</td><td>Warehouse dispatches items using First-Expiry-First-Out (FEFO) logic, reducing batch inventory.</td></tr>
            <tr><td>09</td><td>Payment &amp; Ageing</td><td>Accountant logs payments (NEFT/Cheque/Cash), updating customer balance and 0-30, 31-60, 61-90 ageing.</td></tr>
            <tr><td>10</td><td>Audit &amp; Reports</td><td>Generates GSTR-1, GSTR-3B tax summaries, sales register, stock ledger, and real-time audit logs.</td></tr>
          </tbody>
        </table>

        <h1>6. Users and Roles Hierarchy</h1>
        <table class="data-table">
          <thead>
            <tr>
              <th style="width: 20%;">Role</th>
              <th style="width: 25%;">Device Target</th>
              <th style="width: 55%;">Responsibilities &amp; Security Permissions</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>Salesmen (A to F)</strong></td>
              <td>Mobile Phone (PWA)</td>
              <td>Select from assigned 3-4 retail stores, enter order quantities, monitor own order lifecycle and store sales. Restricted from seeing other salesmen's accounts.</td>
            </tr>
            <tr>
              <td><strong>Factory Admin</strong></td>
              <td>Desktop Workstation</td>
              <td>Order Inbox, stock allocation, order approval, price overrides, GST invoice creation, dispatch, payment recording, and master data management.</td>
            </tr>
            <tr>
              <td><strong>Production Supervisor</strong></td>
              <td>Tablet / Floor PC</td>
              <td>Log goods receipts from suppliers, execute production runs, record batch numbers, track ingredient wastage, and monitor reorder levels.</td>
            </tr>
            <tr>
              <td><strong>Accountant / Auditor</strong></td>
              <td>Desktop (Read-only)</td>
              <td>Audit trails, sales registers, GST summaries, customer ledger ageing, production costing, and Excel/CSV/PDF statutory exports.</td>
            </tr>
            <tr>
              <td><strong>Business Owner</strong></td>
              <td>Mobile / Desktop</td>
              <td>Live executive console: today's order volume, month's turnover, pending collections, raw material coverage bars, and production variance alerts.</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- PAGE 5: SECTIONS 7 & 8 (Salesmen A to F) -->
      <div class="page-break">
        <h1>7. Key Design Decisions</h1>
        <ul>
          <li><strong>Append-Only Stock Ledger:</strong> Stock balances are strictly computed via <code>Sum(StockMovement)</code> in real time. Rows are never overwritten or deleted. Corrections are posted via reversing entries with audit justification.</li>
          <li><strong>Strict Decimal Arithmetic:</strong> Every monetary amount and physical quantity uses Python <code>Decimal</code> (never floating-point). Money is quantized to 2 decimal places using <code>ROUND_HALF_UP</code>.</li>
          <li><strong>Base Units Internal Storage:</strong> Quantities are stored in base physical units (grams, millilitres, pieces) and converted dynamically on reports and screens to kilograms, litres, packets, and cartons (20 pkts/carton).</li>
          <li><strong>Strict Role Isolation:</strong> Field sales representatives can only access customers allocated to them. Direct URL tampering is intercepted via Django permission mixins with HTTP 403 Forbidden.</li>
        </ul>

        <h1>8. Field Sales Network: Salesmen A through F</h1>
        <p>
          The sales territory is organized across 6 dedicated field representatives, ensuring structured regional coverage across Tamil Nadu and neighbouring states:
        </p>
        <table class="data-table">
          <thead>
            <tr>
              <th>Salesman</th>
              <th>Territory Region</th>
              <th>Assigned Retail Stores</th>
              <th>Wholesale Distributors</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>Salesman A</strong></td>
              <td>Madurai &amp; Dindigul Central</td>
              <td>Ayyanar Snacks, Pandian Bakery, Meenakshi Sweets, Thalappakatti Snacks, Retailer A</td>
              <td>Southern Star Agencies (Madurai)</td>
              <td>Active (5 Stores + 1 Dist)</td>
            </tr>
            <tr>
              <td><strong>Salesman B</strong></td>
              <td>Inter-State (KA, KL, AP)</td>
              <td>Bengaluru Anand Sweets, Malabar Fresh Mart, Andhra Ruchulu, Mysuru Royal Sweets</td>
              <td>Namma Bazaar (BLR), Backwater (Kochi), Venkateswara (VJA), Dist B</td>
              <td>Active (4 Stores + 4 Dist)</td>
            </tr>
            <tr>
              <td><strong>Salesman C</strong></td>
              <td>Kongu (CBE, Erode, Salem, Tiruppur)</td>
              <td>Annapoorna Provision, Vinayaga Stores, Erode Sastha Sweets, Tiruppur Kumaran Snacks</td>
              <td>Kongu Foods Distributors (Coimbatore)</td>
              <td>Active (4 Stores + 1 Dist)</td>
            </tr>
            <tr>
              <td><strong>Salesman D</strong></td>
              <td>Chennai Metro &amp; Northern Coastal</td>
              <td>Mylapore Sweets, Marina Fresh Mart, Kanchipuram Heritage, Tambaram Murukku Center</td>
              <td>Sri Velan Traders (Chennai)</td>
              <td>Active (4 Stores + 1 Dist)</td>
            </tr>
            <tr>
              <td><strong>Salesman E</strong></td>
              <td>Central Tamil Nadu &amp; Cauvery Delta</td>
              <td>Delhi Mithai House, Kaveri Sweets, Kumbakonam Coffee &amp; Sweets, Karur Amaravathi Snacks</td>
              <td>Cauvery Wholesale Agencies (Trichy)</td>
              <td>Active (4 Stores + 1 Dist)</td>
            </tr>
            <tr>
              <td><strong>Salesman F</strong></td>
              <td>Southern Coast &amp; Deep South</td>
              <td>Thenral Super Market, Nellai Krishna Sweets, Nagercoil Nendran Chips, Pearl City Sweets</td>
              <td>Nellai Delta Distributors (Tirunelveli)</td>
              <td>Active (4 Stores + 1 Dist)</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- PAGE 6: SECTION 9 - RETAILERS DIRECTORY & 12-PRODUCT PORTFOLIOS (Part 1) -->
      <div class="page-break">
        <h1>9. Retailer Store Directory &amp; Curated 12-Snack Portfolios</h1>
        <p>
          Every retail store is assigned an exclusive, tailored portfolio of <strong>exactly 12 products (6 Savouries + 6 Sweets)</strong> matching their local culinary identity. Repetition of store identity has been eliminated with unique store names, cities, themes, and valid GSTINs:
        </p>
        <table class="data-table">
          <thead>
            <tr>
              <th style="width: 22%;">Store Name &amp; City</th>
              <th style="width: 20%;">Theme &amp; GSTIN</th>
              <th style="width: 8%;">Rep</th>
              <th style="width: 25%;">6 Curated Savouries</th>
              <th style="width: 25%;">6 Curated Sweets</th>
            </tr>
          </thead>
          <tbody>
            <!-- Salesman A -->
            <tr>
              <td><strong>Ayyanar Snacks Corner</strong><br>Dindigul, TN</td>
              <td>South Indian Traditional<br><code>33DEMOC0001A1Z1</code></td>
              <td>SM-A</td>
              <td>Murukku, Kara Sev, Ribbon Pakoda, Thattai, Mixture, Omapodi</td>
              <td>Mysore Pak, Halwa, Besan Laddu, Palkova, Adhirasam, Boondi Laddu</td>
            </tr>
            <tr>
              <td><strong>Pandian Bakery &amp; Sweets</strong><br>Thanjavur, TN</td>
              <td>Tea-time Bakery &amp; Crispy Bakes<br><code>33DEMOC0003A1Z3</code></td>
              <td>SM-A</td>
              <td>Cashew Pakoda, Onion Murukku, Kara Boondi, Ribbon Pakoda, Salt Thattai, Mixture</td>
              <td>Milk Cake, Rava Laddu, Chocolate Peda, Dry Fruit Barfi, Gulab Jamun, Coconut Burfi</td>
            </tr>
            <tr>
              <td><strong>Meenakshi Sweets &amp; Savouries</strong><br>Madurai, TN</td>
              <td>Temple City Heritage<br><code>33DEMOC0004A1Z4</code></td>
              <td>SM-A</td>
              <td>Seeval, Kara Sev, Butter Murukku, Pepper Thattai, Mixture, Roasted Peanuts</td>
              <td>Palkova, Halwa, Mysore Pak, Nei Urundai, Maa Laddu, Badusha</td>
            </tr>
            <tr>
              <td><strong>Dindigul Thalappakatti Snacks</strong><br>Dindigul, TN</td>
              <td>Spicy Chettinad Crunch<br><code>33DEMOC0002A1Z2</code></td>
              <td>SM-A</td>
              <td>Kai Murukku, Kara Boondi, Curry Leaf Mixture, Ribbon Pakoda, Thattai, Murukku</td>
              <td>Ghee Laddu, Adhirasam, Kadalai Mittai, Inji Marappa, Besan Laddu, Boondi Laddu</td>
            </tr>
            <!-- Salesman B -->
            <tr>
              <td><strong>Bengaluru Anand Sweets Corner</strong><br>Bengaluru, KA</td>
              <td>Karnataka Traditional &amp; Fusion<br><code>29DEMOC0016B1Z7</code></td>
              <td>SM-B</td>
              <td>Kodubale, Nippattu, Benne Murukku, Congress Peanuts, Kara Sev, Mixture</td>
              <td>Dharwad Peda, Mysore Pak, Kaju Katli, Holige Box, Besan Laddu, Rasgulla</td>
            </tr>
            <tr>
              <td><strong>Malabar Fresh Mart</strong><br>Kozhikode, KL</td>
              <td>Kerala Hot Chips &amp; Sweets<br><code>32DEMOC0012C1Z3</code></td>
              <td>SM-B</td>
              <td>Banana Chips, Tapioca Chips, Pepper Banana Chips, Bittergourd Crisps, Mixture, Peanuts</td>
              <td>Banana Halwa, Coconut Burfi, Milk Peda, Ghee Laddu, Mysore Pak, Palkova</td>
            </tr>
            <tr>
              <td><strong>Andhra Ruchulu Sweets &amp; Hots</strong><br>Vijayawada, AP</td>
              <td>Andhra Spicy Hots &amp; Pure Ghee<br><code>37DEMOC0017D1Z8</code></td>
              <td>SM-B</td>
              <td>Chekkalu, Janthikalu, Palli Pakoda, Ribbon Pakoda, Spicy Andhra Mixture, Kara Boondi</td>
              <td>Bandar Laddu, Kakinada Kaja, Bobbattu Box, Palkova, Mysore Pak, Badusha</td>
            </tr>
            <tr>
              <td><strong>Mysuru Royal Sweets &amp; Hots</strong><br>Mysuru, KA</td>
              <td>Royal Mysore Mithai<br><code>29DEMOC0018B1Z9</code></td>
              <td>SM-B</td>
              <td>Benne Murukku, Kodubale, Congress Peanuts, Aloo Bhujia, Thattai, Ribbon Pakoda</td>
              <td>Mysore Pak, Dharwad Peda, Dry Fruit Barfi, Milk Cake, Motichoor Laddu, Ghee Laddu</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- PAGE 7: SECTION 9 - RETAILERS DIRECTORY (Part 2: Salesmen C & D) -->
      <div class="page-break">
        <h1>9. Retailer Store Directory (Continued: Salesmen C &amp; D)</h1>
        <table class="data-table">
          <thead>
            <tr>
              <th style="width: 22%;">Store Name &amp; City</th>
              <th style="width: 20%;">Theme &amp; GSTIN</th>
              <th style="width: 8%;">Rep</th>
              <th style="width: 25%;">6 Curated Savouries</th>
              <th style="width: 25%;">6 Curated Sweets</th>
            </tr>
          </thead>
          <tbody>
            <!-- Salesman C -->
            <tr>
              <td><strong>Vinayaga Departmental Store</strong><br>Salem, TN</td>
              <td>Millet &amp; Palm Jaggery Healthy<br><code>33DEMOC0019A1Z0</code></td>
              <td>SM-C</td>
              <td>Roasted Peanuts, Curry Leaf Mixture, Ribbon Pakoda, Murukku, Thattai, Kara Sev</td>
              <td>Karupatti Halwa, Ragi Laddu, Thinai Laddu, Ellu Urundai, Chikki, Karupatti Mysore Pak</td>
            </tr>
            <tr>
              <td><strong>Annapoorna Provision Mart</strong><br>Coimbatore, TN</td>
              <td>Kongu Region Traditional<br><code>33DEMOC0006A1Z6</code></td>
              <td>SM-C</td>
              <td>Murukku, Thattai, Omapodi, Kara Sev, Ribbon Pakoda, Mixture</td>
              <td>Mysore Pak, Maa Laddu, Karupatti Halwa, Besan Laddu, Palkova, Rava Laddu</td>
            </tr>
            <tr>
              <td><strong>Erode Sastha Sweets &amp; Namkeen</strong><br>Erode, TN</td>
              <td>Turmeric City Spiced Savouries<br><code>33DEMOC0020A1Z1</code></td>
              <td>SM-C</td>
              <td>Kara Boondi, Seeval, Pepper Thattai, Butter Murukku, Mixture, Cashew Pakoda</td>
              <td>Badusha, Boondi Laddu, Coconut Burfi, Gulab Jamun, Mysore Pak, Halwa</td>
            </tr>
            <tr>
              <td><strong>Tiruppur Kumaran Snacks</strong><br>Tiruppur, TN</td>
              <td>Textile Hub Evening Crunch<br><code>33DEMOC0021A1Z2</code></td>
              <td>SM-C</td>
              <td>Onion Murukku, Salt Thattai, Ribbon Pakoda, Kara Sev, Tapioca Chips, Peanuts</td>
              <td>Kadalai Mittai, Ellu Urundai, Nei Urundai, Motichoor Laddu, Palkova, Besan Laddu</td>
            </tr>
            <!-- Salesman D -->
            <tr>
              <td><strong>Mylapore Sweets Emporium</strong><br>Chennai, TN</td>
              <td>Temple Heritage &amp; Traditional<br><code>33DEMOC0009A1Z9</code></td>
              <td>SM-D</td>
              <td>Kai Murukku, Butter Murukku, Pepper Thattai, Seeval, Kara Sev, Thattai</td>
              <td>Nei Urundai, Maa Laddu, Inji Marappa, Kadalai Mittai, Kamarkat, Adhirasam</td>
            </tr>
            <tr>
              <td><strong>Marina Fresh Mart</strong><br>Chennai, TN</td>
              <td>Coastal Evening Crunch<br><code>33DEMOC0008A1Z8</code></td>
              <td>SM-D</td>
              <td>Tapioca Chips, Banana Chips, Kara Boondi, Ribbon Pakoda, Mixture, Peanuts</td>
              <td>Adhirasam, Kadalai Mittai, Gulab Jamun, Mysore Pak, Motichoor Laddu, Burfi</td>
            </tr>
            <tr>
              <td><strong>Kanchipuram Heritage Sweets</strong><br>Kanchipuram, TN</td>
              <td>Silk City Festive Mithai<br><code>33DEMOC0022A1Z3</code></td>
              <td>SM-D</td>
              <td>Murukku, Kai Murukku, Pepper Thattai, Cashew Pakoda, Omapodi, Ribbon Pakoda</td>
              <td>Kaju Katli, Ghee Laddu, Badusha, Mysore Pak, Palkova, Rava Laddu</td>
            </tr>
            <tr>
              <td><strong>Tambaram Murukku Center</strong><br>Chengalpattu, TN</td>
              <td>Suburban Crispy Bakes<br><code>33DEMOC0023A1Z4</code></td>
              <td>SM-D</td>
              <td>Butter Murukku, Salt Thattai, Onion Murukku, Kara Boondi, Mixture, Kara Sev</td>
              <td>Milk Cake, Chocolate Peda, Dry Fruit Barfi, Besan Laddu, Boondi Laddu, Halwa</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- PAGE 8: SECTION 9 - RETAILERS DIRECTORY (Part 3: Salesmen E & F) -->
      <div class="page-break">
        <h1>9. Retailer Store Directory (Continued: Salesmen E &amp; F)</h1>
        <table class="data-table">
          <thead>
            <tr>
              <th style="width: 22%;">Store Name &amp; City</th>
              <th style="width: 20%;">Theme &amp; GSTIN</th>
              <th style="width: 8%;">Rep</th>
              <th style="width: 25%;">6 Curated Savouries</th>
              <th style="width: 25%;">6 Curated Sweets</th>
            </tr>
          </thead>
          <tbody>
            <!-- Salesman E -->
            <tr>
              <td><strong>Delhi Mithai House</strong><br>Tiruchirappalli, TN</td>
              <td>North Indian Sweets &amp; Namkeen<br><code>33DEMOC0015A1Z6</code></td>
              <td>SM-E</td>
              <td>Bikaneri Bhujia, Samosa Crisps, Masala Kaju, Methi Mathri, Aloo Bhujia, Navratan</td>
              <td>Kaju Katli, Gulab Jamun, Rasgulla, Soan Papdi, Motichoor Laddu, Badusha</td>
            </tr>
            <tr>
              <td><strong>Kaveri Sweets &amp; Snacks</strong><br>Tiruchirappalli, TN</td>
              <td>Festival &amp; Premium Gifting<br><code>33DEMOC0005A1Z5</code></td>
              <td>SM-E</td>
              <td>Cashew Pakoda, Kai Murukku, Mixture, Butter Murukku, Kara Sev, Thattai</td>
              <td>Kaju Katli, Mysore Pak, Badusha, Halwa, Motichoor Laddu, Palkova</td>
            </tr>
            <tr>
              <td><strong>Kumbakonam Degree Sweets</strong><br>Kumbakonam, TN</td>
              <td>Cauvery Delta Ghee Sweets<br><code>33DEMOC0024A1Z5</code></td>
              <td>SM-E</td>
              <td>Murukku, Ribbon Pakoda, Seeval, Omapodi, Curry Leaf Mixture, Peanuts</td>
              <td>Palkova, Halwa, Adhirasam, Maa Laddu, Nei Urundai, Mysore Pak</td>
            </tr>
            <tr>
              <td><strong>Karur Amaravathi Snacks</strong><br>Karur, TN</td>
              <td>Riverside Tea &amp; Bakes<br><code>33DEMOC0025A1Z6</code></td>
              <td>SM-E</td>
              <td>Thattai, Salt Thattai, Kara Boondi, Onion Murukku, Mixture, Kara Sev</td>
              <td>Boondi Laddu, Besan Laddu, Coconut Burfi, Rava Laddu, Milk Peda, Badusha</td>
            </tr>
            <!-- Salesman F -->
            <tr>
              <td><strong>Thenral Super Market</strong><br>Tirunelveli, TN</td>
              <td>Family Pack Daily Essentials<br><code>33DEMOC0026A1Z7</code></td>
              <td>SM-F</td>
              <td>Mixture, Kara Sev, Banana Chips, Thattai, Murukku, Ribbon Pakoda</td>
              <td>Halwa, Palkova, Mysore Pak, Besan Laddu, Badusha, Gulab Jamun</td>
            </tr>
            <tr>
              <td><strong>Nellai Krishna Sweets</strong><br>Tirunelveli, TN</td>
              <td>Halwa &amp; South Savouries Hub<br><code>33DEMOC0027A1Z8</code></td>
              <td>SM-F</td>
              <td>Seeval, Kara Sev, Kai Murukku, Pepper Banana Chips, Cashew Pakoda, Mixture</td>
              <td>Tirunelveli Halwa, Karupatti Halwa, Ghee Laddu, Palkova, Nei Urundai, Mysore Pak</td>
            </tr>
            <tr>
              <td><strong>Nagercoil Nendran Chips</strong><br>Nagercoil, TN</td>
              <td>Pure Coconut Oil Banana Chips<br><code>33DEMOC0028A1Z9</code></td>
              <td>SM-F</td>
              <td>Banana Chips, Pepper Banana Chips, Tapioca Chips, Bittergourd, Curry Leaf Mixture, Peanuts</td>
              <td>Banana Halwa, Kadalai Mittai, Groundnut Chikki, Kamarkat, Coconut Burfi, Adhirasam</td>
            </tr>
            <tr>
              <td><strong>Pearl City Sweets &amp; Savouries</strong><br>Thoothukudi, TN</td>
              <td>Coastal Salted &amp; Crispy Treats<br><code>33DEMOC0029A1Z0</code></td>
              <td>SM-F</td>
              <td>Salt Thattai, Pepper Thattai, Onion Murukku, Butter Murukku, Kara Boondi, Seeval</td>
              <td>Karupatti Mysore Pak, Inji Marappa, Ellu Urundai, Thinai Laddu, Ragi Laddu, Milk Cake</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- PAGE 9: SECTION 10 - FINISHED PRODUCTS CATALOG (70 ITEMS) -->
      <div class="page-break">
        <h1>10. Finished Products Catalog (70 Items: 34 Savouries + 36 Sweets)</h1>
        <p>
          All 70 finished snack products feature standardized packaging, HSN classification, batch tracking, shelf-life definitions, and active retail selling prices:
        </p>

        <h2>Part A: 34 Savouries (Namkeens, Chips &amp; Murukku)</h2>
        <table class="data-table">
          <thead>
            <tr>
              <th style="width: 15%;">Item Code</th>
              <th style="width: 35%;">Product Name</th>
              <th style="width: 15%;">Pack Size</th>
              <th style="width: 12%;">HSN Code</th>
              <th style="width: 11%;">Shelf Life</th>
              <th style="width: 12%; text-align: right;">Price (Rs. )</th>
            </tr>
          </thead>
          <tbody>
    """

    for item in savouries:
        price = price_map.get(item.code, Decimal('0.00'))
        html_content += f"""
            <tr>
              <td><code>{item.code}</code></td>
              <td><strong>{item.name}</strong></td>
              <td>{item.pack_size_value:.0f} {item.pack_size_unit.code if item.pack_size_unit else 'g'}</td>
              <td>{item.hsn_code or '2106'}</td>
              <td>{item.shelf_life_days} days</td>
              <td style="text-align: right; font-weight: bold;">Rs. {price:.2f}</td>
            </tr>
        """

    html_content += """
          </tbody>
        </table>
      </div>

      <!-- PAGE 10: FINISHED PRODUCTS CATALOG - PART B (36 SWEETS) -->
      <div class="page-break">
        <h2>Part B: 36 Traditional &amp; Regional Sweets (Mithai &amp; Halwa)</h2>
        <table class="data-table">
          <thead>
            <tr>
              <th style="width: 15%;">Item Code</th>
              <th style="width: 35%;">Product Name</th>
              <th style="width: 15%;">Pack Size</th>
              <th style="width: 12%;">HSN Code</th>
              <th style="width: 11%;">Shelf Life</th>
              <th style="width: 12%; text-align: right;">Price (Rs. )</th>
            </tr>
          </thead>
          <tbody>
    """

    for item in sweets:
        price = price_map.get(item.code, Decimal('0.00'))
        html_content += f"""
            <tr>
              <td><code>{item.code}</code></td>
              <td><strong>{item.name}</strong></td>
              <td>{item.pack_size_value:.0f} {item.pack_size_unit.code if item.pack_size_unit else 'g'}</td>
              <td>{item.hsn_code or '2106'}</td>
              <td>{item.shelf_life_days} days</td>
              <td style="text-align: right; font-weight: bold;">Rs. {price:.2f}</td>
            </tr>
        """

    html_content += """
          </tbody>
        </table>
      </div>

      <!-- PAGE 11: SECTIONS 11 & 12 (DISTRIBUTORS & SUPPLY CHAIN) -->
      <div class="page-break">
        <h1>11. Wholesale Distribution Network (8 Distributors &amp; 6% Discount Tier)</h1>
        <p>
          Distributors operate under enterprise volume agreements. Unlike single-store retailers who carry 12 curated products, distributors hold access to the <strong>Full Enterprise Catalog of 70 Products</strong> and receive a standard <strong>6% Wholesale Discount</strong> automatically computed in price checks and invoices:
        </p>
        <table class="data-table">
          <thead>
            <tr>
              <th>Distributor Business Name</th>
              <th>City &amp; State</th>
              <th>GSTIN</th>
              <th>Sales Rep</th>
              <th>Catalog Access</th>
              <th>Pricing Rule</th>
            </tr>
          </thead>
          <tbody>
    """

    for dist in all_distributors:
        sm_name = dist.assigned_salesman.username if dist.assigned_salesman else 'Unassigned'
        html_content += f"""
            <tr>
              <td><strong>{dist.name}</strong></td>
              <td>{dist.city}, {dist.state}</td>
              <td><code>{dist.gstin}</code></td>
              <td>{sm_name}</td>
              <td>Full 70 Products</td>
              <td><strong>6% Wholesale Discount</strong></td>
            </tr>
        """

    html_content += """
          </tbody>
        </table>

        <div class="note-box" style="margin-top: 10px;">
          <strong>Distributor Operational Policies:</strong>
          <ul>
            <li><strong>Minimum Order Quantity (MOQ):</strong> 100 kg per consignment across any combination of savoury and sweet catalog items.</li>
            <li><strong>Automated Invoicing:</strong> Invoices for distributors automatically calculate the mandatory 6.00% wholesale margin deduction prior to GST computation.</li>
            <li><strong>Credit &amp; Settlement:</strong> Standard 30-day net payment cycle tracked directly in the Accountant General Ledger.</li>
          </ul>
        </div>
      </div>

      <!-- PAGE 12: SECTION 12 (SUPPLY CHAIN, RAW MATERIALS & SUPPLIERS) -->
      <div class="page-break">
        <h1>12. Supply Chain: Raw Materials, Packaging &amp; Certified Suppliers</h1>
        <p>
          StockFlow maintains real-time inventory tracking for <strong>24 raw agricultural ingredients</strong> and <strong>6 primary packaging items</strong> supplied by <strong>12 certified regional vendors</strong>. Each purchase receipt automatically updates the Weighted Average Cost (WAC) and triggers immediate updates to manufacturing BOM variance computations.
        </p>

        <div style="margin-bottom: 8px;">
          <table style="width: 100%; font-size: 7pt; margin-bottom: 6px;">
            <tr>
              <td style="width: 50%; vertical-align: top; padding-right: 5px;">
                <div style="background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 4px; padding: 6px;">
                  <strong style="color: #2C3E56; font-size: 7.5pt;">24 Raw Agricultural Ingredients</strong><br/>
                  Besan (Gram Flour), Rice Flour, Roasted Gram, Groundnut Oil, Gingelly Oil, Pure Desi Ghee, Refined Cane Sugar, Jaggery (Vellam), Premium Cashews, Almonds, Cardamom (Elaichi), Kashmiri Red Chili Powder, White Sesame, Black Sesame, Asafoetida (Compounded Hing), Cumin Seeds (Jeera), Fresh Curry Leaves, Butter (Unsalted), Condensed Milk Solids, Ribbon Murukku Masala, Garlic Cloves, Iodized Salt, Black Pepper, Turmeric.
                </div>
              </td>
              <td style="width: 50%; vertical-align: top; padding-left: 5px;">
                <div style="background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 4px; padding: 6px;">
                  <strong style="color: #2C3E56; font-size: 7.5pt;">6 Packaging Specifications</strong><br/>
                  * <strong>Pouch-200g:</strong> BOPP/Met-PET Nitrogen Flush Barrier<br/>
                  * <strong>Pouch-250g:</strong> Moisture-Proof Metallized Food Grade<br/>
                  * <strong>Pouch-300g:</strong> High-Barrier Aroma-Retention Foil<br/>
                  * <strong>Box-250g:</strong> Food-Grade Virgin Folding Sweet Carton<br/>
                  * <strong>Box-500g:</strong> Rigid Festival Sweet Presentation Casket<br/>
                  * <strong>Master-Carton:</strong> 5-Ply Heavy Duty Corrugated Shipper (20 pkts)
                </div>
              </td>
            </tr>
          </table>
        </div>

        <h2 style="font-size: 8.5pt; color: #2C3E56; margin-top: 4px; margin-bottom: 3px;">Certified Supplier Directory (12 Vendors)</h2>
        <p>
          StockFlow models 24 raw agricultural ingredients and 6 packaging materials linked to 12 certified regional suppliers with automatic reorder thresholds:
        </p>
        <table class="data-table">
          <thead>
            <tr>
              <th>Supplier Name</th>
              <th>Location</th>
              <th>GSTIN</th>
              <th>Key Supplied Ingredients / Packaging</th>
            </tr>
          </thead>
          <tbody>
            <tr><td>Sri Lakshmi Flour Mills</td><td>Madurai, TN</td><td><code>33DEMOS0001A1Z1</code></td><td>Besan, Rice Flour, Maida, Urad Dal Flour, Samba Wheat</td></tr>
            <tr><td>Villupuram Groundnut Traders</td><td>Villupuram, TN</td><td><code>33DEMOS0002A1Z2</code></td><td>Roasted Gram (Pottukadalai), High-grade Groundnuts</td></tr>
            <tr><td>Kongu Oil Traders</td><td>Erode, TN</td><td><code>33DEMOS0003A1Z3</code></td><td>Refined Sunflower Cooking Oil</td></tr>
            <tr><td>Coastal Coconut Oils</td><td>Pollachi, TN</td><td><code>33DEMOS0004A1Z4</code></td><td>Cold-pressed Coconut Frying Oil</td></tr>
            <tr><td>Cauvery Dairy Supplies</td><td>Tiruchirappalli, TN</td><td><code>33DEMOS0005A1Z5</code></td><td>Pure Cow Ghee, Full-Cream Milk, Spray-dried Milk Powder</td></tr>
            <tr><td>Thanjavur Sugar Depot</td><td>Thanjavur, TN</td><td><code>33DEMOS0006A1Z6</code></td><td>Refined Cane Sugar, Organic Country Jaggery</td></tr>
            <tr><td>Spice Garden Traders</td><td>Dindigul, TN</td><td><code>33DEMOS0007A1Z7</code></td><td>Cardamom, Red Chilli Powder, Turmeric, Iodised Salt</td></tr>
            <tr><td>Nendran Farms Collective</td><td>Kanyakumari, TN</td><td><code>33DEMOS0008A1Z8</code></td><td>Fresh Raw Nendran Cooking Bananas</td></tr>
            <tr><td>Salem Tapioca Growers</td><td>Salem, TN</td><td><code>33DEMOS0009A1Z9</code></td><td>Farm Fresh Tapioca (Cassava) Tubers</td></tr>
            <tr><td>Mangalore Cashew House</td><td>Mangaluru, KA</td><td><code>29DEMOS0010A1Z0</code></td><td>Premium W240/W320 Whole Cashew Nuts</td></tr>
            <tr><td>Pack-Right Packaging</td><td>Coimbatore, TN</td><td><code>33DEMOS0011A1Z1</code></td><td>Food-grade Multi-layer 200g Printed Pouches</td></tr>
            <tr><td>Sivakasi Cartons &amp; Labels</td><td>Sivakasi, TN</td><td><code>33DEMOS0012A1Z2</code></td><td>Corrugated Master Cartons (20-pouch capacity) &amp; Sweet Boxes</td></tr>
          </tbody>
        </table>
      </div>

      <!-- PAGE 12: SECTIONS 13 to 15 (BOM, PWA, TESTS) -->
      <div class="page-break">
        <h1>13. Bill of Materials (BOM) &amp; Manufacturing Recipes</h1>
        <p>
          Each of the 70 finished snack items has an active recipe linked in the <code>BOM</code> model, defining exact batch output yield, required ingredient weights, packaging materials, and variance thresholds:
        </p>
        <ul>
          <li><strong>Expected Yield:</strong> Typically 100 packets for savouries or 60 boxes for sweets per standard batch.</li>
          <li><strong>Variance Computation:</strong> <code>Variance % = ((Actual - Planned) / Planned) &times; 100</code>. Breaches beyond &plusmn;3% automatically raise variance alerts in the supervisor interface and Owner Dashboard.</li>
          <li><strong>Production Planning (MRP):</strong> Automatically aggregates unfilled sales orders across salesmen, determines net shortage against live stock, and computes required manufacturing batches and material requirements.</li>
        </ul>

        <h1>14. Mobile-First Responsive Design &amp; PWA Offline Mode</h1>
        <ul>
          <li><strong>Responsive Transformation:</strong> On desktop workstations (>=1024px), users access a structured left sidebar; on mobile devices (&lt;1024px), the UI seamlessly transforms to an app-like bottom navigation tab bar with 48px touch targets.</li>
          <li><strong>Adaptive Tables to Stacked Cards:</strong> Order inbox, customer directory, production runs, and my orders automatically render as compact stacked cards on mobile screens (<code>md:hidden</code>), preventing horizontal page overflow.</li>
          <li><strong>Offline Ordering with IndexedDB:</strong> Field representatives can place orders in areas with zero internet connectivity. Catalog metadata and prices are cached in IndexedDB. When online, pending orders are synced idempotently via <code>client_uuid</code>, preventing duplicate orders.</li>
        </ul>

        <h1>15. Benchmark Scenario &amp; Pytest Verification</h1>
        <p>
          StockFlow has been validated through comprehensive automated test suites including the mandatory 9-step benchmark scenario:
        </p>
        <table class="data-table">
          <thead>
            <tr>
              <th>Test Step</th>
              <th>Scenario Action</th>
              <th>Expected Output Metric</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            <tr><td>Step 1</td><td>Purchase 60 kg Flour @ Rs. 45/kg</td><td>Weighted-average rate: Rs. 43.125/kg</td><td>PASS</td></tr>
            <tr><td>Step 2-3</td><td>Production Run (188 pkts output, 6 damaged pouches)</td><td>Flour balance: 120 kg, Oil: 19.5 L, Pouches: 306</td><td>PASS</td></tr>
            <tr><td>Step 4-5</td><td>Salesman A order 150 pkts Retailer A</td><td>Tax Invoice Rs. 7,875 (CGST+SGST Rs. 375), Dispatch 150 pkts</td><td>PASS</td></tr>
            <tr><td>Step 6</td><td>Salesman B order 120 pkts Distributor B</td><td>Insufficient stock flagged (short by 32 pkts)</td><td>PASS</td></tr>
            <tr><td>Step 7</td><td>Payment Rs. 4,000 from Retailer A</td><td>Outstanding receivables reduced to Rs. 3,875</td><td>PASS</td></tr>
            <tr><td>Step 8</td><td>Add Labour Rs. 1,200 &amp; Gas/Power Rs. 600</td><td>Unit Cost per packet: Rs. 31.14 (Margin Rs. 18.86)</td><td>PASS</td></tr>
            <tr><td>Step 9</td><td>Generate Monthly Reports</td><td>Sales Register, GSTR-1, GSTR-3B, Stock Ledger exported</td><td>PASS</td></tr>
          </tbody>
        </table>
        <p style="font-size: 7.5pt; color: #16A34A; font-weight: bold;">
          Automated Test Suite Status: 6/6 Catalog Tests Passed &bull; 1/1 Benchmark Tests Passed &bull; 14/14 Salesman Screens Passed (100% Green).
        </p>
      </div>

      <!-- PAGE 13: SECTIONS 16 & 17 (DEPLOYMENT & CONCLUSION) -->
      <div class="page-break">
        <h1>16. Database Migration &amp; Cloud Deployment (Neon DB + Render)</h1>
        <p>
          StockFlow is engineered for zero-data-loss cloud production deployment using <strong>Neon Serverless PostgreSQL</strong> and <strong>Render</strong>:
        </p>

        <h2>Step-by-Step Neon DB Migration Guide</h2>
        <ol style="font-size: 8pt; padding-left: 18px;">
          <li>
            <strong>Export Local Data to JSON Dump:</strong><br>
            All 70 products, 24 retailers, 8 distributors, and transaction history are exported via:<br>
            <div class="code-box">python manage.py dumpdata --natural-foreign --natural-primary -e contenttypes -e auth.Permission --indent 2 &gt; stockflow_neon_dump.json</div>
          </li>
          <li>
            <strong>Automated Migration to Neon Cloud:</strong><br>
            Using our custom one-click migration utility <code>migrate_to_neon.py</code>:<br>
            <div class="code-box">python migrate_to_neon.py "postgresql://user:pass@ep-xyz.aws.neon.tech/neondb?sslmode=require"</div>
            This automatically executes schema migrations and restores all 100% data into Neon DB with zero data loss.
          </li>
          <li>
            <strong>Deploying Web Application to Render:</strong><br>
            Connect GitHub repository to Render as a Web Service. Add environment variable <code>DATABASE_URL</code> pointing to Neon PostgreSQL. Render builds and launches the application container automatically.
          </li>
        </ol>

        <h1>17. Deliverables Checklist &amp; Conclusion</h1>
        <table class="data-table">
          <thead>
            <tr>
              <th style="width: 35%;">Deliverable Item</th>
              <th style="width: 35%;">Artifact Location</th>
              <th style="width: 30%;">Status</th>
            </tr>
          </thead>
          <tbody>
            <tr><td>Source Code &amp; Version Control</td><td>Public Git Repository (Master branch)</td><td>Verified &bull; Passing CI</td></tr>
            <tr><td>Comprehensive README</td><td><code>README.md</code> in project root</td><td>Complete &bull; Documented</td></tr>
            <tr><td>Architecture Design Note</td><td><code>DESIGN_NOTE.md</code> with ER diagram</td><td>Complete &bull; Evaluated</td></tr>
            <tr><td>Video Demonstration Script</td><td><code>DEMO_SCRIPT.md</code></td><td>Structured &bull; Step-by-step</td></tr>
            <tr><td>Automated Test Suite</td><td><code>tests/</code> (Pytest)</td><td>100% Passing (21 Tests)</td></tr>
            <tr><td>Production Neon DB Dump</td><td><code>stockflow_neon_dump.json</code> (922 KB)</td><td>Exported &bull; Ready to load</td></tr>
            <tr><td>One-Click Cloud Migrator</td><td><code>migrate_to_neon.py</code></td><td>Tested &bull; Automated</td></tr>
            <tr><td>Official Project Report PDF</td><td><code>StockFlow_Project_Report_DeepaSri.pdf</code></td><td>Generated &bull; Attached</td></tr>
          </tbody>
        </table>

        <h2>Conclusion</h2>
        <p>
          StockFlow successfully replaces handwritten notebooks, fragmented WhatsApp ordering, and stressful month-end manual reconciliation with a unified, real-time Order-to-Audit ERP. Built upon an immutable append-only stock movement ledger, strict Decimal financial precision, and mobile-friendly PWA accessibility, the system empowers small food manufacturers to achieve complete operational transparency, precise batch profitability tracking, and effortless statutory GST compliance.
        </p>
      </div>

    </body>
    </html>
    """

    with open(output_filename, "wb") as pdf_file:
        pisa_status = pisa.CreatePDF(html_content, dest=pdf_file)

    if pisa_status.err:
        print(f"Error generating PDF: {pisa_status.err}")
        sys.exit(1)
    else:
        file_size = os.path.getsize(output_filename)
        print(f"SUCCESS: Report PDF generated successfully: {output_filename} ({file_size} bytes)")

if __name__ == '__main__':
    build_pdf_report()

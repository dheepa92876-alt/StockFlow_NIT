from __future__ import annotations

import csv
from datetime import date, datetime
from decimal import Decimal
import io
from typing import Any, Dict, List, Optional, Union
from xml.sax.saxutils import escape

from django.http import HttpResponse
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from xhtml2pdf import pisa

from core.services.pdf import link_callback
from sales.models import Invoice


# ==============================================================================
# CORE LOW-LEVEL BUILDERS
# ==============================================================================

def build_csv_response(
    filename: str,
    headers: List[str],
    rows: List[List[Any]],
    totals_row: Optional[List[Any]] = None,
) -> HttpResponse:
    """
    Build a streaming CSV HttpResponse with proper headers and UTF-8 encoding.
    """
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([str(val) if val is not None else "" for val in row])
    if totals_row:
        writer.writerow([str(val) if val is not None else "" for val in totals_row])

    csv_data = output.getvalue().encode('utf-8-sig')  # UTF-8 with BOM for Excel compatibility
    response = HttpResponse(csv_data, content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename}.csv"'
    return response


def build_excel_response(
    filename: str,
    sheets_data: List[Dict[str, Any]],
) -> HttpResponse:
    """
    Build an Excel (.xlsx) HttpResponse using openpyxl.
    Supports single or multi-sheet workbooks.
    Each sheet in sheets_data must have:
      - 'title': sheet title (max 31 chars)
      - 'headers': list of column names
      - 'rows': list of data rows
      - Optional 'totals_row': summary totals row
      - Optional 'money_cols': list of 0-based column indices to format as '#,##0.00'
    Requirements:
      - Header row with clean styling
      - Frozen header row (A2)
      - Money number formats (#,##0.00)
      - Totals row with bold font and borders
    """
    wb = openpyxl.Workbook()
    default_sheet = wb.active

    header_font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    header_fill = PatternFill(fill_type="solid", fgColor="273958")  # blue-granite
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)

    data_font = Font(name="Arial", size=10)
    data_align_left = Alignment(horizontal="left", vertical="center")
    data_align_right = Alignment(horizontal="right", vertical="center")
    data_align_center = Alignment(horizontal="center", vertical="center")

    total_font = Font(name="Arial", size=10, bold=True, color="1A2332")
    total_fill = PatternFill(fill_type="solid", fgColor="BAC8DA")  # blue-granite-light
    total_border = Border(
        top=Side(style='thin', color='273958'),
        bottom=Side(style='double', color='273958')
    )

    for idx, s_info in enumerate(sheets_data):
        ws = default_sheet if idx == 0 else wb.create_sheet()
        ws.title = s_info.get('title', f"Sheet{idx+1}")[:31]

        # 1. Freeze header pane
        ws.freeze_panes = 'A2'

        headers = s_info.get('headers', [])
        rows = s_info.get('rows', [])
        totals_row = s_info.get('totals_row')
        money_cols = set(s_info.get('money_cols', []))

        # Write header
        ws.row_dimensions[1].height = 26
        for col_idx, h_text in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_idx, value=h_text)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_align

        # Write data rows
        current_row = 2
        for r_data in rows:
            ws.row_dimensions[current_row].height = 20
            for col_idx, val in enumerate(r_data, 1):
                cell = ws.cell(row=current_row, column=col_idx)
                c_idx_0 = col_idx - 1

                if isinstance(val, (Decimal, int)):
                    cell.value = val
                    if c_idx_0 in money_cols:
                        cell.number_format = '#,##0.00'
                    cell.alignment = data_align_right
                elif isinstance(val, (date, datetime)):
                    cell.value = val.strftime('%d-%m-%Y')
                    cell.alignment = data_align_center
                else:
                    cell.value = str(val) if val is not None else ""
                    cell.alignment = data_align_left
                cell.font = data_font
            current_row += 1

        # Write totals row if present
        if totals_row:
            ws.row_dimensions[current_row].height = 22
            for col_idx, val in enumerate(totals_row, 1):
                cell = ws.cell(row=current_row, column=col_idx)
                c_idx_0 = col_idx - 1

                if isinstance(val, (Decimal, int)):
                    cell.value = val
                    if c_idx_0 in money_cols:
                        cell.number_format = '#,##0.00'
                    cell.alignment = data_align_right
                else:
                    cell.value = str(val) if val is not None else ""
                    cell.alignment = data_align_left if col_idx == 1 else data_align_right

                cell.font = total_font
                cell.fill = total_fill
                cell.border = total_border

        # Auto-adjust column widths
        for col in ws.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                val_str = str(cell.value or '')
                if len(val_str) > max_len:
                    max_len = len(val_str)
            ws.column_dimensions[col_letter].width = max(max_len + 3, 12)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    response = HttpResponse(
        output.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}.xlsx"'
    return response


def build_pdf_response(
    filename: str,
    title: str,
    subtitle: str,
    headers: List[str],
    rows: List[List[Any]],
    totals_row: Optional[List[Any]] = None,
    money_cols: Optional[List[int]] = None,
    landscape: bool = False,
    extra_sections_html: str = "",
) -> HttpResponse:
    """
    Build an A4 PDF HttpResponse using xhtml2pdf.
    Uses matcha-dark headings (#5C6638) and clean styling to fit A4 neatly.
    """
    money_col_set = set(money_cols or [])
    page_orientation = "landscape" if landscape or len(headers) >= 7 else "portrait"

    # Build Table HTML
    th_html = "".join([f'<th class="{"text-right" if i in money_col_set else "text-left"}">{escape(str(h))}</th>' for i, h in enumerate(headers)])

    rows_html = []
    for r in rows:
        tds = []
        for i, val in enumerate(r):
            is_num = i in money_col_set or isinstance(val, (Decimal, float, int))
            align = "text-right" if is_num else "text-left"
            if isinstance(val, Decimal):
                val_str = f"₹{val:,.2f}" if i in money_col_set else str(val)
            elif isinstance(val, float):
                val_str = f"₹{val:,.2f}" if i in money_col_set else str(val)
            elif isinstance(val, (date, datetime)):
                val_str = val.strftime('%d-%m-%Y')
            else:
                val_str = str(val) if val is not None else ""
            tds.append(f'<td class="{align}">{escape(val_str)}</td>')
        rows_html.append(f'<tr>{"".join(tds)}</tr>')

    totals_html = ""
    if totals_row:
        tds = []
        for i, val in enumerate(totals_row):
            is_num = i in money_col_set or isinstance(val, (Decimal, float, int))
            align = "text-right" if is_num else "text-left"
            if isinstance(val, (Decimal, float)):
                val_str = f"₹{Decimal(str(val)):,.2f}" if i in money_col_set else str(val)
            else:
                val_str = str(val) if val is not None else ""
            tds.append(f'<td class="{align}">{escape(val_str)}</td>')
        totals_html = f'<tr class="totals-row">{"".join(tds)}</tr>'

    html = f"""
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="utf-8">
      <title>{escape(title)}</title>
      <style>
        @page {{
          size: a4 {page_orientation};
          margin: 1.2cm;
          @bottom-right {{
            content: "Page " counter(page) " of " counter(pages);
            font-family: Helvetica, Arial, sans-serif;
            font-size: 7pt;
            color: #395078;
          }}
          @bottom-left {{
            content: "Generated by StockFlow";
            font-family: Helvetica, Arial, sans-serif;
            font-size: 7pt;
            color: #395078;
          }}
        }}
        body {{
          font-family: Helvetica, Arial, sans-serif;
          font-size: 8pt;
          color: #1A2332;
          margin: 0;
          padding: 0;
        }}
        .header-title {{
          color: #273958; /* blue-granite */
          font-size: 15pt;
          font-weight: bold;
          margin: 0 0 2px 0;
        }}
        .header-subtitle {{
          color: #395078;
          font-size: 8pt;
          margin: 0 0 10px 0;
        }}
        .divider {{
          border-bottom: 1.5px solid #273958;
          margin-bottom: 10px;
        }}
        table {{
          width: 100%;
          border-collapse: collapse;
          margin-top: 6px;
          margin-bottom: 8px;
        }}
        th {{
          background-color: #273958; /* blue-granite */
          color: #F8F9F2;
          font-weight: bold;
          font-size: 7.5pt;
          padding: 4px;
          border: 0.5px solid #273958;
        }}
        td {{
          font-size: 7.5pt;
          padding: 3.5px 4px;
          border-bottom: 0.5px solid #BAC8DA;
        }}
        .totals-row td {{
          font-weight: bold;
          background-color: #BAC8DA;
          border-top: 1.5px solid #273958;
          border-bottom: 2px solid #273958;
        }}
        .text-right {{ text-align: right; }}
        .text-left {{ text-align: left; }}
        .text-center {{ text-align: center; }}
        .font-mono {{ font-family: Courier, monospace; }}
        .font-bold {{ font-weight: bold; }}
      </style>
    </head>
    <body>
      <table style="width: 100%; border: none; margin-bottom: 4px;">
        <tr>
          <td style="width: 16mm; vertical-align: middle; border: none; padding: 0 8px 0 0;">
            <img src="/static/img/logo/stockflow_mark.png" width="44" height="44" style="width: 14mm; height: 14mm;" alt="StockFlow">
          </td>
          <td style="vertical-align: middle; border: none; padding: 0;">
            <div class="header-title">{escape(title)}</div>
            <div class="header-subtitle">{escape(subtitle)} &bull; Generated on {datetime.now().strftime('%d-%m-%Y %H:%M')}</div>
          </td>
        </tr>
      </table>
      <div class="divider"></div>

      {extra_sections_html}

      <table>
        <thead>
          <tr>{th_html}</tr>
        </thead>
        <tbody>
          {"".join(rows_html)}
          {totals_html}
        </tbody>
      </table>
    </body>
    </html>
    """

    output = io.BytesIO()
    pdf = pisa.pisaDocument(io.BytesIO(html.encode("utf-8")), output, link_callback=link_callback)
    if pdf.err:
        raise ValueError(f"PDF generation failed with errors: {pdf.err}")

    response = HttpResponse(output.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}.pdf"'
    return response


# ==============================================================================
# TALLY EXPORTS
# ==============================================================================

def export_tally_sales_xml(invoices: List[Invoice], company_name: str = "StockFlow Enterprise") -> HttpResponse:
    """
    Exports posted sales invoices into standard Tally XML sales vouchers.
    Tally XML format creates vouchers with debit Customer and credit Sales + Taxes.
    """
    voucher_entries = []

    for inv in invoices:
        cust_name = escape(inv.customer_name)
        inv_no = escape(inv.invoice_no)
        ref_no = escape(inv.order.order_no if inv.order else inv.invoice_no)
        inv_date = inv.invoice_date.strftime('%Y%m%d')

        # VOUCHER XML
        v_xml = f"""
        <TALLYMESSAGE xmlns:UDF="TallyUDF">
          <VOUCHER VCHTYPE="Sales" ACTION="Create">
            <DATE>{inv_date}</DATE>
            <VOUCHERTYPENAME>Sales</VOUCHERTYPENAME>
            <VOUCHERNUMBER>{inv_no}</VOUCHERNUMBER>
            <REFERENCE>{ref_no}</REFERENCE>
            <PARTYLEDGERNAME>{cust_name}</PARTYLEDGERNAME>
            <PERSISTEDVIEW>Invoice View</PERSISTEDVIEW>
            <!-- Debit Customer Ledger -->
            <ALLLEDGERENTRIES.LIST>
              <LEDGERNAME>{cust_name}</LEDGERNAME>
              <ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE>
              <AMOUNT>-{inv.grand_total}</AMOUNT>
            </ALLLEDGERENTRIES.LIST>
            <!-- Credit Sales Ledger -->
            <ALLLEDGERENTRIES.LIST>
              <LEDGERNAME>Sales Account</LEDGERNAME>
              <ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>
              <AMOUNT>{inv.taxable_total}</AMOUNT>
            </ALLLEDGERENTRIES.LIST>"""

        if inv.cgst_total > Decimal('0.00'):
            v_xml += f"""
            <!-- Credit Output CGST -->
            <ALLLEDGERENTRIES.LIST>
              <LEDGERNAME>Output CGST</LEDGERNAME>
              <ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>
              <AMOUNT>{inv.cgst_total}</AMOUNT>
            </ALLLEDGERENTRIES.LIST>"""

        if inv.sgst_total > Decimal('0.00'):
            v_xml += f"""
            <!-- Credit Output SGST -->
            <ALLLEDGERENTRIES.LIST>
              <LEDGERNAME>Output SGST</LEDGERNAME>
              <ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>
              <AMOUNT>{inv.sgst_total}</AMOUNT>
            </ALLLEDGERENTRIES.LIST>"""

        if inv.igst_total > Decimal('0.00'):
            v_xml += f"""
            <!-- Credit Output IGST -->
            <ALLLEDGERENTRIES.LIST>
              <LEDGERNAME>Output IGST</LEDGERNAME>
              <ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>
              <AMOUNT>{inv.igst_total}</AMOUNT>
            </ALLLEDGERENTRIES.LIST>"""

        if inv.round_off != Decimal('0.00'):
            is_pos = "Yes" if inv.round_off < Decimal('0.00') else "No"
            v_xml += f"""
            <!-- Round Off Ledger -->
            <ALLLEDGERENTRIES.LIST>
              <LEDGERNAME>Round Off</LEDGERNAME>
              <ISDEEMEDPOSITIVE>{is_pos}</ISDEEMEDPOSITIVE>
              <AMOUNT>{abs(inv.round_off)}</AMOUNT>
            </ALLLEDGERENTRIES.LIST>"""

        v_xml += """
          </VOUCHER>
        </TALLYMESSAGE>"""
        voucher_entries.append(v_xml)

    full_xml = f"""<ENVELOPE>
  <HEADER>
    <TALLYREQUEST>Import Data</TALLYREQUEST>
  </HEADER>
  <BODY>
    <IMPORTDATA>
      <REQUESTDESC>
        <REPORTNAME>Vouchers</REPORTNAME>
        <STATICVARIABLES>
          <SVCURRENTCOMPANY>{escape(company_name)}</SVCURRENTCOMPANY>
        </STATICVARIABLES>
      </REQUESTDESC>
      <REQUESTDATA>
        {"".join(voucher_entries)}
      </REQUESTDATA>
    </IMPORTDATA>
  </BODY>
</ENVELOPE>"""

    response = HttpResponse(full_xml.strip(), content_type='application/xml')
    response['Content-Disposition'] = f'attachment; filename="tally_sales_vouchers_{datetime.now().strftime("%Y%m%d")}.xml"'
    return response


def export_tally_sales_excel(invoices: List[Invoice], filename: str = "tally_import_sales") -> HttpResponse:
    """
    Excel import-format sheet compatible with Tally ERP/Prime Excel import templates.
    """
    headers = [
        "Voucher Date", "Voucher Type", "Invoice No", "Reference",
        "Buyer / Customer", "Customer GSTIN", "State", "Place of Supply",
        "Taxable Value", "CGST Amount", "SGST Amount", "IGST Amount",
        "Round Off", "Invoice Total"
    ]
    rows = []
    tot_taxable = Decimal('0.00')
    tot_cgst = Decimal('0.00')
    tot_sgst = Decimal('0.00')
    tot_igst = Decimal('0.00')
    tot_round = Decimal('0.00')
    tot_grand = Decimal('0.00')

    for inv in invoices:
        tot_taxable += inv.taxable_total
        tot_cgst += inv.cgst_total
        tot_sgst += inv.sgst_total
        tot_igst += inv.igst_total
        tot_round += inv.round_off
        tot_grand += inv.grand_total

        rows.append([
            inv.invoice_date,
            "Sales",
            inv.invoice_no,
            inv.order.order_no if inv.order else inv.invoice_no,
            inv.customer_name,
            inv.customer_gstin or (inv.customer.gstin if inv.customer else ""),
            inv.customer_state,
            inv.place_of_supply or inv.customer_state,
            inv.taxable_total,
            inv.cgst_total,
            inv.sgst_total,
            inv.igst_total,
            inv.round_off,
            inv.grand_total,
        ])

    totals_row = [
        "TOTAL", "", f"{len(invoices)} Invoices", "",
        "", "", "", "",
        tot_taxable, tot_cgst, tot_sgst, tot_igst,
        tot_round, tot_grand
    ]

    sheet_data = {
        'title': 'Tally Sales Import',
        'headers': headers,
        'rows': rows,
        'totals_row': totals_row,
        'money_cols': [8, 9, 10, 11, 12, 13],
    }

    return build_excel_response(filename, [sheet_data])


# ==============================================================================
# REPORT EXPORT DISPATCHERS
# ==============================================================================

def export_gst_summary(gst_result, format_type: str) -> HttpResponse:
    """Export GST summary in CSV, Excel (multi-sheet GSTR-1/3B), or PDF."""
    date_str = f"{gst_result.date_from or 'all'}_to_{gst_result.date_to or 'now'}"
    filename = f"gst_summary_{date_str}"

    if format_type == 'csv':
        # CSV export of B2B invoices followed by HSN and GSTR-3B summaries
        headers = ["Section", "Invoice / HSN", "Date", "Customer / Description", "GSTIN / UQC", "Taxable Value", "CGST", "SGST", "IGST", "Total Amount"]
        rows = []
        for inv in gst_result.b2b_invoices:
            rows.append(["GSTR-1 B2B", inv['invoice_no'], inv['invoice_date'], inv['customer_name'], inv['customer_gstin'], inv['taxable_value'], inv['cgst_amount'], inv['sgst_amount'], inv['igst_amount'], inv['grand_total']])
        for h in gst_result.hsn_summary:
            rows.append(["GSTR-1 HSN", h['hsn_code'], "", h['description'], h['uqc'], h['taxable_value'], h['cgst_amount'], h['sgst_amount'], h['igst_amount'], h['total_value']])
        for cn in gst_result.credit_notes:
            rows.append(["Credit Note", cn['credit_note_no'], cn['date'], cn['customer_name'], cn['customer_gstin'], cn['taxable_value'], cn['cgst_amount'], cn['sgst_amount'], cn['igst_amount'], -cn['amount']])

        totals = gst_result.totals
        totals_row = ["NET OUTWARD SUPPLIES", "", "", "", "", totals['net_taxable'], totals['net_cgst'], totals['net_sgst'], totals['net_igst'], totals['net_total']]
        return build_csv_response(filename, headers, rows, totals_row)

    elif format_type in ('excel', 'xlsx'):
        # Multi-sheet Excel: B2B, B2C, HSN, Credit Notes, GSTR-3B
        t = gst_result.totals

        # Sheet 1: B2B
        b2b_headers = ["Invoice No", "Date", "Customer Name", "Customer GSTIN", "Place of Supply", "Reverse Charge", "Taxable Value", "CGST", "SGST", "IGST", "Total Tax", "Invoice Total"]
        b2b_rows = [[r['invoice_no'], r['invoice_date'], r['customer_name'], r['customer_gstin'], r['place_of_supply'], r['reverse_charge'], r['taxable_value'], r['cgst_amount'], r['sgst_amount'], r['igst_amount'], r['total_tax'], r['grand_total']] for r in gst_result.b2b_invoices]
        b2b_totals = ["TOTAL B2B", "", f"{len(b2b_rows)} invoices", "", "", "", t['b2b_taxable'], t['b2b_cgst'], t['b2b_sgst'], t['b2b_igst'], t['b2b_cgst'] + t['b2b_sgst'] + t['b2b_igst'], t['b2b_total']]

        # Sheet 2: B2C
        b2c_headers = ["Invoice No", "Date", "Customer Name", "Place of Supply", "Taxable Value", "CGST", "SGST", "IGST", "Total Tax", "Invoice Total"]
        b2c_rows = [[r['invoice_no'], r['invoice_date'], r['customer_name'], r['place_of_supply'], r['taxable_value'], r['cgst_amount'], r['sgst_amount'], r['igst_amount'], r['total_tax'], r['grand_total']] for r in gst_result.b2c_invoices]
        b2c_totals = ["TOTAL B2C", "", f"{len(b2c_rows)} invoices", "", t['b2c_taxable'], t['b2c_cgst'], t['b2c_sgst'], t['b2c_igst'], t['b2c_cgst'] + t['b2c_sgst'] + t['b2c_igst'], t['b2c_total']]

        # Sheet 3: HSN
        hsn_headers = ["HSN Code", "Description", "UQC", "Total Quantity", "Taxable Value", "CGST", "SGST", "IGST", "Total Tax", "Total Value"]
        hsn_rows = [[h['hsn_code'], h['description'], h['uqc'], h['total_quantity'], h['taxable_value'], h['cgst_amount'], h['sgst_amount'], h['igst_amount'], h['total_tax'], h['total_value']] for h in gst_result.hsn_summary]
        hsn_tax_tot = sum((h['total_tax'] for h in gst_result.hsn_summary), Decimal('0.00'))
        hsn_totals = ["TOTAL HSN", f"{len(hsn_rows)} entries", "", sum((h['total_quantity'] for h in gst_result.hsn_summary), Decimal('0.00')), t['gross_taxable'], t['gross_cgst'], t['gross_sgst'], t['gross_igst'], hsn_tax_tot, t['gross_total']]

        # Sheet 4: Credit Notes
        cn_headers = ["Credit Note No", "Date", "Against Invoice", "Customer Name", "Customer GSTIN", "Reason", "Taxable Value", "CGST", "SGST", "IGST", "Credit Amount"]
        cn_rows = [[cn['credit_note_no'], cn['date'], cn['invoice_no'], cn['customer_name'], cn['customer_gstin'], cn['reason'], cn['taxable_value'], cn['cgst_amount'], cn['sgst_amount'], cn['igst_amount'], cn['amount']] for cn in gst_result.credit_notes]
        cn_totals = ["TOTAL CREDITS", "", f"{len(cn_rows)} credit notes", "", "", "", t['gross_taxable'] - t['net_taxable'], t['gross_cgst'] - t['net_cgst'], t['gross_sgst'] - t['net_sgst'], t['gross_igst'] - t['net_igst'], t['total_credits']]

        # Sheet 5: GSTR-3B Summary
        g3b_headers = ["Section", "Supplies Description", "Taxable Value", "Integrated Tax (IGST)", "Central Tax (CGST)", "State/UT Tax (SGST)", "Cess", "Total Tax", "Grand Total"]
        g3b_rows = [
            ["3.1(a) Outward Taxable Supplies (Gross)", "Total Invoices billed in period", t['gross_taxable'], t['gross_igst'], t['gross_cgst'], t['gross_sgst'], Decimal('0.00'), t['gross_tax'], t['gross_total']],
            ["Less: Credit Notes / Returns", "Total Credit Notes issued in period", -(t['gross_taxable'] - t['net_taxable']), -(t['gross_igst'] - t['net_igst']), -(t['gross_cgst'] - t['net_cgst']), -(t['gross_sgst'] - t['net_sgst']), Decimal('0.00'), -(t['gross_tax'] - t['net_tax']), -t['total_credits']],
            ["Net Outward Supplies", "Audited Net Supplies for Tax Computation", t['net_taxable'], t['net_igst'], t['net_cgst'], t['net_sgst'], Decimal('0.00'), t['net_tax'], t['net_total']],
        ]
        g3b_totals = ["NET TAX PAYABLE", "", t['net_taxable'], t['net_igst'], t['net_cgst'], t['net_sgst'], Decimal('0.00'), t['net_tax'], t['net_total']]

        sheets = [
            {'title': 'GSTR-1 B2B', 'headers': b2b_headers, 'rows': b2b_rows, 'totals_row': b2b_totals, 'money_cols': [6, 7, 8, 9, 10, 11]},
            {'title': 'GSTR-1 B2C', 'headers': b2c_headers, 'rows': b2c_rows, 'totals_row': b2c_totals, 'money_cols': [4, 5, 6, 7, 8, 9]},
            {'title': 'GSTR-1 HSN', 'headers': hsn_headers, 'rows': hsn_rows, 'totals_row': hsn_totals, 'money_cols': [4, 5, 6, 7, 8, 9]},
            {'title': 'Credit Notes', 'headers': cn_headers, 'rows': cn_rows, 'totals_row': cn_totals, 'money_cols': [6, 7, 8, 9, 10]},
            {'title': 'GSTR-3B Summary', 'headers': g3b_headers, 'rows': g3b_rows, 'totals_row': g3b_totals, 'money_cols': [2, 3, 4, 5, 6, 7, 8]},
        ]
        return build_excel_response(filename, sheets)

    elif format_type == 'pdf':
        t = gst_result.totals
        headers = ["Invoice No", "Date", "Customer Name", "GSTIN", "Type", "Taxable", "CGST", "SGST", "IGST", "Total"]
        rows = []
        for inv in gst_result.b2b_invoices:
            rows.append([inv['invoice_no'], inv['invoice_date'], inv['customer_name'], inv['customer_gstin'], "B2B", inv['taxable_value'], inv['cgst_amount'], inv['sgst_amount'], inv['igst_amount'], inv['grand_total']])
        for inv in gst_result.b2c_invoices:
            rows.append([inv['invoice_no'], inv['invoice_date'], inv['customer_name'], "Unregistered", "B2C", inv['taxable_value'], inv['cgst_amount'], inv['sgst_amount'], inv['igst_amount'], inv['grand_total']])

        totals_row = ["NET TOTAL", "", f"{len(rows)} Invoices", "", "", t['net_taxable'], t['net_cgst'], t['net_sgst'], t['net_igst'], t['net_total']]

        extra_html = f"""
        <table style="margin-bottom: 8px;">
          <tr style="background-color: #BAC8DA;">
            <th colspan="2" style="background-color: #273958; color: white;">GSTR-3B Outward Taxable Supplies Summary</th>
          </tr>
          <tr>
            <td style="width: 70%;"><strong>Net Taxable Value</strong> (Invoices - Credit Notes)</td>
            <td class="text-right font-bold">₹{t['net_taxable']:,.2f}</td>
          </tr>
          <tr>
            <td>Central Tax (CGST)</td>
            <td class="text-right">₹{t['net_cgst']:,.2f}</td>
          </tr>
          <tr>
            <td>State / UT Tax (SGST)</td>
            <td class="text-right">₹{t['net_sgst']:,.2f}</td>
          </tr>
          <tr>
            <td>Integrated Tax (IGST)</td>
            <td class="text-right">₹{t['net_igst']:,.2f}</td>
          </tr>
          <tr class="totals-row">
            <td><strong>Net Invoice Total Realized</strong></td>
            <td class="text-right font-bold">₹{t['net_total']:,.2f}</td>
          </tr>
        </table>
        """
        return build_pdf_response(
            filename=filename,
            title="GST Outward Supplies Summary (GSTR-1 & GSTR-3B)",
            subtitle=f"Date Range: {gst_result.date_from or 'Beginning'} to {gst_result.date_to or 'Present'}",
            headers=headers,
            rows=rows,
            totals_row=totals_row,
            money_cols=[5, 6, 7, 8, 9],
            landscape=True,
            extra_sections_html=extra_html,
        )

    raise ValueError(f"Unsupported export format: {format_type}")


def export_sales_register(result, format_type: str) -> HttpResponse:
    """Export Sales Register in CSV, Excel, PDF, Tally XML, or Tally Excel."""
    filename = "sales_register"

    if format_type == 'tally_xml':
        return export_tally_sales_xml(result.invoices)
    if format_type == 'tally_excel':
        return export_tally_sales_excel(result.invoices)

    headers = ["Invoice No", "Date", "Customer Name", "GSTIN", "State", "Taxable Value", "CGST", "SGST", "IGST", "Total Amount"]
    rows = []
    for inv in result.invoices:
        rows.append([
            inv.invoice_no,
            inv.invoice_date,
            inv.customer_name,
            inv.customer_gstin or (inv.customer.gstin if inv.customer else ""),
            inv.customer_state,
            inv.taxable_total,
            inv.cgst_total,
            inv.sgst_total,
            inv.igst_total,
            inv.grand_total,
        ])

    tot = result.totals
    totals_row = [
        "TOTAL", "", f"{len(result.invoices)} Invoices", "", "",
        tot['gross_taxable'], tot['gross_cgst'], tot['gross_sgst'], tot['gross_igst'], tot['net_total']
    ]

    if format_type == 'csv':
        return build_csv_response(filename, headers, rows, totals_row)
    elif format_type in ('excel', 'xlsx'):
        sheets = [{
            'title': 'Sales Register',
            'headers': headers,
            'rows': rows,
            'totals_row': totals_row,
            'money_cols': [5, 6, 7, 8, 9],
        }]
        return build_excel_response(filename, sheets)
    elif format_type == 'pdf':
        return build_pdf_response(
            filename=filename,
            title="GST Sales Register",
            subtitle=f"Gross Supplies: ₹{tot['gross_total']} | Deductions: ₹{tot['total_credits']} | Net Sales: ₹{tot['net_total']}",
            headers=headers,
            rows=rows,
            totals_row=totals_row,
            money_cols=[5, 6, 7, 8, 9],
            landscape=True,
        )
    raise ValueError(f"Unknown format {format_type}")


def export_customer_sales(result: Dict[str, Any], format_type: str) -> HttpResponse:
    filename = "customer_wise_sales"
    headers = ["Customer Name", "State", "GSTIN", "Invoices", "Taxable Value", "CGST", "SGST", "IGST", "Gross Total", "Credits", "Net Sales"]
    rows = []
    for r in result['rows']:
        rows.append([
            r['name'], r['state'], r['gstin'], r['invoice_count'],
            r['taxable_total'], r['cgst_total'], r['sgst_total'], r['igst_total'],
            r['gross_total'], r['credits_total'], r['net_sales']
        ])
    tot = result['totals']
    totals_row = [
        "TOTAL", "", f"{tot['customer_count']} Customers", "",
        tot['total_taxable'], "", "", "", tot['total_gross'], tot['total_credits'], tot['total_net_sales']
    ]

    if format_type == 'csv':
        return build_csv_response(filename, headers, rows, totals_row)
    elif format_type in ('excel', 'xlsx'):
        sheets = [{'title': 'Customer Sales', 'headers': headers, 'rows': rows, 'totals_row': totals_row, 'money_cols': [4, 5, 6, 7, 8, 9, 10]}]
        return build_excel_response(filename, sheets)
    elif format_type == 'pdf':
        return build_pdf_response(filename, "Customer-wise Sales Report", f"Net Sales: ₹{tot['total_net_sales']}", headers, rows, totals_row, money_cols=[4, 5, 6, 7, 8, 9, 10], landscape=True)
    raise ValueError(f"Unknown format {format_type}")


def export_product_sales(result: Dict[str, Any], format_type: str) -> HttpResponse:
    filename = "product_wise_sales"
    headers = ["Product SKU", "Product Name", "Unit", "Quantity Sold", "Avg Rate", "Taxable Value", "Tax Amount", "Total Sales"]
    rows = []
    for r in result['rows']:
        rows.append([r['code'], r['name'], r['unit'], r['quantity_sold'], r['avg_rate'], r['taxable_value'], r['tax_amount'], r['line_total']])
    tot = result['totals']
    totals_row = ["TOTAL", f"{tot['product_count']} Products", "", tot['total_quantity'], "", tot['total_taxable'], tot['total_tax'], tot['total_sales']]

    if format_type == 'csv':
        return build_csv_response(filename, headers, rows, totals_row)
    elif format_type in ('excel', 'xlsx'):
        sheets = [{'title': 'Product Sales', 'headers': headers, 'rows': rows, 'totals_row': totals_row, 'money_cols': [4, 5, 6, 7]}]
        return build_excel_response(filename, sheets)
    elif format_type == 'pdf':
        return build_pdf_response(filename, "Product-wise Sales Report", f"Total Revenue: ₹{tot['total_sales']}", headers, rows, totals_row, money_cols=[4, 5, 6, 7])
    raise ValueError(f"Unknown format {format_type}")


def export_purchase_register(result: Dict[str, Any], format_type: str) -> HttpResponse:
    filename = "purchase_register"
    headers = ["Purchase No", "Supplier Invoice", "Date", "Supplier", "GSTIN", "Taxable Amount", "CGST", "SGST", "IGST", "Total Amount"]
    rows = []
    for p in result['rows']:
        rows.append([
            f"PO-{p.id}", p.supplier_invoice_no, p.date, p.supplier.name, p.supplier.gstin or "",
            p.taxable_amount, p.cgst_amount, p.sgst_amount, p.igst_amount, p.total_amount
        ])
    tot = result['totals']
    totals_row = ["TOTAL", "", f"{tot['count']} Purchases", "", "", tot['total_taxable'], tot['total_cgst'], tot['total_sgst'], tot['total_igst'], tot['total_amount']]

    if format_type == 'csv':
        return build_csv_response(filename, headers, rows, totals_row)
    elif format_type in ('excel', 'xlsx'):
        sheets = [{'title': 'Purchase Register', 'headers': headers, 'rows': rows, 'totals_row': totals_row, 'money_cols': [5, 6, 7, 8, 9]}]
        return build_excel_response(filename, sheets)
    elif format_type == 'pdf':
        return build_pdf_response(filename, "Purchase Register (Inward Supplies)", f"Total Purchases: ₹{tot['total_amount']}", headers, rows, totals_row, money_cols=[5, 6, 7, 8, 9], landscape=True)
    raise ValueError(f"Unknown format {format_type}")


def export_stock_summary(result: Dict[str, Any], format_type: str) -> HttpResponse:
    filename = "stock_summary"
    headers = ["Item Code", "Item Name", "Type", "Unit", "Opening", "Receipts", "Issues", "Adjustments", "Closing Balance"]
    rows = []
    for r in result['rows']:
        rows.append([
            r['code'], r['name'], r['type_display'], r['display_unit'],
            r['opening_display'], r['receipts_display'], r['issues_display'], r['adjustments_display'], r['closing_display']
        ])
    totals_row = ["TOTAL ITEMS", f"{result['item_count']} Items", "", "", "", "", "", "", ""]

    if format_type == 'csv':
        return build_csv_response(filename, headers, rows, totals_row)
    elif format_type in ('excel', 'xlsx'):
        sheets = [{'title': 'Stock Summary', 'headers': headers, 'rows': rows, 'totals_row': totals_row, 'money_cols': [4, 5, 6, 7, 8]}]
        return build_excel_response(filename, sheets)
    elif format_type == 'pdf':
        return build_pdf_response(filename, "Inventory Stock Summary", f"All-time real-time audit ledger | Items: {result['item_count']}", headers, rows, totals_row, money_cols=[4, 5, 6, 7, 8], landscape=True)
    raise ValueError(f"Unknown format {format_type}")


def export_stock_ledger(result: Dict[str, Any], format_type: str) -> HttpResponse:
    item_code = result['item'].code if result.get('item') else "item"
    filename = f"stock_ledger_{item_code}"
    headers = ["Date & Time", "Movement Type", "Source Document", "Batch No", "Rate", "Qty In", "Qty Out", "Running Balance", "Unit"]
    rows = []
    for m in result['movements']:
        rows.append([
            m['created_at'].strftime('%d-%m-%Y %H:%M'),
            m['movement_type'],
            m['source_label'],
            m['batch_no'] or "-",
            m['rate'] or "-",
            m['qty_in_display'] if m['qty_in'] > Decimal('0') else "-",
            m['qty_out_display'] if m['qty_out'] > Decimal('0') else "-",
            m['running_display'],
            result['display_unit'],
        ])
    totals_row = ["CLOSING", "", "", "", "", "", "", result['closing_display'], result['display_unit']]

    if format_type == 'csv':
        return build_csv_response(filename, headers, rows, totals_row)
    elif format_type in ('excel', 'xlsx'):
        sheets = [{'title': f'Ledger {item_code}'[:31], 'headers': headers, 'rows': rows, 'totals_row': totals_row, 'money_cols': [5, 6, 7]}]
        return build_excel_response(filename, sheets)
    elif format_type == 'pdf':
        return build_pdf_response(filename, f"Stock Ledger: {result['item'].name} ({item_code})", f"Opening: {result['opening_display']} {result['display_unit']} | Closing: {result['closing_display']} {result['display_unit']}", headers, rows, totals_row, money_cols=[5, 6, 7], landscape=True)
    raise ValueError(f"Unknown format {format_type}")


def export_production_report(result: Dict[str, Any], format_type: str) -> HttpResponse:
    filename = "production_report"
    headers = ["Item Code", "Material Name", "Unit", "Planned Qty", "Issued Qty", "Variance Qty", "Variance %", "Flagged Runs"]
    rows = []
    for m in result['materials_summary']:
        diff = m['issued_qty'] - m['planned_qty']
        rows.append([m['code'], m['name'], m['unit'], m['planned_qty'], m['issued_qty'], diff, f"{m['variance_percent']}%", m['flagged_count']])
    tot = result['totals']
    totals_row = ["TOTAL RUNS", f"{tot['total_runs']} Runs ({tot['total_batches']} Batches)", "", f"Expected: {tot['total_expected_output']}", f"Good: {tot['total_good_output']}", f"Yield: {tot['overall_yield_variance']}%", "", f"Overheads: ₹{tot['total_overheads']}"]

    if format_type == 'csv':
        return build_csv_response(filename, headers, rows, totals_row)
    elif format_type in ('excel', 'xlsx'):
        sheets = [{'title': 'Production Materials', 'headers': headers, 'rows': rows, 'totals_row': totals_row, 'money_cols': [3, 4, 5]}]
        return build_excel_response(filename, sheets)
    elif format_type == 'pdf':
        return build_pdf_response(filename, "Production & Material Variance Report", f"Yield Variance: {tot['overall_yield_variance']}% | Overheads: ₹{tot['total_overheads']}", headers, rows, totals_row, money_cols=[3, 4, 5])
    raise ValueError(f"Unknown format {format_type}")


def export_collections_report(result: Dict[str, Any], format_type: str) -> HttpResponse:
    filename = "collections_report"
    headers = ["Payment ID", "Date", "Customer Name", "Mode", "Reference", "Invoice", "Amount"]
    rows = []
    for p in result['payments']:
        rows.append([
            f"PAY-{p.id}", p.date, p.customer.name, p.get_mode_display(),
            p.reference or "-", p.invoice.invoice_no if p.invoice else "On-Account", p.amount
        ])
    totals_row = ["TOTAL", "", f"{result['payment_count']} Payments", "", "", "", result['total_amount']]

    if format_type == 'csv':
        return build_csv_response(filename, headers, rows, totals_row)
    elif format_type in ('excel', 'xlsx'):
        sheets = [{'title': 'Collections', 'headers': headers, 'rows': rows, 'totals_row': totals_row, 'money_cols': [6]}]
        return build_excel_response(filename, sheets)
    elif format_type == 'pdf':
        return build_pdf_response(filename, "Customer Collections Report", f"Total Collected: ₹{result['total_amount']}", headers, rows, totals_row, money_cols=[6])
    raise ValueError(f"Unknown format {format_type}")


def export_outstanding_report(result: Dict[str, Any], format_type: str) -> HttpResponse:
    filename = "customer_outstanding"
    headers = ["Customer Name", "State", "GSTIN", "Total Invoiced", "Collected", "Credit Notes", "Net Outstanding"]
    rows = []
    for r in result['rows']:
        rows.append([r['name'], r['state'], r['gstin'], r['billed'], r['collected'], r['credits'], r['outstanding']])
    tot = result['totals']
    totals_row = ["TOTAL", "", f"{tot['customer_count']} Customers", tot['total_billed'], tot['total_collected'], tot['total_credits'], tot['total_outstanding']]

    if format_type == 'csv':
        return build_csv_response(filename, headers, rows, totals_row)
    elif format_type in ('excel', 'xlsx'):
        sheets = [{'title': 'Outstanding', 'headers': headers, 'rows': rows, 'totals_row': totals_row, 'money_cols': [3, 4, 5, 6]}]
        return build_excel_response(filename, sheets)
    elif format_type == 'pdf':
        return build_pdf_response(filename, "Customer Outstanding Balance Report", f"Total Receivables: ₹{tot['total_outstanding']}", headers, rows, totals_row, money_cols=[3, 4, 5, 6])
    raise ValueError(f"Unknown format {format_type}")


def export_ageing_report(result: Dict[str, Any], format_type: str) -> HttpResponse:
    filename = "customer_ageing"
    headers = ["Customer Name", "0-30 Days", "31-60 Days", "61-90 Days", "90+ Days", "Total Receivables"]
    rows = []
    for r in result['rows']:
        cust = r.customer if hasattr(r, 'customer') else r.get('customer')
        cust_name = cust.name if cust else (r.get('name') if isinstance(r, dict) else str(r))
        b0 = r.get('bucket_0_30') if isinstance(r, dict) else getattr(r, 'bucket_0_30', Decimal('0.00'))
        b1 = r.get('bucket_31_60') if isinstance(r, dict) else getattr(r, 'bucket_31_60', Decimal('0.00'))
        b2 = r.get('bucket_61_90') if isinstance(r, dict) else getattr(r, 'bucket_61_90', Decimal('0.00'))
        b3 = r.get('bucket_90_plus') if isinstance(r, dict) else getattr(r, 'bucket_90_plus', Decimal('0.00'))
        total_val = r.get('total') if isinstance(r, dict) else getattr(r, 'total', Decimal('0.00'))
        rows.append([cust_name, b0, b1, b2, b3, total_val])
    tot = result['totals']
    totals_row = ["TOTAL", tot['bucket_0_30'], tot['bucket_31_60'], tot['bucket_61_90'], tot['bucket_90_plus'], tot['total']]

    if format_type == 'csv':
        return build_csv_response(filename, headers, rows, totals_row)
    elif format_type in ('excel', 'xlsx'):
        sheets = [{'title': 'Ageing Report', 'headers': headers, 'rows': rows, 'totals_row': totals_row, 'money_cols': [1, 2, 3, 4, 5]}]
        return build_excel_response(filename, sheets)
    elif format_type == 'pdf':
        return build_pdf_response(filename, "Accounts Receivable Ageing Analysis", f"Total Outstanding: ₹{tot['total']}", headers, rows, totals_row, money_cols=[1, 2, 3, 4, 5])
    raise ValueError(f"Unknown format {format_type}")


def export_product_costing(result: Dict[str, Any], format_type: str) -> HttpResponse:
    filename = "product_costing"
    headers = ["Product SKU", "Product Name", "Good Output", "Material Cost", "Overhead Cost", "Total Cost", "Cost / Packet", "Selling Price", "Margin (₹)", "Margin %"]
    rows = []
    for p in result['products']:
        rows.append([
            p['product_code'], p['product_name'], p['total_good_packets'],
            p['total_material_cost'], p['total_overhead_cost'], p['total_cost'],
            p['cost_per_packet'], p['selling_price'], p['margin_amount'], f"{p['margin_percent']}%"
        ])
    totals_row = ["TOTAL PRODUCTS", f"{len(result['products'])} Products", "", "", "", "", "", "", "", ""]

    if format_type == 'csv':
        return build_csv_response(filename, headers, rows, totals_row)
    elif format_type in ('excel', 'xlsx'):
        sheets = [{'title': 'Product Costing', 'headers': headers, 'rows': rows, 'totals_row': totals_row, 'money_cols': [3, 4, 5, 6, 7, 8]}]
        return build_excel_response(filename, sheets)
    elif format_type == 'pdf':
        return build_pdf_response(filename, "Product Unit Costing and Margins", f"Batch valuations derived from ingredient ledgers", headers, rows, totals_row, money_cols=[3, 4, 5, 6, 7, 8], landscape=True)
    raise ValueError(f"Unknown format {format_type}")

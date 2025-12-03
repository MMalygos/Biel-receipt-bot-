# exporters.py

from io import BytesIO
import re

import pandas as pd
from openpyxl.styles import Font, PatternFill
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader


def df_to_excel_bytes(df: pd.DataFrame) -> bytes:
    """
    Full export: keep ALL columns from the internal DataFrame.
    """
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="FullData")
    output.seek(0)
    return output.getvalue()


def df_to_summary_excel_bytes(df: pd.DataFrame) -> bytes:
    """
    Company format summary.

    Columns:
      Receipt No. | Date (MM/DD/YYYY) | Description | Currency | Amount | Rate

    - Adds a Total row at the bottom.
    - Amount is numeric and formatted as $ x,xxx.yy.
    - Rows that likely need manual correction are shaded light red:
        * Vendor == 'Other'
        * or Date missing
        * or Amount missing
        * or Raw Text contains Chinese.
    """

    # Use existing Receipt No if present, otherwise 1..N
    if "Receipt No" in df.columns:
        receipt_no = df["Receipt No"]
    else:
        receipt_no = list(range(1, len(df) + 1))

    # Main rows (no total yet)
    summary = pd.DataFrame({
        "Receipt No.": receipt_no,
        "Date (MM/DD/YYYY)": df.get("Date", ""),
        "Description": df.get("Description", ""),
        "Currency": df.get("Currency", "USD"),
        "Amount": df.get("Amount", ""),
        "Rate": "",
    })

    # Flags for "needs check"
    flags = []
    for _, row in df.iterrows():
        vendor = row.get("Vendor", "")
        date = str(row.get("Date", "") or "").strip()
        amount = row.get("Amount", None)
        raw_text = row.get("Raw Text", "") or ""

        has_chinese = bool(re.search(r"[\u4e00-\u9fff]", raw_text))

        if vendor == "Other" or date == "" or pd.isna(amount) or has_chinese:
            flags.append(True)
        else:
            flags.append(False)

    # Total row
    total_amount = pd.to_numeric(df.get("Amount", 0), errors="coerce").fillna(0).sum()
    total_row = {
        "Receipt No.": "",
        "Date (MM/DD/YYYY)": "",
        "Description": "Total",
        "Currency": "USD",
        "Amount": total_amount,
        "Rate": "",
    }
    summary = pd.concat([summary, pd.DataFrame([total_row])], ignore_index=True)

    # Write with styling
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        summary.to_excel(writer, index=False, sheet_name="Summary")
        ws = writer.sheets["Summary"]

        # Column widths (tweak to your taste)
        col_widths = {
            "A": 11,  # Receipt No.
            "B": 16,  # Date
            "C": 38,  # Description
            "D": 10,  # Currency
            "E": 14,  # Amount
            "F": 10,  # Rate
        }
        for col, width in col_widths.items():
            ws.column_dimensions[col].width = width

        # Header bold
        for cell in ws[1]:
            cell.font = Font(bold=True)

        max_row = ws.max_row

        # Currency format for Amount column (E)
        for row_idx in range(2, max_row + 1):
            cell = ws[f"E{row_idx}"]
            if isinstance(cell.value, (int, float)):
                cell.number_format = '"$"#,##0.00'

        # Light red fill for rows that need check (exclude total row)
        light_red = PatternFill(start_color="FFFFCCCC", end_color="FFFFCCCC", fill_type="solid")
        max_col = ws.max_column
        for i, need_check in enumerate(flags, start=2):  # data row starts at 2
            if need_check:
                for col_idx in range(1, max_col + 1):
                    ws.cell(row=i, column=col_idx).fill = light_red

    output.seek(0)
    return output.getvalue()


def df_to_pdf_bytes(df: pd.DataFrame, images) -> bytes:
    """
    Create a PDF with ONE receipt image per page.
    Each page shows a small receipt number in the top-left corner
    matching the 'Receipt No.' in the Excel summaries.
    """
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    page_width, page_height = A4

    for idx, img in enumerate(images):
        if idx >= len(df):
            break

        receipt_no = df.iloc[idx].get("Receipt No", idx + 1)

        # Convert PIL image to reportlab-compatible
        img_buf = BytesIO()
        img.save(img_buf, format="PNG")
        img_buf.seek(0)
        rl_img = ImageReader(img_buf)

        # Max printable area
        margin = 40  # points
        max_w = page_width - 2 * margin
        max_h = page_height - 2 * margin - 20  # leave space for number

        orig_w, orig_h = img.size
        scale = min(max_w / orig_w, max_h / orig_h)
        new_w = orig_w * scale
        new_h = orig_h * scale

        x = (page_width - new_w) / 2
        y = (page_height - new_h) / 2 - 10

        # Draw small number in corner
        c.setFont("Helvetica", 10)
        c.drawString(margin, page_height - margin, str(receipt_no))

        # Draw image
        c.drawImage(rl_img, x, y, width=new_w, height=new_h)

        c.showPage()

    c.save()
    buffer.seek(0)
    return buffer.getvalue()
# parser.py

import re
from io import BytesIO
from datetime import datetime

import pdfplumber
import pandas as pd
from pdf2image import convert_from_bytes
from PIL import Image


# --------- Vendor mapping dictionary --------- #

VENDOR_RULES = [
    {
        "name": "Tesla Supercharging",
        "keywords_any": [
            "tesla supercharging",
            "tesla inc. 3500 deer creek road",
            "invoice tesla inc",
        ],
        "category": "Transport",
        "description": "Tesla charging",
    },
    {
        "name": "Uber",
        "keywords_any": [
            "uber trip",
            "your trip with uber",
            "receipt from uber",
            "thanks for riding with uber",
        ],
        "category": "Taxi",
        "description": "Uber ride",
    },
    {
        "name": "Caffe Macs",
        "keywords_any": [
            "caffe macs",
            "apple park visitor center",
            "apple park café",
        ],
        "category": "Meals",
        "description": "Caffe Macs (Apple Park)",
    },
    {
        "name": "Trip.com",
        "keywords_any": [
            "trip.com",
            "trip com booking no",
            "trip.com booking no",
        ],
        "category": "Airfare",
        "description": "Flight booking (Trip.com)",
    },
    {
        "name": "Marriott Hotel",
        "keywords_any": [
            "marriott",
            "courtyard marriott",
            "marriott bonvoy",
        ],
        "category": "Hotel",
        "description": "Hotel stay (Marriott)",
    },
    {
        "name": "Hyatt Hotel",
        "keywords_any": [
            "hyatt",
            "grand hyatt",
            "hyatt place",
        ],
        "category": "Hotel",
        "description": "Hotel stay (Hyatt)",
    },
    {
        "name": "FasTrak Toll",
        "keywords_any": [
            "fastrak",
            "toll tag",
            "bay area toll authority",
        ],
        "category": "Toll",
        "description": "Toll (FasTrak)",
    },
    {
        "name": "Apartment Rent / Utilities",
        "keywords_any": [
            "service address: boardwalk",
            "flora vista",
            "prometheus realpage",
            "residential rent",
        ],
        "category": "Rent / Utilities",
        "description": "Apartment Rent",
    },
    {
        "name": "Parking",
        "keywords_any": [
            "parking receipt",
            "parking fee",
            "parkwhiz",
            "parkmobile",
        ],
        "category": "Parking",
        "description": "Parking",
    },
    {
        "name": "Car Wash / Maintenance",
        "keywords_any": [
            "car wash",
            "oil change",
            "maintenance",
            "tire rotation",
        ],
        "category": "Car Maintenance",
        "description": "Car maintenance",
    },
]


# --------- Helpers: vendor / category / date / amount --------- #

def detect_vendor(text: str) -> str:
    """
    Use VENDOR_RULES to detect vendor name based on keywords.
    Returns a vendor name string, or 'Other' if nothing matches.
    """
    t = text.lower()
    for rule in VENDOR_RULES:
        for kw in rule.get("keywords_any", []):
            if kw.lower() in t:
                return rule["name"]
    return "Other"


def categorize(vendor: str) -> str:
    """
    Map vendor to category using VENDOR_RULES.
    Fallback: simple heuristics, then 'Other'.
    """
    for rule in VENDOR_RULES:
        if rule["name"] == vendor:
            return rule.get("category", "Other")

    v = vendor.lower()
    if "supercharging" in v or "uber" in v:
        return "Transport"
    if "hotel" in v:
        return "Hotel"
    if "rent" in v or "apartment" in v:
        return "Rent / Utilities"
    if "caffe" in v or "restaurant" in v or "cafe" in v:
        return "Meals"
    return "Other"


def build_description(vendor: str, text: str, filename: str) -> str:
    """
    Prefer a friendly description from VENDOR_RULES.
    Fallback: vendor name, otherwise filename.
    """
    for rule in VENDOR_RULES:
        if rule["name"] == vendor:
            desc = rule.get("description")
            if desc:
                return desc

    if vendor != "Other":
        return vendor
    return filename


def normalize_date_str(s: str) -> str:
    """
    Try to parse a date string in various formats and return MM/DD/YYYY.
    If parsing fails, return an empty string so the row is flagged as 'needs check'.
    """
    s = s.strip()
    if not s:
        return ""
    formats = [
        "%m/%d/%Y",
        "%m/%d/%y",
        "%d/%m/%Y",
        "%d/%m/%y",
        "%B %d, %Y",   # September 26, 2025
        "%b %d, %Y",   # Sep 26, 2025
        "%Y-%m-%d",    # 2025-09-26
        "%Y/%m/%d",    # 2025/09/19  ← Tesla style
    ]

    for fmt in formats:
        try:
            dt = datetime.strptime(s, fmt)
            return dt.strftime("%m/%d/%Y")
        except ValueError:
            continue

    return ""


def extract_date(text: str) -> str:
    """
    Find a date-like substring in the text and normalize it to MM/DD/YYYY.

    Priority:
      1) Lines containing 'Date of Event' (Tesla invoices).
      2) Any YYYY/MM/DD or YYYY-MM-DD.
      3) Other date patterns (MM/DD/YYYY, 'September 26, 2025', etc.)

    If nothing can be parsed, return "" so the row is highlighted.
    """
    # 1) Explicitly look for 'Date of Event ...'
    m = re.search(
        r"date of event[^0-9]*(\d{4}[/-]\d{2}[/-]\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        raw = m.group(1)
        normalized = normalize_date_str(raw)
        if normalized:
            return normalized

    # 2) Prefer full-year formats (YYYY/MM/DD or YYYY-MM-DD)
    for p in [
        r"(\d{4}/\d{2}/\d{2})",   # 2025/09/19
        r"(\d{4}-\d{2}-\d{2})",   # 2025-09-19
    ]:
        m = re.search(p, text)
        if m:
            raw = m.group(1)
            normalized = normalize_date_str(raw)
            if normalized:
                return normalized

    # 3) Other general patterns
    patterns = [
        r"(\d{1,2}/\d{1,2}/\d{2,4})",             # 10/01/2025, 9/1/2025
        r"([A-Za-z]{3,9}\s+\d{1,2},\s+\d{4})",    # September 26, 2025
    ]
    for p in patterns:
        m = re.search(p, text)
        if m:
            raw_date = m.group(1)
            normalized = normalize_date_str(raw_date)
            if normalized:
                return normalized

    return ""


def extract_amount(text: str):
    """
    Try to get the main amount:

      1) Prefer lines containing 'Total' or 'Amount Due'
         (e.g. 'AMOUNT DUE: 4,095.96').
      2) Fallback: highest amount on the page.

    Handles thousand separators like '4,095.96'.
    """
    money_pattern = r"\$?([0-9]{1,3}(?:,[0-9]{3})*\.[0-9]{2})"

    # 1) Look specifically for "Total" or "Amount Due"
    priority_amounts = []
    for m in re.finditer(
        rf"(?:Total|Amount\s*Due)[^0-9$]*{money_pattern}",
        text,
        flags=re.IGNORECASE,
    ):
        priority_amounts.append(m.group(1))

    def to_float(s: str) -> float:
        return float(s.replace(",", ""))

    if priority_amounts:
        try:
            nums = [to_float(a) for a in priority_amounts]
            return max(nums)
        except ValueError:
            pass

    # 2) Fallback: any money-looking number
    all_amounts = re.findall(money_pattern, text)
    if all_amounts:
        try:
            nums = [to_float(a) for a in all_amounts]
            return max(nums)
        except ValueError:
            return None

    return None


# --------- Core: one row per FILE --------- #

def process_pdf_file(file_bytes: bytes, trip_name: str, filename: str, receipt_no: int):
    """
    Process ONE PDF file as ONE receipt:
      - Convert all pages to images and stack vertically into ONE tall image
      - Combine text from all pages
    """
    # Convert all pages to images
    pil_pages = convert_from_bytes(file_bytes, dpi=200)

    # Stack pages vertically into one image
    if len(pil_pages) == 1:
        stacked_img = pil_pages[0].convert("RGB")
    else:
        widths, heights = zip(*(p.size for p in pil_pages))
        max_w = max(widths)
        total_h = sum(heights)
        stacked_img = Image.new("RGB", (max_w, total_h), "white")
        y_offset = 0
        for p in pil_pages:
            stacked_img.paste(p, (0, y_offset))
            y_offset += p.size[1]
        stacked_img = stacked_img.convert("RGB")

    # Collect text from all pages
    texts = []
    with pdfplumber.open(BytesIO(file_bytes)) as pdf:
        for page in pdf.pages:
            t = page.extract_text() or ""
            texts.append(t)
    full_text = "\n".join(texts)

    vendor = detect_vendor(full_text)
    date = extract_date(full_text)
    amount = extract_amount(full_text)
    category = categorize(vendor)
    description = build_description(vendor, full_text, filename)

    row = {
        "Receipt No": receipt_no,
        "File": filename,
        "Date": date,
        "Vendor": vendor,
        "Category": category,
        "Description": description,
        "Amount": amount,
        "Currency": "USD",
        "Project / Trip": trip_name,
        "Raw Text": full_text[:1000],
    }

    df = pd.DataFrame([row])
    return df, stacked_img, receipt_no + 1


def process_image_file(file_bytes: bytes, trip_name: str, filename: str, receipt_no: int):
    """
    Process ONE image file (png/jpg) as ONE receipt.
    (No OCR yet – will be marked as 'needs check' via Excel highlighting.)
    """
    img = Image.open(BytesIO(file_bytes)).convert("RGB")

    row = {
        "Receipt No": receipt_no,
        "File": filename,
        "Date": "",
        "Vendor": "Other",
        "Category": "Other",
        "Description": filename,
        "Amount": None,
        "Currency": "USD",
        "Project / Trip": trip_name,
        "Raw Text": "",
    }

    df = pd.DataFrame([row])
    return df, img, receipt_no + 1


def process_files(uploaded_files, trip_name: str = ""):
    """
    Entry point for app.py:
      - Accepts a list of UploadedFile (PDF/PNG/JPG)
      - Returns:
          df: one row per FILE, including 'Image Index' helper column
          images: list of PIL images, same order as they were created
    """
    all_dfs = []
    images = []
    receipt_no = 1
    image_index = 0  # track position of each image in the images list

    for uploaded in uploaded_files:
        filename = uploaded.name
        file_bytes = uploaded.read()
        lower = filename.lower()

        if lower.endswith(".pdf"):
            df_file, img_file, receipt_no = process_pdf_file(
                file_bytes=file_bytes,
                trip_name=trip_name,
                filename=filename,
                receipt_no=receipt_no,
            )
        else:
            df_file, img_file, receipt_no = process_image_file(
                file_bytes=file_bytes,
                trip_name=trip_name,
                filename=filename,
                receipt_no=receipt_no,
            )

        # Add index mapping to match rows ↔ images
        df_file["Image Index"] = image_index
        image_index += 1

        all_dfs.append(df_file)
        images.append(img_file)

    if all_dfs:
        df_all = pd.concat(all_dfs, ignore_index=True)
    else:
        df_all = pd.DataFrame()

    return df_all, images
# app.py

import streamlit as st
import pandas as pd

from parser import process_files
from exporters import (
    df_to_excel_bytes,
    df_to_summary_excel_bytes,
    df_to_pdf_bytes,
)

st.set_page_config(page_title="Receipt → Reimbursement Bot", layout="wide")
st.title("🧾 Receipt → Reimbursement Bot (v2 – 1 row per file, PDF output)")

# Initialise session state
if "df" not in st.session_state:
    st.session_state["df"] = None
    st.session_state["images"] = None


def sort_df_and_images(df: pd.DataFrame, images):
    """
    Sort rows by Date (MM/DD/YYYY) ascending, then File name.
    Reassign Receipt No = 1..N and reorder images accordingly.
    """
    df = df.copy()

    # Parse date column (in MM/DD/YYYY) to datetime; NaT for invalid/missing
    if "Date" in df.columns:
        df["_date_parsed"] = pd.to_datetime(
            df["Date"], errors="coerce", format="%m/%d/%Y"
        )
    else:
        df["_date_parsed"] = pd.NaT

    # If Image Index column exists, we sort by date but keep mapping to images
    if "Image Index" in df.columns:
        df = df.sort_values(["_date_parsed", "File"], na_position="last")
        order = df["Image Index"].tolist()
        images_sorted = [images[i] for i in order]
        df = df.drop(columns=["Image Index"])
    else:
        df = df.sort_values(["_date_parsed", "File"], na_position="last")
        images_sorted = images

    df = df.drop(columns=["_date_parsed"])

    # Reassign Receipt No sequentially in the sorted order
    df["Receipt No"] = range(1, len(df) + 1)
    df = df.reset_index(drop=True)

    return df, images_sorted


# ---- UI ----

uploaded_files = st.file_uploader(
    "Upload receipts (PDF / PNG / JPG)",
    type=["pdf", "png", "jpg", "jpeg"],
    accept_multiple_files=True,
)

trip_name = st.text_input("Trip / Project name", value="My Trip")

# Only re-process when button is clicked
if uploaded_files and st.button("Process receipts"):
    with st.spinner("Reading files and generating receipts..."):
        df_raw, images_raw = process_files(uploaded_files, trip_name=trip_name)
        df_sorted, images_sorted = sort_df_and_images(df_raw, images_raw)

    st.session_state["df"] = df_sorted
    st.session_state["images"] = images_sorted

# Always show results if we have them in session_state
if st.session_state["df"] is not None and st.session_state["images"] is not None:
    df = st.session_state["df"]
    images = st.session_state["images"]

    st.success(f"Generated {len(df)} rows (one per uploaded file).")
    st.dataframe(df)

    # 1) Full Excel – all internal columns
    excel_full = df_to_excel_bytes(df)
    st.download_button(
        "⬇️ Download Excel – FULL data",
        data=excel_full,
        file_name="Expenses_full.xlsx",
        mime=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
    )

    # 2) Summary Excel – company reimbursement format
    excel_summary = df_to_summary_excel_bytes(df)
    st.download_button(
        "⬇️ Download Excel – SUMMARY (for reimbursement)",
        data=excel_summary,
        file_name="Expenses_summary.xlsx",
        mime=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
    )

    # 3) PDF – one receipt image per page, with matching Receipt No
    pdf_bytes = df_to_pdf_bytes(df, images)
    st.download_button(
        "⬇️ Download PDF (receipts, 1 per page)",
        data=pdf_bytes,
        file_name="Receipts.pdf",
        mime="application/pdf",
    )
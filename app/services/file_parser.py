"""
File parser — reads CSV / XLSX into a normalized list of dicts.
Handles messy headers (multi-row headers, empty columns, Thai encoding).
"""

import os
import pandas as pd
from typing import Optional


UPLOAD_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)


def detect_header_row(df_raw: pd.DataFrame, max_scan: int = 10) -> int:
    """
    Scan the first N rows to find the best header row.
    Heuristic: the row with the most non-empty, unique, text-like values.
    """
    best_row = 0
    best_score = 0

    for i in range(min(max_scan, len(df_raw))):
        row = df_raw.iloc[i]
        values = [str(v).strip() for v in row if pd.notna(v) and str(v).strip()]
        unique_text = set()
        for v in values:
            # Skip pure numbers that look like data
            try:
                float(v.replace(",", "").replace(" ", ""))
                continue
            except ValueError:
                pass
            unique_text.add(v)

        score = len(unique_text)
        if score > best_score:
            best_score = score
            best_row = i

    return best_row


def parse_file(
    filepath: str,
    header_row: Optional[int] = None,
    encoding: str = "utf-8",
) -> tuple[list[str], list[dict], int]:
    """
    Parse CSV or XLSX file and return (columns, rows_as_dicts, total_rows).
    Auto-detects header row if not specified.
    """
    ext = os.path.splitext(filepath)[1].lower()

    # Read raw first to detect header
    try:
        if ext in (".xlsx", ".xls"):
            df_raw = pd.read_excel(filepath, header=None, nrows=15)
        else:
            # Try UTF-8 first, then TIS-620 (Thai), then latin-1
            for enc in [encoding, "utf-8-sig", "tis-620", "cp874", "latin-1"]:
                try:
                    df_raw = pd.read_csv(filepath, header=None, nrows=15, encoding=enc)
                    encoding = enc
                    break
                except (UnicodeDecodeError, UnicodeError):
                    continue
            else:
                df_raw = pd.read_csv(filepath, header=None, nrows=15, encoding="latin-1")
                encoding = "latin-1"
    except Exception as e:
        raise ValueError(f"Cannot read file: {e}")

    if header_row is None:
        header_row = detect_header_row(df_raw)

    # Now read the full file with the detected header
    try:
        if ext in (".xlsx", ".xls"):
            df = pd.read_excel(filepath, header=header_row)
        else:
            df = pd.read_csv(filepath, header=header_row, encoding=encoding)
    except Exception as e:
        raise ValueError(f"Cannot parse file with header row {header_row}: {e}")

    # Clean up column names
    columns = []
    for i, col in enumerate(df.columns):
        col_str = str(col).strip()
        if not col_str or col_str.startswith("Unnamed"):
            col_str = f"Column_{i + 1}"
        columns.append(col_str)
    df.columns = columns

    # Remove completely empty rows
    df = df.dropna(how="all")

    # Convert to list of dicts
    rows = []
    for _, row in df.iterrows():
        row_dict = {}
        for col in columns:
            val = row[col]
            if pd.isna(val):
                row_dict[col] = ""
            else:
                # Fix: numeric IDs like 10012128 get read as float 10012128.0
                # Convert integer-valued floats back to int string
                if isinstance(val, float) and val.is_integer():
                    row_dict[col] = str(int(val))
                else:
                    row_dict[col] = str(val).strip()
        rows.append(row_dict)

    return columns, rows, len(rows)


def get_sample_data(rows: list[dict], columns: list[str], n: int = 20) -> dict[str, list[str]]:
    """Extract sample values for each column (for column matching)."""
    sample = {}
    for col in columns:
        values = []
        for row in rows[:n]:
            v = row.get(col, "")
            if v:
                values.append(v)
        sample[col] = values
    return sample

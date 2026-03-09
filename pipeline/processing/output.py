"""
processing/output.py – CSV generation from a list of Institution objects.
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from models import Institution


def institutions_to_df(institutions: list[Institution]) -> pd.DataFrame:
    """Return a pandas DataFrame with the exact required CSV columns."""
    rows = [inst.to_csv_dict() for inst in institutions]
    if not rows:
        return pd.DataFrame(columns=Institution.CSV_COLUMNS)
    return pd.DataFrame(rows, columns=Institution.CSV_COLUMNS)


def save_csv(institutions: list[Institution], path: Path | str) -> Path:
    """Write *institutions* to a CSV file at *path* and return the resolved path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    df = institutions_to_df(institutions)
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def to_csv_bytes(institutions: list[Institution]) -> bytes:
    """Return a UTF-8-with-BOM CSV bytestring (for Streamlit download button)."""
    df = institutions_to_df(institutions)
    buf = io.StringIO()
    df.to_csv(buf, index=False, encoding="utf-8")
    return buf.getvalue().encode("utf-8-sig")

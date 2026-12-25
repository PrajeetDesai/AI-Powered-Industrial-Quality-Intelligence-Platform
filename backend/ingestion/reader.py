"""Reading uploaded files and suggesting a column mapping. The original bytes are stored untouched."""
from __future__ import annotations

import csv
import io
import re
import zipfile
from pathlib import Path

import pandas as pd

from backend.core.config import MAX_ROWS, MAX_UPLOAD_MB, ProcessConfig

EXTENSIONS = {".csv", ".xlsx", ".xlsm", ".xls"}
ID_ALIASES = {
    "batch_id": ["batch id", "batch", "batch no", "batch number", "lot", "lot id", "lot no", "lot number"],
    "timestamp": ["timestamp", "time", "datetime", "date time", "date", "ts", "reading time", "sample time"],
    "phase": ["phase", "stage", "step", "production phase", "operation"],
    "product": ["product", "product name", "material", "grade", "recipe", "sku"],
    "line": ["line", "production line", "equipment", "equipment id", "reactor", "machine", "vessel", "tank"],
}
MAX_COLUMNS = 500


class IngestionError(ValueError):
    """A problem the user can fix; its message is shown as is."""


def _check_content(data: bytes, ext: str) -> None:
    """The file must be what its ending says, and must not unpack to an unreasonable size."""
    zipped, old_excel = data[:4] == b"PK\x03\x04", data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    if not data.strip():
        raise IngestionError("The file is empty.")
    if ext == ".csv":
        if zipped or old_excel:
            raise IngestionError("This is an Excel workbook with the ending .csv. Rename it to .xlsx or .xls, or save it as CSV.")
        if b"\0" in data[:4096] and data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
            raise IngestionError("This is not a text file, so it cannot be a CSV.")
    elif ext == ".xls":
        if not old_excel:
            raise IngestionError("This is not an .xls workbook" + (". Rename it to .xlsx." if zipped else
                                 ". Some programs export text with this ending: open it in Excel and save it as .xlsx or CSV."))
    elif not zipped:
        raise IngestionError("The workbook is password-protected or in the old .xls format. Save it as .xlsx without a password." if old_excel else "This is not an Excel workbook.")
    else:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if "[Content_Types].xml" not in z.namelist():
                raise IngestionError("This is a ZIP archive, not an Excel workbook.")
            if sum(i.file_size for i in z.infolist()) > MAX_UPLOAD_MB * 10 * 1024 * 1024:
                raise IngestionError(f"The workbook unpacks to more than {MAX_UPLOAD_MB * 10} MB. Split it or save it as CSV.")


def _read_csv(data: bytes) -> pd.DataFrame:
    """Every value stays text here, so batch IDs such as 000123 or 24E01 keep their exact spelling. Numbers are parsed during validation."""
    for enc in ("utf-16", "utf-8-sig", "cp1252") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise IngestionError("The CSV is neither UTF-8 nor Windows-1252 encoded.")
    try:
        sep = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|").delimiter
    except csv.Error:
        sep = ","
    df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str)
    if sep != ",":
        for c in df.columns:  # 7,25 or 1.013,25 as written in many European exports
            sample = df[c].dropna().head(1000).str.strip()
            if sample.str.contains(",", regex=False).any() and sample.str.fullmatch(r"[-+]?(\d{1,3}(\.\d{3})+|\d*)(,\d+)?").all():
                df[c] = df[c].str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
    return df


def read_table(data: bytes, ext: str) -> pd.DataFrame:
    """The first sheet or the whole CSV. attrs["sheets"] lists the sheets of a workbook."""
    if ext not in EXTENSIONS:
        raise IngestionError(f"Unsupported file type '{ext}'. Upload CSV or Excel ({', '.join(sorted(EXTENSIONS))}).")
    try:
        _check_content(data, ext)
        if ext == ".csv":
            df = _read_csv(data)
        else:
            with pd.ExcelFile(io.BytesIO(data)) as book:
                df = book.parse(0)
                df.attrs["sheets"] = [str(s) for s in book.sheet_names]
    except IngestionError:
        raise
    except Exception as exc:
        raise IngestionError(f"The file could not be read: {exc}") from exc
    df.columns = [str(c).strip() for c in df.columns]
    df = df.dropna(how="all")  # keeps the index, so reported row numbers still match the file
    if df.empty or not len(df.columns):
        raise IngestionError("The file has no data rows.")
    if len(df) > MAX_ROWS or len(df.columns) > MAX_COLUMNS:
        raise IngestionError(f"The file has {len(df):,} rows and {len(df.columns)} columns. The limit is {MAX_ROWS:,} rows and {MAX_COLUMNS} columns.")
    if len(set(df.columns)) != len(df.columns):
        raise IngestionError("The file has duplicate column names.")
    return df


def read_path(path: str) -> pd.DataFrame:
    p = Path(path)
    if not p.exists():
        raise IngestionError("The stored original file is missing.")
    return read_table(p.read_bytes(), p.suffix.lower())


def _norm(s: str) -> str:
    s = re.sub(r"[\(\[].*?[\)\]]", " ", str(s))  # drop units such as "(°C)"
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def suggest_mapping(columns: list[str], cfg: ProcessConfig) -> dict:
    """Exact alias matches only: a wrong guess is worse than leaving a column for the user to map."""
    free = {_norm(c): c for c in reversed(columns)}

    def take(key: str, label: str, aliases: list[str]) -> str | None:
        for a in (key, label, *aliases):
            if (hit := free.pop(_norm(a), None)) is not None:
                return hit
        return None

    out = {k: take(k, k, a) for k, a in ID_ALIASES.items()}
    out["sensors"] = {k: c for k, d in cfg.sensors.items() if (c := take(k, d.label, d.aliases))}
    out["targets"] = {k: c for k, d in cfg.targets.items() if (c := take(k, d.label, d.aliases))}
    out["phase_map"] = {}
    out["dayfirst"] = False
    return out

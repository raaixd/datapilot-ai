"""
Tabular file loading -- CSV and Excel.

A single entry point (`load_tabular_file`) is shared by the API upload
endpoint, the ingestion pipeline, the Lambda processor and the CLI demo, so
every surface handles file types identically and gives the same errors.
`.xls` (legacy binary Excel) needs the optional `xlrd` package; without it
a clear MissingOptionalDependencyError is raised.
"""

from __future__ import annotations

import logging
import re
import warnings
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = (".csv", ".xlsx", ".xls")
SUPPORTED_ARCHIVE_EXTENSIONS = (".zip",)

# Tried in order for CSV decoding. utf-8-sig handles both plain UTF-8 and a
# leading BOM transparently. cp1252 (Windows-1252) is the most common
# legacy encoding for CSVs exported from older Windows/Excel setups and
# will successfully decode many files utf-8-sig rejects. Deliberately does
# NOT fall all the way to latin-1/ISO-8859-1 as a final catch-all: that
# encoding defines every byte value and therefore never raises a decode
# error, which means genuinely binary/non-text input would "succeed" and
# silently produce garbage rows instead of a clear rejection -- a false
# success is worse here than an honest failure.
_CSV_ENCODING_FALLBACKS = ("utf-8-sig", "cp1252")


class UnsupportedFileTypeError(ValueError):
    pass


class MissingOptionalDependencyError(ImportError):
    pass


def load_tabular_file(file_or_path, filename: str) -> pd.DataFrame:
    """Load a CSV or Excel file into a DataFrame.

    `file_or_path` may be a path/str, bytes, or any file-like object.
    `filename` is used only to determine the format from its extension.
    """
    if isinstance(file_or_path, (bytes, bytearray)):
        import io

        file_or_path = io.BytesIO(file_or_path)

    suffix = Path(filename).suffix.lower()

    if suffix == ".csv":
        if _looks_binary(file_or_path):
            raise ValueError(_NOT_TEXT)
        return normalize_column_names(_load_csv_with_encoding_fallback(file_or_path, filename))

    if suffix in (".xlsx", ".xls"):
        engine = "openpyxl" if suffix == ".xlsx" else "xlrd"
        try:
            return normalize_column_names(pd.read_excel(file_or_path, engine=engine))
        except ImportError as exc:
            raise MissingOptionalDependencyError(
                f"Reading '{suffix}' files requires the '{engine}' package. Install it with `pip install {engine}`."
            ) from exc
        except ValueError as exc:
            # pandas raises ValueError for a corrupt/unrecognized workbook
            raise ValueError("This doesn't look like a valid Excel workbook. Try opening and re-saving it.") from exc

    raise UnsupportedFileTypeError(
        f"Unsupported file type '{suffix}' for '{filename}'. Supported: {', '.join(SUPPORTED_EXTENSIONS)}."
    )


def normalize_column_names(df: pd.DataFrame) -> pd.DataFrame:
    """Give every column a usable, unique name.

    SQLite identifiers are case-insensitive, so `Region` and `region` would
    collide when the frame is loaded into the analytical database -- the
    dataset would appear READY and then fail on every question. Blank and
    `Unnamed: N` headers (pandas' placeholder for an empty header cell) get
    a positional name instead.
    """
    seen: set[str] = set()
    names: list[str] = []
    for position, raw in enumerate(df.columns, start=1):
        name = " ".join(str(raw).split())
        if not name or name.lower().startswith("unnamed:"):
            name = f"column_{position}"
        candidate, suffix = name, 2
        while candidate.lower() in seen:
            candidate = f"{name}_{suffix}"
            suffix += 1
        seen.add(candidate.lower())
        names.append(candidate)
    if names != [str(c) for c in df.columns]:
        df = df.copy()
        df.columns = names
    return df


# Separators tried when a CSV parses as a single column. Semicolons are the
# default in locales that use a decimal comma (most of Europe); tabs and
# pipes are common in exports.
_ALTERNATE_SEPARATORS = (";", "\t", "|")


def _parse_csv(file_or_path, encoding: str, sep: str = ",") -> pd.DataFrame:
    # index_col=False: without it pandas silently turns the leading field(s)
    # into the index whenever data rows have more fields than the header --
    # e.g. an export with a trailing comma on every row ("1,2,") would shift
    # every value one column to the left. With it, a trailing empty field is
    # dropped, and genuinely extra fields raise instead of losing data.
    with warnings.catch_warnings():
        warnings.simplefilter("error", pd.errors.ParserWarning)
        try:
            return pd.read_csv(file_or_path, encoding=encoding, sep=sep, index_col=False)
        except pd.errors.ParserWarning as exc:
            raise pd.errors.ParserError(
                "some rows have more fields than the header row. Check for unquoted commas inside values."
            ) from exc


def _read_csv(file_or_path, encoding: str) -> pd.DataFrame:
    try:
        df = _parse_csv(file_or_path, encoding)
        header = str(df.columns[0]) if df.shape[1] == 1 else None
    except pd.errors.ParserError as exc:
        # "a;b" / "1,5;2": a semicolon file whose decimal commas make the
        # comma-separated read ragged. Retry with the header's separator.
        df, error = None, exc
        header = _first_line(file_or_path, encoding)
    if df is not None and header is None:
        return df
    for sep in _ALTERNATE_SEPARATORS:
        if sep in (header or ""):
            _rewind(file_or_path)
            df = _parse_csv(file_or_path, encoding, sep=sep)
            return _convert_decimal_comma_columns(df) if sep == ";" else df
    if df is None:
        raise error
    return df


def _first_line(file_or_path, encoding: str) -> str:
    _rewind(file_or_path)
    if isinstance(file_or_path, (str, Path)):
        with open(file_or_path, encoding=encoding, errors="replace") as handle:
            return handle.readline()
    raw = file_or_path.read(65536)
    if isinstance(raw, bytes):
        raw = raw.decode(encoding, errors="replace")
    return raw.splitlines()[0] if raw else ""


# "1,5" / "-1.234,56": a number written with a decimal comma (and optional
# dot thousands separators), as semicolon-separated exports from most of
# Europe are. Left as text, the generic numeric coercion in
# app/data/database.py would strip the comma as a thousands separator and
# read "1,5" as 15.
_DECIMAL_COMMA_NUMBER = re.compile(r"^-?\d{1,3}(?:\.\d{3})*,\d+$|^-?\d+,\d+$|^-?\d+$")


def _convert_decimal_comma_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Parse decimal-comma text columns of a semicolon-separated CSV as numbers."""
    for col in df.columns:
        if not (pd.api.types.is_object_dtype(df[col]) or pd.api.types.is_string_dtype(df[col])):
            continue
        values = df[col].dropna().astype(str).str.strip()
        if values.empty or not values.str.contains(",").any():
            continue
        if values.str.fullmatch(_DECIMAL_COMMA_NUMBER).all():
            normalized = df[col].astype("string").str.strip().str.replace(".", "", regex=False)
            df[col] = pd.to_numeric(normalized.str.replace(",", ".", regex=False), errors="coerce").astype("float64")
    return df


def _load_csv_with_encoding_fallback(file_or_path, filename: str) -> pd.DataFrame:
    last_decode_error: UnicodeDecodeError | None = None
    for attempt, encoding in enumerate(_CSV_ENCODING_FALLBACKS):
        try:
            df = _read_csv(file_or_path, encoding)
            if attempt > 0:
                logger.warning("'%s' was not valid UTF-8; successfully re-read using %s instead.", filename, encoding)
            return df
        except UnicodeDecodeError as exc:
            last_decode_error = exc
            _rewind(file_or_path)
            continue
        except pd.errors.EmptyDataError as exc:
            raise ValueError("The file has no header row or data.") from exc
        except pd.errors.ParserError as exc:
            raise ValueError(_describe_parser_error(exc)) from exc

    # Every encoding in the fallback chain failed to decode this file --
    # raise a clear, actionable error instead of the last raw UnicodeDecodeError.
    raise ValueError(_NOT_TEXT) from last_decode_error


_NOT_TEXT = "This doesn't look like a text CSV. Export it from your spreadsheet app as “CSV UTF-8” and try again."


def _describe_parser_error(exc: Exception) -> str:
    """Turn a pandas tokenizer error into something a person can act on."""
    message = str(exc)
    if "EOF inside string" in message:
        return "A quote mark is never closed, so the rows can't be split. Check for a stray \" in the file."
    line = re.search(r"Expected (\d+) fields in line (\d+), saw (\d+)", message)
    if line:
        expected, row, saw = line.groups()
        return f"Line {row} has {saw} values but the header has {expected}. Check for unquoted commas inside values."
    if "more fields than the header" in message:
        return "Some rows have more values than the header. Check for unquoted commas inside values."
    return "The rows don't line up with the header, so the file can't be read as a table."


def _looks_binary(file_or_path) -> bool:
    """NUL bytes never appear in a text CSV (in any encoding we read), but
    they're everywhere in images, PDFs and workbooks renamed to .csv."""
    if isinstance(file_or_path, (str, Path)):
        with open(file_or_path, "rb") as handle:
            head = handle.read(8192)
    else:
        _rewind(file_or_path)
        head = file_or_path.read(8192)
        _rewind(file_or_path)
    return isinstance(head, bytes) and b"\x00" in head


def _rewind(file_or_path) -> None:
    """If given a file-like object (as opposed to a path string), reset its
    read position so the next encoding attempt reads from the start again."""
    seek = getattr(file_or_path, "seek", None)
    if callable(seek):
        seek(0)


def load_tabular_archive(file_or_path, filename: str = "archive.zip") -> dict[str, pd.DataFrame]:
    """Load a .zip archive containing one or more CSV or Excel files.

    Returns a dict mapping sanitized table names to loaded DataFrames.
    Skips hidden/system metadata files (like __MACOSX) and subdirectories.
    """
    import io
    import zipfile

    tables: dict[str, pd.DataFrame] = {}
    try:
        with zipfile.ZipFile(file_or_path, "r") as z:
            for member_name in z.namelist():
                # Skip directories and hidden/system metadata files
                base_name = Path(member_name).name
                if member_name.endswith("/") or base_name.startswith((".", "__MACOSX")):
                    continue
                ext = Path(member_name).suffix.lower()
                if ext in SUPPORTED_EXTENSIONS:
                    data = z.read(member_name)
                    table_name = Path(member_name).stem
                    # Clean table name
                    table_name = "".join(ch if ch.isalnum() else "_" for ch in table_name).strip("_")
                    if not table_name:
                        table_name = "dataset"
                    df = load_tabular_file(io.BytesIO(data), member_name)
                    tables[table_name] = df
    except zipfile.BadZipFile as exc:
        raise ValueError(f"'{filename}' is not a valid zip archive.") from exc

    if not tables:
        raise ValueError(
            f"'{filename}' did not contain any valid CSV or Excel files ({', '.join(SUPPORTED_EXTENSIONS)})."
        )
    return tables

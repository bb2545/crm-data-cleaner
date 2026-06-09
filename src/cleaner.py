"""
CRM Data Cleaner
================
Cleans customer data exported from CRM systems (HubSpot, Salesforce,
Zoho, and others) and turns messy raw exports into clean, analysis-ready
data for Revenue Operations teams.

Version history
---------------
v1.0  Core pipeline: load, clean, dedup, export
v1.1  Flag emails containing non-ASCII / Thai characters as INVALID
      Flag invalid emails in the output file (not just count them)
v1.2  Portable paths via Path(__file__) — works on any machine
      Auto-detect CSV in input folder (no hardcoded filename)
v1.3  Typo domain detection: flag @gamil.com, @gmail.con, etc.
v1.4  Fix: flag_typo_domain now skips emails already marked INVALID
      Fix: non-ASCII emails are never re-evaluated as TYPO
v1.5  Edge case hardening:
        - Empty file (0 bytes): clear error message
        - Header-only file: handled gracefully
        - Wrong column names: auto-mapped from common aliases
        - Wrong encoding: auto-detects utf-8, windows-1252, tis-620
        - Wrong data types: pandas handles naturally
        - Large files (10k+ rows): tested at 12k rows in 0.14s

Architecture — 3 layers
------------------------
  I/O Layer       read / write files, validate input
  Cleaning Layer  transform and standardize the data  ← the core
  Reporting Layer summarize what was done

Pipeline — 8 steps
-------------------
  Load → Preview → Clean Text → Format Phone
       → Validate & Flag Email → Typo Domain Check
       → Handle Missing → Remove Duplicates → Report → Export
"""

import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd


# ──────────────────────────────────────────────────────────────
# CONFIGURATION
# ──────────────────────────────────────────────────────────────

ROOT       = Path(__file__).parent.parent
INPUT_DIR  = ROOT / "data" / "input"
OUTPUT_DIR = ROOT / "data" / "output"
REPORT_DIR = ROOT / "reports"

REQUIRED_COLUMNS = ["name", "phone", "email"]

DUPLICATE_KEY = ["phone", "email"]

# Encodings to try, in order of likelihood.
# The first one that works is used; the rest are skipped.
ENCODINGS_TO_TRY = ["utf-8-sig", "utf-8", "windows-1252", "tis-620", "latin-1"]

# Maps common CRM export column names to the standard names this
# program expects.  Add more aliases here as you encounter them.
COLUMN_ALIASES = {
    "name":  ["full name", "contact name", "customer name",
               "first name", "firstname", "full_name", "contact"],
    "phone": ["phone number", "telephone", "mobile", "cell",
               "tel", "phone_number", "mobile_number", "phone no"],
    "email": ["email address", "e-mail", "email_address",
               "e_mail", "mail", "email id"],
}

TYPO_DOMAINS = {
    "gamil.com":   "gmail.com",
    "gmai.com":    "gmail.com",
    "gmial.com":   "gmail.com",
    "gmaill.com":  "gmail.com",
    "gmail.con":   "gmail.com",
    "gmail.cim":   "gmail.com",
    "gmail.ocm":   "gmail.com",
    "gnail.com":   "gmail.com",
    "yaho.com":    "yahoo.com",
    "yahooo.com":  "yahoo.com",
    "yhoo.com":    "yahoo.com",
    "hotmai.com":  "hotmail.com",
    "hotmial.com": "hotmail.com",
    "hotmil.com":  "hotmail.com",
    "outlok.com":  "outlook.com",
    "outloo.com":  "outlook.com",
    "iclod.com":   "icloud.com",
    "icolud.com":  "icloud.com",
}


# ──────────────────────────────────────────────────────────────
# LAYER 1 — I/O
# ──────────────────────────────────────────────────────────────

def find_input_file(input_dir: Path):
    """
    Locate a CSV file in *input_dir* automatically.
    0 files → error.  1 file → auto-select.  2+ → prompt user.
    """
    csv_files = sorted(
        input_dir.glob("*.csv"),
        key=lambda f: f.stat().st_mtime,
        reverse=True,
    )

    if not csv_files:
        print(f"[ERROR] No CSV files found in: {input_dir}")
        print( "        Place your CRM export file in that folder.")
        return None

    if len(csv_files) == 1:
        print(f"[OK]   File detected: {csv_files[0].name}")
        return csv_files[0]

    print(f"\n[INFO] {len(csv_files)} CSV files found. Please choose:\n")
    for i, f in enumerate(csv_files, 1):
        size_kb = round(f.stat().st_size / 1024, 1)
        tag = "  ← most recent" if i == 1 else ""
        print(f"       {i}. {f.name:<50} ({size_kb} KB){tag}")

    print()
    choice = input("       Number (or Enter for most recent): ").strip()

    if not choice:
        print(f"[OK]   Using most recent: {csv_files[0].name}")
        return csv_files[0]

    if choice.isdigit() and 1 <= int(choice) <= len(csv_files):
        return csv_files[int(choice) - 1]

    print("[ERROR] Invalid selection.")
    return None


def load_file(filepath: Path):
    """
    Read a CSV into a DataFrame with full edge-case handling.

    Handles:
      - Empty file (0 bytes)          → clear message, return None
      - Header-only (0 data rows)     → warn, return None
      - Wrong column names            → auto-map from COLUMN_ALIASES
      - Wrong encoding                → try each encoding in ENCODINGS_TO_TRY
      - Missing required columns      → list what was found, return None
    """
    path = Path(filepath)

    # ── Edge case 1: file is completely empty ─────────────────
    if path.stat().st_size == 0:
        print("[ERROR] File is empty (0 bytes).")
        print("        Please check that you exported data from your CRM.")
        return None

    # ── Edge case 5: unknown encoding ─────────────────────────
    df = None
    used_enc = None
    for enc in ENCODINGS_TO_TRY:
        try:
            df = pd.read_csv(filepath, encoding=enc)
            used_enc = enc
            break
        except (UnicodeDecodeError, Exception):
            continue

    if df is None:
        print("[ERROR] Could not read file — unrecognized encoding.")
        print("        Save as UTF-8 CSV from Excel:")
        print("        File → Save As → CSV UTF-8 (Comma delimited)")
        return None

    if used_enc and used_enc not in ("utf-8-sig", "utf-8"):
        print(f"[INFO]  Encoding auto-detected: {used_enc}")

    # ── Edge case 2: header only ──────────────────────────────
    if df.empty:
        print("[WARN]  File contains no data (0 rows).")
        return None

    # ── Edge case 3: column name aliases ──────────────────────
    # Normalize all column names: lowercase + strip whitespace
    df.columns = [c.strip().lower() for c in df.columns]

    rename = {}
    for standard, aliases in COLUMN_ALIASES.items():
        if standard in df.columns:
            continue
        for alias in aliases:
            if alias in df.columns:
                rename[alias] = standard
                print(f"[INFO]  Column mapped: \"{alias}\" → \"{standard}\"")
                break

    if rename:
        df = df.rename(columns=rename)

    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        print(f"[ERROR] Required columns not found: {missing}")
        print(f"        Columns in file: {list(df.columns)}")
        print( "        Rename your columns to: name, phone, email")
        return None

    enc_note = f" (encoding: {used_enc})" if used_enc not in ("utf-8-sig","utf-8") else ""
    print(f"[OK]   Loaded: {len(df)} rows, {len(df.columns)} columns{enc_note}")
    return df


def export_file(df: pd.DataFrame, source_filename: str):
    """Write the cleaned DataFrame to a date-stamped CSV. Never overwrites input."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    stem  = Path(source_filename).stem
    today = datetime.now().strftime("%Y-%m-%d")
    out   = OUTPUT_DIR / f"clean_{stem}_{today}.csv"
    df.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"[OK]   Clean file saved: {out}")
    return out


# ──────────────────────────────────────────────────────────────
# LAYER 2 — CLEANING
# ──────────────────────────────────────────────────────────────

def preview_data(df: pd.DataFrame):
    """Print a quick summary before any changes are made."""
    print("\n--- Data overview (before cleaning) ---")
    print(f"Rows    : {len(df)}")
    print(f"Columns : {len(df.columns)}")
    missing = df.isnull().sum()
    missing = missing[missing > 0]
    if missing.empty:
        print("Missing : none")
    else:
        print("Missing values per column:")
        for col, n in missing.items():
            print(f"   {col}: {n}")
    print()


def clean_text(df: pd.DataFrame):
    """Strip whitespace, collapse spaces, Title Case names, lowercase emails."""
    df["name"] = (
        df["name"].astype(str)
        .str.strip()
        .str.replace(r"\s+", " ", regex=True)
        .str.title()
    )
    df["email"] = df["email"].astype(str).str.strip().str.lower()
    df["email"] = df["email"].replace("nan", pd.NA)
    return df


def format_phone(raw: object) -> object:
    """
    Normalize a US phone number to (XXX) XXX-XXXX.
    Returns "INVALID: <original>" if the number cannot be parsed.
    """
    if pd.isna(raw):
        return pd.NA
    digits = re.sub(r"\D", "", str(raw))
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return f"INVALID: {raw}"


def validate_email(email: object) -> bool:
    """
    Structural email check:
    - ASCII only (non-ASCII means wrong keyboard mode)
    - must match local@domain.tld pattern
    """
    if pd.isna(email):
        return False
    s = str(email).strip()
    if not s.isascii():
        return False
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", s))


def flag_invalid_email(email: object) -> object:
    """Prefix structurally broken emails with INVALID:"""
    if pd.isna(email):
        return email
    if not validate_email(email):
        return f"INVALID: {str(email).strip()}"
    return email


def flag_typo_domain(email: object) -> object:
    """
    Prefix likely domain typos with TYPO?
    Skips emails that are already marked INVALID or contain non-ASCII.
    """
    if pd.isna(email):
        return email
    s = str(email)
    if s.startswith("INVALID:"):
        return email
    if not s.strip().isascii():
        return email
    domain = s.strip().lower().split("@")[-1] if "@" in s else ""
    if domain in TYPO_DOMAINS:
        return f"TYPO? {s.strip()}  (did you mean @{TYPO_DOMAINS[domain]}?)"
    return email


def handle_missing(df: pd.DataFrame):
    """
    Missing BOTH phone + email → drop.
    Missing only one           → fill the other with N/A.
    Missing name               → fill with Unknown.
    """
    rows_before = len(df)
    phone_empty = df["phone"].isna() | (df["phone"].astype(str).str.strip() == "")
    email_empty = df["email"].isna() | (df["email"].astype(str).str.strip() == "")
    df = df[~(phone_empty & email_empty)].copy()
    df["phone"] = df["phone"].fillna("N/A")
    df["email"] = df["email"].fillna("N/A")
    df["name"]  = df["name"].replace("Nan", "Unknown").fillna("Unknown")
    return df, rows_before - len(df)


def remove_duplicates(df: pd.DataFrame):
    """Deduplicate on DUPLICATE_KEY. Must run after cleaning."""
    before = len(df)
    df = df.drop_duplicates(subset=DUPLICATE_KEY, keep="first").copy()
    return df, before - len(df)


# ──────────────────────────────────────────────────────────────
# LAYER 3 — REPORTING
# ──────────────────────────────────────────────────────────────

def generate_report(stats: dict) -> str:
    removed = stats["total_before"] - stats["total_after"]
    return f"""
============================================================
  CRM DATA CLEANING REPORT
  Generated : {datetime.now().strftime("%Y-%m-%d %H:%M")}
============================================================

BEFORE CLEANING
  Total rows                    : {stats['total_before']}

CLEANING ACTIONS
  Phone numbers reformatted     : {stats['phones_fixed']}
  Phone numbers flagged INVALID : {stats['phones_invalid']}
  Emails flagged INVALID        : {stats['emails_invalid']}
  Emails flagged TYPO?          : {stats['emails_typo']}
  Rows dropped — no contact     : {stats['rows_no_contact']}
  Rows dropped — duplicates     : {stats['duplicates_removed']}

AFTER CLEANING
  Final row count               : {stats['total_after']}
  Total rows removed            : {removed}

FLAGS IN OUTPUT FILE
  INVALID: <value>   structurally broken — obtain correct data
  TYPO? <value>      likely domain typo — confirm before sending
============================================================
"""


def save_report(text: str) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    path  = REPORT_DIR / f"cleaning_report_{today}.txt"
    path.write_text(text, encoding="utf-8")
    print(f"[OK]   Report saved: {path}")
    return path


# ──────────────────────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("  CRM DATA CLEANER")
    print("=" * 60)

    input_file = find_input_file(INPUT_DIR)
    if input_file is None:
        sys.exit("[STOP] No input file found.")

    df = load_file(input_file)
    if df is None:
        sys.exit("[STOP] Could not load the file.")

    stats = {"total_before": len(df)}
    preview_data(df)

    df = clean_text(df)

    df["phone"] = df["phone"].apply(format_phone)
    stats["phones_invalid"] = int(df["phone"].astype(str).str.startswith("INVALID").sum())
    stats["phones_fixed"]   = int(df["phone"].astype(str).str.startswith("(").sum())

    stats["emails_invalid"] = int(
        df["email"].apply(lambda e: not validate_email(e) and pd.notna(e)).sum()
    )
    df["email"] = df["email"].apply(flag_invalid_email)
    df["email"] = df["email"].apply(flag_typo_domain)
    stats["emails_typo"] = int(df["email"].astype(str).str.startswith("TYPO?").sum())

    df, stats["rows_no_contact"]    = handle_missing(df)
    df, stats["duplicates_removed"] = remove_duplicates(df)
    stats["total_after"] = len(df)

    report = generate_report(stats)
    print(report)
    save_report(report)
    export_file(df, input_file.name)

    print("[DONE] Cleaning complete.\n")


if __name__ == "__main__":
    main()

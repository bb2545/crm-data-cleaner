import pandas as pd
from src.cleaner import (
    clean_text,
    format_phone,
    validate_email,
    flag_invalid_email,
    flag_typo_domain,
    DUPLICATE_KEY,  
)
from src.hubspot_client import update_contact_with_retry
from datetime import datetime
from src.cleaner import REPORT_DIR   # reuse the same reports/ folder, don't redefine
from pathlib import Path 
def preview_data_stats(df: pd.DataFrame) -> dict:
    """
    Same logic as preview_data() in cleaner.py, but returns a dict
    instead of printing to console. This pipeline runs unattended
    every night, so there's no one watching the screen — the values
    get folded into the report instead.
    """
    missing = df.isnull().sum()
    missing = missing[missing > 0]
    return {
        "rows_before": len(df),
        "columns_before": len(df.columns),
        "missing_before": missing.to_dict(),
    }

def flag_duplicates(df: pd.DataFrame):
    """
    'IS duplicate?' step from the flowchart.

    Flags a row if it shares EITHER phone OR email with an earlier row.

    IMPORTANT: by this point in the pipeline, handle_missing() has
    already replaced missing values with the literal placeholder text
    "N/A" (for human-readable reports). Two contacts that are BOTH
    missing a phone/email would otherwise match on the string "N/A"
    and get falsely flagged as duplicates of each other — this is
    treated as missing again here, just for this comparison.
    """
    df = df.copy()

    email_check = df["email"].replace("N/A", pd.NA)
    phone_check = df["phone"].replace("N/A", pd.NA)

    dup_email = email_check.duplicated(keep="first") & email_check.notna()
    dup_phone = phone_check.duplicated(keep="first") & phone_check.notna()
    is_dup = dup_email | dup_phone

    df["needs_review"] = is_dup
    return df, int(is_dup.sum())


def clean_and_standardize(df: pd.DataFrame):
    """
    'Clean & standardize' step from the flowchart.
    Reuses Layer 2 functions from cleaner.py as-is — no changes
    to the original logic.
    """
    stats = {}

    df = clean_text(df)

    df["phone"] = df["phone"].apply(format_phone)
    stats["phones_invalid"] = int(df["phone"].astype(str).str.startswith("INVALID").sum())
    stats["phones_fixed"]   = int(df["phone"].astype(str).str.startswith("(").sum())

    stats["emails_invalid"] = int(
        df["email"].apply(lambda e: pd.notna(e) and not validate_email(e)).sum()
    )
    df["email"] = df["email"].apply(flag_invalid_email)
    df["email"] = df["email"].apply(flag_typo_domain)
    stats["emails_typo"] = int(df["email"].astype(str).str.startswith("TYPO?").sum())

    return df, stats

def update_all_contacts(api_key: str, df: pd.DataFrame) -> dict:
    """
    Loop through every row and update it in HubSpot, one at a time.
    Maps to "update record in hubspot" + "Check its still have record?"
    in the flowchart.

    A single contact failing all its retries does NOT stop the loop —
    it gets logged and the loop moves on to the next contact. This is
    the same principle as the retry logic one level down: one broken
    record must never take down the whole run.
    """
    results = []

    for _, row in df.iterrows():
        result = update_contact_with_retry(api_key, row["hubspot_id"], row.to_dict())
        results.append(result)

    succeeded = [r for r in results if r["status"] == "success"]
    failed    = [r for r in results if r["status"] == "failed"]

    return {
        "total_contacts": len(results),
        "updated_successfully": len(succeeded),
        "permanently_failed": len(failed),
        "failed_ids": [r["hubspot_id"] for r in failed],
    }

MINUTES_SAVED_PER_ISSUE = 2.5  # average time a sales rep spends manually
                                  # checking/fixing one flagged record
                                  # (dedup check, reformat, save)
def generate_summary_report(stats: dict) -> str:
    """
    Build a human-readable summary of one full pipeline run, combining
    stats from every stage: fetch, clean, duplicate-flagging, and the
    live HubSpot write-back. Mirrors generate_report() in cleaner.py,
    but also covers the HubSpot round-trip stages the original CLI
    tool never had.
    """
    issues_handled = (
        stats["phones_invalid"] + stats["emails_invalid"]
        + stats["emails_typo"] + stats["duplicate_count"]
    )
    minutes_saved = issues_handled * MINUTES_SAVED_PER_ISSUE

    return f"""
============================================================
  SELF-CLEANING CRM REPORT
  Generated : {datetime.now().strftime("%Y-%m-%d %H:%M")}
============================================================

CONTACTS PULLED FROM HUBSPOT
  Total contacts fetched          : {stats['rows_before']}

CLEANING ACTIONS
  Phone numbers reformatted       : {stats['phones_fixed']}
  Phone numbers flagged invalid   : {stats['phones_invalid']}
  Emails flagged invalid          : {stats['emails_invalid']}
  Emails flagged possible typo    : {stats['emails_typo']}
  Rows dropped - no contact info  : {stats['rows_dropped']}
  Contacts flagged for review     : {stats['duplicate_count']}

WRITTEN BACK TO HUBSPOT
  Updated successfully            : {stats['updated_successfully']}
  Permanently failed              : {stats['permanently_failed']}
  Failed contact IDs              : {stats['failed_ids']}

BUSINESS IMPACT
  Issues handled automatically    : {issues_handled}
  Estimated time saved            : {minutes_saved} minutes
                                     (at {MINUTES_SAVED_PER_ISSUE} min/issue — adjust to your data)
============================================================
"""


def save_summary_report(text: str) -> Path:
    """
    Same idea as save_report() in cleaner.py, but a different filename
    prefix (hubspot_sync_report_ vs cleaning_report_) so this doesn't
    collide with reports from the original CLI tool if both run on
    the same day.
    """
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    path = REPORT_DIR / f"hubspot_sync_report_{today}.txt"
    path.write_text(text, encoding="utf-8")
    print(f"[OK] Report saved: {path}")
    return path
import os
import requests
from dotenv import load_dotenv
from src.cleaner import handle_missing
from src.hubspot_client import fetch_all_contacts_from_hubspot
from src.pipeline import preview_data_stats, clean_and_standardize, flag_duplicates, update_all_contacts
from src.hubspot_client import update_contact_with_retry
from src.pipeline import generate_summary_report, save_summary_report
load_dotenv()                              # load values from the .env file
key = os.getenv("HUBSPOT_SERVICE_KEY")     # pull the key out (never hardcoded)

# Quick connection check: ask for up to 10 contacts to confirm the key/scope work
resp = requests.get(
    "https://api.hubapi.com/crm/v3/objects/contacts",
    headers={"Authorization": f"Bearer {key}"},
    params={"limit": 10},
    timeout=10,
)

print("Status code:", resp.status_code)                    # 200 = สำเร็จ
print("Contacts found:", len(resp.json().get("results", [])))



df = fetch_all_contacts_from_hubspot(key)
preview = preview_data_stats(df)
print("Preview:", preview)

df, clean_stats = clean_and_standardize(df)
print("Clean stats:", clean_stats)
print(df)

df, rows_dropped = handle_missing(df)
print("Rows dropped (no phone AND no email):", rows_dropped)

df, duplicate_count = flag_duplicates(df)
print("Duplicates flagged for review:", duplicate_count)
print(df[["hubspot_id", "name", "phone", "email", "needs_review"]])

# Test with the first row in the DataFrame we already cleaned
update_stats = update_all_contacts(key, df)


report_stats = {
    "rows_before": preview["rows_before"],
    "phones_fixed": clean_stats["phones_fixed"],
    "phones_invalid": clean_stats["phones_invalid"],
    "emails_invalid": clean_stats["emails_invalid"],
    "emails_typo": clean_stats["emails_typo"],
    "rows_dropped": rows_dropped,
    "duplicate_count": duplicate_count,
    "updated_successfully": update_stats["updated_successfully"],
    "permanently_failed": update_stats["permanently_failed"],
    "failed_ids": update_stats["failed_ids"],
}

report_text = generate_summary_report(report_stats)
print(report_text)
save_summary_report(report_text)
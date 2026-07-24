import time
import requests
import pandas as pd

MAX_RETRIES = 10   # matches "if try again less than 10 perminute" in the flowchart


def _contact_to_row(contact: dict) -> dict:
    """Convert one HubSpot contact into the row shape Layer 2 (cleaning) expects."""
    props = contact.get("properties", {})
    first = (props.get("firstname") or "").strip()
    last  = (props.get("lastname") or "").strip()
    full_name = f"{first} {last}".strip()

    return {
        "hubspot_id": contact.get("id"),
        "name":  full_name if full_name else None,
        "phone": props.get("phone"),
        "email": props.get("email"),
    }


def fetch_all_contacts_from_hubspot(api_key: str) -> pd.DataFrame:
    """
    Fetch all contacts from HubSpot, paging through until done.
    Retries up to MAX_RETRIES times on API errors, with a short
    delay between attempts. Maps to the "API Error or not?"
    diamond in the flowchart.
    """
    url = "https://api.hubapi.com/crm/v3/objects/contacts"
    headers = {"Authorization": f"Bearer {api_key}"}

    all_rows = []
    after = None
    retry_count = 0

    while True:
        params = {"limit": 100, "properties": "firstname,lastname,phone,email"}
        if after:
            params["after"] = after   # ask for the next page using the cursor

        try:
            resp = requests.get(url, headers=headers, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            retry_count = 0   # success -> reset the error counter

        except requests.exceptions.RequestException as e:
            retry_count += 1
            print(f"[WARN] API error: {e} (retry {retry_count}/{MAX_RETRIES})")
            if retry_count >= MAX_RETRIES:
                print("[ERROR] Max retries reached. Aborting fetch.")
                break
            time.sleep(2)   # brief delay before retrying, to avoid hammering the API
            continue

        for contact in data.get("results", []):
            all_rows.append(_contact_to_row(contact))

        after = data.get("paging", {}).get("next", {}).get("after")
        if not after:
            break   # no next page — done

    return pd.DataFrame(all_rows)
def _split_name(full_name: str):
    """
    Split a combined 'First Last' name back into firstname/lastname
    for writing to HubSpot. This must mirror the join done in
    _contact_to_row() at fetch time — otherwise a partial write
    corrupts the existing lastname (e.g. writing firstname="John Smith"
    while lastname stays "Smith" produces "John Smith Smith").
    """
    if not full_name or full_name == "Unknown":
        return full_name, ""
    parts = full_name.split(" ", 1)
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], parts[1]

def _clean_for_hubspot(value):
    """
    Strip any report-only placeholder that Layer 2 (cleaner.py) writes
    for human readability in a CSV/Excel report:
      - "N/A"              (missing field, from handle_missing)
      - "INVALID: ..."     (broken value, from flag_invalid_email /
                             format_phone)
      - "TYPO? ..."        (suspected domain typo, from flag_typo_domain)

    None of these belong in a live HubSpot field. Writing them creates
    corrupted data that gets re-fetched and re-processed on the next
    run — turning "N/A" into "INVALID: N/A" into something worse each
    time the pipeline runs.

    Returns None so the key is dropped entirely before sending to the
    API — PATCH only touches keys that are present in the payload.
    """
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    if text == "N/A" or text.startswith("INVALID:") or text.startswith("TYPO?"):
        return None
    return value

def update_one_contact(api_key: str, hubspot_id: str, row: dict) -> None:
    """
    Update a single HubSpot contact via PATCH.

    Cleaning and duplicate-flagging are independent concerns:

    - Cleaning (phone formatting, name/email standardization) is
      non-destructive and always safe, so it runs for every contact —
      including ones flagged as possible duplicates.
    - The needs_review flag only marks a contact for human attention.
      It never merges or deletes anything, so it doesn't need to block
      basic hygiene.

    needs_review is always written explicitly (True or False) so a
    stale True from an earlier run can clear itself once the contact
    is no longer flagged.

    Raises on failure (caller is responsible for retry logic).
    """
    url = f"https://api.hubapi.com/crm/v3/objects/contacts/{hubspot_id}"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    first, last = _split_name(row.get("name"))
    properties = {
        "firstname": first,
        "lastname": last,
        "phone": _clean_for_hubspot(row.get("phone")),
        "email": _clean_for_hubspot(row.get("email")),
    }
    # Drop keys whose value is None — PATCH only touches keys that are
    # present, so omitting one leaves that HubSpot field untouched.
    properties = {k: v for k, v in properties.items() if v is not None}

    # Always written, in both directions — False must be sent explicitly
    # or a stale True would never clear.
    properties["needs_review"] = bool(row.get("needs_review"))

    resp = requests.patch(url, headers=headers, json={"properties": properties}, timeout=10)
    resp.raise_for_status()



def update_contact_with_retry(api_key: str, hubspot_id: str, row: dict) -> dict:
    """
    Attempt to update one HubSpot contact, retrying on failure up to
    MAX_RETRIES times. Maps to "retry -> Count retry -> If retrycount
    more than 10 perminute" in the flowchart.

    Never raises — a single permanently-failing contact must not crash
    the whole nightly run (see: "1 record breaking must not break the
    whole system"). Returns a status dict instead, so the caller can
    log it and move on to the next contact.
    """
    retry_count = 0

    while True:
        try:
            update_one_contact(api_key, hubspot_id, row)
            return {
                "hubspot_id": hubspot_id,
                "status": "success",
                "retries": retry_count,
                "error": None,
            }

        except requests.exceptions.RequestException as e:
            retry_count += 1

            if retry_count >= MAX_RETRIES:
                print(f"[ERROR] Contact {hubspot_id} failed after {MAX_RETRIES} retries: {e}")
                return {
                    "hubspot_id": hubspot_id,
                    "status": "failed",
                    "retries": retry_count,
                    "error": str(e),
                }

            print(f"[WARN] Update failed for {hubspot_id}: {e} (retry {retry_count}/{MAX_RETRIES})")
            time.sleep(1)   # brief delay before retrying
# Self-Cleaning CRM

A HubSpot integration that keeps contact data clean automatically — no
manual exports, no one remembering to run a script. Built as an
evolution of a standalone CSV cleaning tool into a live, self-healing
CRM sync.

---

## 🔥 The problem

CRM data quality decays continuously. Sales reps, marketing forms, and
import jobs all add contacts with inconsistent phone formats, typo'd
email domains, and duplicate entries. The cost isn't abstract — it's
wasted outreach, broken automations, and pipeline reports built on bad
data.

The usual fix is a one-time cleanup: export to CSV, run a script,
re-import. That works once. Then the CRM starts collecting new mess the
moment someone stops watching it, because the fix depends on a human
remembering to run it.

## ✅ The solution

This project has two stages, and the second one exists specifically to
remove the "someone has to remember" problem.

**Stage 1 — CSV Cleaner (`src/cleaner.py`)**
A standalone Python tool that cleans CRM exports: normalizes phone
formats, validates and flags broken/typo'd emails, fills or drops
incomplete rows, and removes exact duplicates. Runs on demand against
any exported CSV.

**Stage 2 — Live HubSpot integration (`src/hubspot_client.py`,
`src/pipeline.py`)**
The same cleaning logic, now wired directly into HubSpot's API. Instead
of "export, clean, re-import," it runs on a schedule: pulls contacts
straight from HubSpot, cleans them, flags likely duplicates for human
review instead of deleting anything, and writes the fixes back — with
retry logic so one bad record never stops the whole run.

The cleaning rules didn't change between stages. Only the input/output
layer did — proof that the original tool was built with clear
separation of concerns, not as a one-off script.

## 📊 Business impact

Numbers from a real test run against 24 HubSpot contacts:

| Metric | Result |
|---|---|
| Contacts fetched from HubSpot | 24 |
| Phone numbers reformatted | 18 |
| Phone numbers flagged invalid | 2 |
| Rows dropped (no phone AND no email) | 2 |
| Contacts flagged for manual review (likely duplicates) | 2 |
| Written back to HubSpot successfully | 22 |
| Permanently failed after retries | 0 |
| Estimated manual cleanup time saved | 10 minutes |

At 2.5 minutes of manual review per flagged issue (checking, confirming,
and fixing a record by hand), this batch alone saved 10 minutes of sales
time. That number scales linearly with contact volume — and because the
sync runs on a schedule instead of "whenever someone remembers," data
quality never has a chance to silently degrade between cleanups.

## 🎬 Demo

[Watch the full walkthrough](https://youtu.be/aZopMos2yyc) — from a live
HubSpot contact list with real data issues, through a scheduled run, to
the same contact record showing a cleaned, reformatted phone number.

---

## Architecture

Each file has exactly one job. `cleaner.py` doesn't know HubSpot exists.
`hubspot_client.py` doesn't know what "clean" means. `pipeline.py` is the
only place that combines them, in the order the business logic requires
(clean before dedup-check, dedup-check before write-back).

```
┌─────────────────────────────────────────────────────────┐
│  cleaner.py                                             │
│  Reusable cleaning functions (Layer 2 + 3 from Stage 1) │
│  No knowledge of HubSpot — works on any DataFrame       │
└───────────────────────────┬─────────────────────────────┘
                            │  reused unchanged
┌───────────────────────────▼─────────────────────────────┐
│  pipeline.py                                            │
│  Orchestrates cleaning + API calls in the order the     │
│  flowchart defines                                      │
└─────────┬─────────────────────────────────┬─────────────┘
          │                                 │
┌─────────▼─────────────┐       ┌───────────▼─────────────┐
│  cleaner.py           │       │  hubspot_client.py      │
│  (cleaning logic)     │       │  fetch + update, with   │
│                       │       │  pagination and retry   │
└───────────────────────┘       └─────────────────────────┘

test_connection.py — entry point, the only file that actually runs
```

### Pipeline

```
Fetch (paginated, retries on API errors)
  → Preview stats
  → Clean & standardize (reuses Stage 1 logic unchanged)
  → Handle missing values
  → Flag likely duplicates (phone OR email match)
  → Write back to HubSpot, one record at a time, with retry
  → Generate summary report
```

> **Why cleaning runs before the duplicate check:**
> `(415) 555-0182` and `4155550182` are the same number. They must be
> normalized to the same format first, otherwise the duplicate check
> treats them as two different people.

### Error handling

- A single contact failing to update — even after retries — never stops
  the run. It's logged and the pipeline moves to the next contact.
- Likely duplicates are never auto-merged or deleted. They're flagged
  with a `Needs Review` checkbox in HubSpot so a human confirms before
  anything changes.
- Report-only placeholder text (`N/A`, `INVALID: ...`) generated for
  human-readable output is stripped before anything is written back to a
  live HubSpot field. Writing that text into a real CRM field would
  corrupt data that then gets re-fetched and gets worse on every
  subsequent run.

---

## Setup

```bash
pip install -r requirements.txt
```

Create a `.env` file in the project root:

```
HUBSPOT_SERVICE_KEY=your_key_here
```

The HubSpot Service Key needs these scopes:

- `crm.objects.contacts.read`
- `crm.objects.contacts.write`

You'll also need a custom Contact property in HubSpot:

- Label: `Needs Review` · internal name: `needs_review` · type: Single
  checkbox

Run:

```bash
python test_connection.py
```

A summary report is written to `reports/`.

---

## Project structure

```
self-cleaning-crm/
├── src/
│   ├── cleaner.py         ← Stage 1: reusable cleaning logic
│   ├── hubspot_client.py  ← Stage 2: all HubSpot API communication
│   └── pipeline.py        ← Stage 2: orchestration
├── tests/
│   └── test_cleaner.py
├── reports/               ← run summary reports
├── test_connection.py     ← entry point
├── .env                   ← API key (never committed)
├── .gitignore
├── README.md
└── requirements.txt
```

---

## Output flags

Two prefixes mark problem values so they're easy to find. These appear in
reports and console output — they are **stripped before writing back to
HubSpot**, never saved into a live CRM field.

| Prefix | Meaning | Recommended action |
|---|---|---|
| `INVALID: <value>` | Structurally broken — missing `@`, missing domain, or non-keyboard characters | Contact the customer for the correct value |
| `TYPO? <value> (did you mean @X?)` | Domain matches a known common typo | Confirm with the customer before sending |

---

## Known limitations and v2 roadmap

| Limitation | Notes |
|---|---|
| Duplicate detection matches on phone **or** email | Catches more real duplicates, but can false-flag two different people sharing an office line. Acceptable since flags are reviewed by a human, never auto-merged. |
| Name splitting is naive (`split(" ", 1)`) | Handles "First Last" correctly. A middle name lands in the last-name field (e.g. "Mary Jane Smith" → first: "Mary", last: "Jane Smith"). |
| Per-record API calls, not batch | HubSpot supports batch updates (100 records/call). Per-record was chosen deliberately here to keep granular per-contact error handling and retry. Batch is a planned v2 optimization for larger volumes. |
| Empty string vs null | An empty HubSpot field returns `""`, not null; it's treated as missing on read. v2: normalize both at fetch time. |
| Email typo detection covers ~20 common domains | Same list as Stage 1. v2: expanded domain list. |

| No post-write verification | Writes are confirmed only by HTTP success, not by re-fetching. A sample-based verification pass (e.g. re-fetch 10% of updated contacts) is a planned v2 safeguard, especially for boolean/flag fields that can silently go stale if a write path is missing (see bug history). |
---

## Version history

| Version | Change |
|---|---|
| v1.0 | Core CSV pipeline: load, clean, deduplicate, export |
| v1.1 | Flag non-ASCII / Thai characters in emails as `INVALID` |
| v1.2 | Portable paths via `Path(__file__)`; auto-detect CSV in input folder |
| v1.3 | Typo domain detection: flag `@gamil.com`, `@gmail.con`, etc. |
| v1.4 | Fix: `flag_typo_domain` skips emails already marked `INVALID`; non-ASCII emails no longer re-flagged as `TYPO?` |
| v1.5 | Edge-case hardening: empty file, header-only, column aliases, encoding auto-detect, large-file performance |
| **v2.0** | **Live HubSpot integration: scheduled fetch, clean, duplicate-flagging, safe write-back with retry, and automated reporting** |

---

## License

MIT

# CRM Data Cleaner

A focused Python tool that cleans customer data exported from CRM systems
(HubSpot, Salesforce, Zoho, and others) and turns messy raw exports into
clean, analysis-ready data for Revenue Operations teams.

---

## The problem it solves

CRM data is entered by many people over time — sales reps, marketing tools,
import jobs, web forms. The result is always the same: duplicate contacts,
phone numbers in a dozen different formats, broken email addresses, and
inconsistent names. This quietly costs teams money through wasted outreach,
failed automations, and inaccurate reporting.

This tool fixes the most common issues automatically and flags anything it
cannot safely resolve, so a human can review it rather than letting bad data
slip through unnoticed.

| Problem | What the cleaner does |
|---|---|
| Duplicate contacts | Detects and removes rows sharing the same phone + email |
| Inconsistent phone formats | Normalizes `+1`, parentheses, dots, dashes into one standard format |
| Structurally broken emails | Flags missing `@`, missing domain, non-ASCII characters |
| Likely email typos | Flags `@gamil.com`, `@gmail.con`, `@outlok.com`, etc. |
| Missing contact info | Keeps records with at least one channel; drops the rest |
| Inconsistent text | Strips whitespace, collapses spaces, standardizes letter case |

---

## Architecture

The code is organized into three layers, each with a single responsibility.
This makes it straightforward to test, extend, or swap out one layer without
touching the others.

```
┌─────────────────────────────────────────┐
│  I/O Layer                              │
│  read files, validate input, write CSV  │
└───────────────────┬─────────────────────┘
                    │
┌───────────────────▼─────────────────────┐
│  Cleaning Layer                         │
│  transform and standardize the data     │
└───────────────────┬─────────────────────┘
                    │
┌───────────────────▼─────────────────────┐
│  Reporting Layer                        │
│  summarize what was done                │
└─────────────────────────────────────────┘
```

### Pipeline

```
Load → Preview → Clean Text → Format Phone
     → Validate & Flag Emails → Typo Domain Check
     → Handle Missing → Remove Duplicates → Report → Export
```

> **Why cleaning runs before deduplication:**
> `(415) 555-0182` and `4155550182` are the same number.
> They must be normalized to the same format first, otherwise the
> deduplication step treats them as two different people.

---

## Quick start

```bash
# 1. Install the one dependency
pip install -r requirements.txt

# 2. Place your CRM export in the input folder
#    (any filename ending in .csv works)
cp your_export.csv data/input/

# 3. Run
python src/cleaner.py
```

The cleaned file is written to `data/output/` with today's date in the
filename. The original is never modified. A summary report is written to
`reports/`.

---

## Project structure

```
crm-data-cleaner/
├── data/
│   ├── input/          ← place your raw CRM export here
│   └── output/         ← cleaned files are written here
├── src/
│   └── cleaner.py      ← the tool
├── reports/            ← cleaning summary reports
├── README.md
└── requirements.txt
```

The tool uses `Path(__file__)` to resolve all paths relative to the script
itself, so it works correctly regardless of which directory you run it from
or which machine it runs on.

---

## Output file flags

Two prefixes appear in the output CSV to make problem rows easy to find
and filter in Excel or any spreadsheet tool:

| Prefix | Meaning | Recommended action |
|---|---|---|
| `INVALID: <value>` | Structurally broken — missing `@`, missing domain, or contains non-keyboard characters | Contact the customer to get the correct address |
| `TYPO? <value>  (did you mean @X?)` | Domain matches a known common typo | Confirm with the customer before sending |

Rows without either prefix have passed all validation checks.

---

## Example report

```
BEFORE CLEANING
  Total rows                    : 30

CLEANING ACTIONS
  Phone numbers reformatted     : 25
  Phone numbers flagged INVALID : 1
  Emails flagged INVALID        : 3
  Emails flagged TYPO?          : 2
  Rows dropped — no contact     : 2
  Rows dropped — duplicates     : 3

AFTER CLEANING
  Final row count               : 25
  Total rows removed            : 5
```

---

## Version history

| Version | Change |
|---|---|
| v1.0 | Core pipeline: load, clean, deduplicate, export |
| v1.1 | Flag non-ASCII / Thai characters in emails as `INVALID` |
| v1.2 | Portable paths via `Path(__file__)` — works on any machine; auto-detect CSV in input folder |
| v1.3 | Typo domain detection: flag `@gamil.com`, `@gmail.con`, etc. |
| v1.4 | Fix: `flag_typo_domain` now correctly skips emails already marked `INVALID`; non-ASCII emails no longer re-flagged as `TYPO?` |

---

## Known limitations and roadmap

| Limitation | Planned |
|---|---|
| Deduplication is exact-match on phone + email | **v2:** fuzzy name matching |
| Email typo detection covers ~20 common domains | **v2:** expanded domain list |
| `.con` typos that pass structural validation | **v2:** domain existence check |
| CSV only | **v2:** Excel (`.xlsx`) support |
| Command-line only | **v3:** web upload interface |

---

## License

MIT

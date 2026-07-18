"""
test_cleaner.py
===============
Unit tests for CRM Data Cleaner v1.5

Run with:    pytest tests/
Verbose:     pytest tests/ -v
Single test: pytest tests/ -v -k "test_format_phone"

Each test function checks "one function, one scenario".
If a test FAILS, it means something in cleaner.py is broken.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

# ── Tell Python where to find cleaner.py in src/ ──────────────
# The tests live in tests/, but the code lives in src/
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from cleaner import (
    flag_invalid_email,
    flag_typo_domain,
    format_phone,
    handle_missing,
    remove_duplicates,
    validate_email,
)


# ============================================================
# Tests for format_phone()
# Why this needs testing: it's the most complex function here —
# it accepts many input formats and must always produce the
# same standardized output.
# ============================================================

class TestFormatPhone:
    """Tests US phone number formatting"""

    def test_already_standard(self):
        """A number already in the correct format should stay unchanged"""
        assert format_phone("(415) 555-0182") == "(415) 555-0182"

    def test_digits_only(self):
        """10 plain digits, no parentheses or dashes"""
        assert format_phone("4155550182") == "(415) 555-0182"

    def test_dashes(self):
        """Number separated by dashes"""
        assert format_phone("415-555-0182") == "(415) 555-0182"

    def test_dots(self):
        """Number separated by dots"""
        assert format_phone("415.555.0182") == "(415) 555-0182"

    def test_spaces(self):
        """Number separated by spaces"""
        assert format_phone("415 555 0182") == "(415) 555-0182"

    def test_plus_1_prefix(self):
        """Leading +1 (US country code) must be stripped"""
        assert format_phone("+14155550182") == "(415) 555-0182"

    def test_plus_1_with_dashes(self):
        """+1 with dashes"""
        assert format_phone("+1-415-555-0182") == "(415) 555-0182"

    def test_too_short_flagged_invalid(self):
        """A number that's too short must be flagged INVALID"""
        result = format_phone("5550182")
        assert result.startswith("INVALID:")

    def test_nan_returns_nan(self):
        """A missing value (NaN) must return NaN, not a string"""
        result = format_phone(float("nan"))
        assert pd.isna(result)

    def test_text_flagged_invalid(self):
        """Text that isn't a phone number must be flagged INVALID"""
        result = format_phone("not-a-phone")
        assert result.startswith("INVALID:")


# ============================================================
# Tests for validate_email()
# Why this needs testing: it has multiple layers of logic
# (ASCII check + regex). A real bug found in production was
# non-ASCII characters passing validation.
# ============================================================

class TestValidateEmail:
    """Tests email format validation"""

    def test_valid_email(self):
        """A normal email must pass"""
        assert validate_email("john@acme.com") is True

    def test_valid_subdomain(self):
        """Email with a subdomain"""
        assert validate_email("john@mail.acme.com") is True

    def test_missing_at(self):
        """Missing @ must fail"""
        assert validate_email("johngmail.com") is False

    def test_missing_domain(self):
        """Has @ but no domain"""
        assert validate_email("john@") is False

    def test_missing_local(self):
        """Missing the local part"""
        assert validate_email("@gmail.com") is False

    def test_missing_tld(self):
        """Missing a TLD, e.g. .com"""
        assert validate_email("john@gmail") is False

    def test_nan_is_invalid(self):
        """NaN must fail"""
        assert validate_email(float("nan")) is False

    def test_non_ascii_is_invalid(self):
        """
        Thai characters in an email = a typing mistake = invalid.
        This is a real bug found in production data.
        Example: natwuฒ.buญrat@gmail.com
        """
        assert validate_email("natwuฒ.buญrat@gmail.com") is False

    def test_non_ascii_with_valid_structure_is_invalid(self):
        """
        Even with a valid structure (has @ and .), Thai characters
        still make it invalid — validate_email must catch this.
        """
        assert validate_email("user@gมail.com") is False

    def test_all_caps_is_valid(self):
        """ALL CAPS is still a valid email (just not pretty)"""
        assert validate_email("JOHN@GMAIL.COM") is True


# ============================================================
# Tests for flag_typo_domain()
# Why this needs testing: a real bug was found where a
# non-ASCII email got flagged as TYPO? instead of INVALID.
# ============================================================

class TestFlagTypoDomain:
    """Tests detection of likely domain typos"""

    def test_gmail_typo(self):
        """gamil.com must be flagged"""
        result = flag_typo_domain("john@gamil.com")
        assert result.startswith("TYPO?")
        assert "gmail.com" in result

    def test_gmail_con_typo(self):
        """.con instead of .com must be flagged"""
        result = flag_typo_domain("john@gmail.con")
        assert result.startswith("TYPO?")

    def test_correct_domain_unchanged(self):
        """A correct domain must be left untouched"""
        assert flag_typo_domain("john@gmail.com") == "john@gmail.com"

    def test_apple_me_com_unchanged(self):
        """
        @me.com is a legitimate Apple email domain —
        it must never be flagged as a TYPO.
        """
        assert flag_typo_domain("user@me.com") == "user@me.com"

    def test_skips_already_invalid(self):
        """
        BUG FIX TEST — a real bug found in customer data.
        An email already prefixed with INVALID: must not be
        re-flagged as TYPO? on top of that.

        If this test fails, the bug is back!
        """
        already_invalid = "INVALID: yupin.aiprpฝ@yahoo.com"
        result = flag_typo_domain(already_invalid)
        assert result == already_invalid
        assert not result.startswith("TYPO?")

    def test_non_ascii_email_unchanged(self):
        """
        BUG FIX TEST — an email containing Thai characters
        must not be flagged as TYPO? (already handled by
        validate_email).
        """
        thai_email = "natwuฒ@gmail.com"
        result = flag_typo_domain(thai_email)
        assert not result.startswith("TYPO?")

    def test_nan_unchanged(self):
        """NaN must return NaN"""
        result = flag_typo_domain(float("nan"))
        assert pd.isna(result)


# ============================================================
# Tests for handle_missing()
# Why this needs testing: this is critical business logic —
# it decides which customers get dropped.
# ============================================================

class TestHandleMissing:
    """Tests handling of missing values"""

    def _make_df(self, rows):
        """helper: build a DataFrame from a list of dicts"""
        return pd.DataFrame(rows)

    def test_drops_row_with_no_phone_no_email(self):
        """
        No phone AND no email = unreachable = drop the row.
        """
        df = self._make_df([
            {"name": "John",  "phone": "(415) 555-0182", "email": "john@acme.com"},
            {"name": "Ghost", "phone": None,             "email": None},
        ])
        result, dropped = handle_missing(df)
        assert dropped == 1
        assert len(result) == 1
        assert "Ghost" not in result["name"].values

    def test_keeps_row_with_phone_only(self):
        """Has phone but no email = still reachable = keep it"""
        df = self._make_df([
            {"name": "Jane", "phone": "(415) 555-0199", "email": None},
        ])
        result, dropped = handle_missing(df)
        assert dropped == 0
        assert len(result) == 1
        assert result.iloc[0]["email"] == "N/A"

    def test_keeps_row_with_email_only(self):
        """Has email but no phone = still reachable = keep it"""
        df = self._make_df([
            {"name": "Bob", "phone": None, "email": "bob@acme.com"},
        ])
        result, dropped = handle_missing(df)
        assert dropped == 0
        assert result.iloc[0]["phone"] == "N/A"

    def test_fills_missing_name_with_unknown(self):
        """No name = fill with Unknown"""
        df = self._make_df([
            {"name": None, "phone": "(415) 555-0182", "email": "x@x.com"},
        ])
        result, _ = handle_missing(df)
        assert result.iloc[0]["name"] == "Unknown"

    def test_clean_row_untouched(self):
        """A row with everything present must be left untouched"""
        df = self._make_df([
            {"name": "Alice", "phone": "(415) 555-0100", "email": "alice@acme.com"},
        ])
        result, dropped = handle_missing(df)
        assert dropped == 0
        assert result.iloc[0]["name"] == "Alice"


# ============================================================
# Tests for remove_duplicates()
# Why this needs testing: it must always run after cleaning.
# Running it before cleaning can miss duplicates.
# ============================================================

class TestRemoveDuplicates:
    """Tests duplicate removal"""

    def _make_df(self, rows):
        return pd.DataFrame(rows)

    def test_removes_exact_duplicate(self):
        """Rows that are 100% identical are reduced to one"""
        df = self._make_df([
            {"name": "John", "phone": "(415) 555-0182", "email": "john@acme.com"},
            {"name": "John", "phone": "(415) 555-0182", "email": "john@acme.com"},
        ])
        result, removed = remove_duplicates(df)
        assert removed == 1
        assert len(result) == 1

    def test_keeps_different_records(self):
        """Different rows must not be removed"""
        df = self._make_df([
            {"name": "John", "phone": "(415) 555-0182", "email": "john@acme.com"},
            {"name": "Jane", "phone": "(415) 555-0199", "email": "jane@acme.com"},
        ])
        result, removed = remove_duplicates(df)
        assert removed == 0
        assert len(result) == 2

    def test_keeps_first_occurrence(self):
        """When a duplicate is found, keep the first row and drop the later one"""
        df = self._make_df([
            {"name": "John A", "phone": "(415) 555-0182", "email": "john@acme.com"},
            {"name": "John B", "phone": "(415) 555-0182", "email": "john@acme.com"},
        ])
        result, _ = remove_duplicates(df)
        assert result.iloc[0]["name"] == "John A"

    def test_same_phone_different_email_not_duplicate(self):
        """Same phone but different email = different person = don't remove"""
        df = self._make_df([
            {"name": "John", "phone": "(415) 555-0182", "email": "john@work.com"},
            {"name": "John", "phone": "(415) 555-0182", "email": "john@home.com"},
        ])
        result, removed = remove_duplicates(df)
        assert removed == 0

    def test_empty_dataframe(self):
        """An empty DataFrame must not crash"""
        df = pd.DataFrame(columns=["name", "phone", "email"])
        result, removed = remove_duplicates(df)
        assert removed == 0
        assert len(result) == 0

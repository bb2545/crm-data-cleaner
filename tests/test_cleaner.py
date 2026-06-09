"""
test_cleaner.py
===============
Unit tests for CRM Data Cleaner v1.5

รันด้วย: pytest tests/
รันแบบ verbose: pytest tests/ -v
รันแค่ test เดียว: pytest tests/ -v -k "test_format_phone"

แต่ละ test function ทดสอบ "หนึ่งฟังก์ชัน หนึ่งกรณี"
ถ้า test ไหน FAIL แสดงว่าโค้ดใน cleaner.py มีปัญหา
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

# ── บอก Python ให้หา cleaner.py ใน src/ ──────────────────────
# เพราะ test อยู่ใน tests/ แต่โค้ดอยู่ใน src/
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
# ทดสอบ format_phone()
# ทำไมต้องทดสอบ: เป็นฟังก์ชันที่ซับซ้อนที่สุด
# รับ input หลายรูปแบบ ต้องได้ output มาตรฐานเดียวกันเสมอ
# ============================================================

class TestFormatPhone:
    """ทดสอบการจัดรูปแบบเบอร์โทร US"""

    def test_already_standard(self):
        """เบอร์ที่ถูกต้องอยู่แล้ว ไม่ควรเปลี่ยน"""
        assert format_phone("(415) 555-0182") == "(415) 555-0182"

    def test_digits_only(self):
        """เบอร์ 10 หลักล้วน ไม่มีวงเล็บหรือขีด"""
        assert format_phone("4155550182") == "(415) 555-0182"

    def test_dashes(self):
        """เบอร์คั่นด้วยขีด"""
        assert format_phone("415-555-0182") == "(415) 555-0182"

    def test_dots(self):
        """เบอร์คั่นด้วยจุด"""
        assert format_phone("415.555.0182") == "(415) 555-0182"

    def test_spaces(self):
        """เบอร์คั่นด้วยช่องว่าง"""
        assert format_phone("415 555 0182") == "(415) 555-0182"

    def test_plus_1_prefix(self):
        """+1 นำหน้า (US country code) ต้องตัดออก"""
        assert format_phone("+14155550182") == "(415) 555-0182"

    def test_plus_1_with_dashes(self):
        """+1 พร้อมขีด"""
        assert format_phone("+1-415-555-0182") == "(415) 555-0182"

    def test_too_short_flagged_invalid(self):
        """เบอร์สั้นเกินไป ต้อง flag INVALID"""
        result = format_phone("5550182")
        assert result.startswith("INVALID:")

    def test_nan_returns_nan(self):
        """ค่าว่าง (NaN) ต้องคืน NaN กลับ ไม่ใช่ string"""
        result = format_phone(float("nan"))
        assert pd.isna(result)

    def test_text_flagged_invalid(self):
        """ข้อความที่ไม่ใช่เบอร์ ต้อง flag INVALID"""
        result = format_phone("not-a-phone")
        assert result.startswith("INVALID:")


# ============================================================
# ทดสอบ validate_email()
# ทำไมต้องทดสอบ: มี logic หลายชั้น (ASCII check + regex)
# bug ที่เจอจริงคือ non-ASCII ผ่าน validate ได้
# ============================================================

class TestValidateEmail:
    """ทดสอบการตรวจสอบรูปแบบอีเมล"""

    def test_valid_email(self):
        """อีเมลปกติต้องผ่าน"""
        assert validate_email("john@acme.com") is True

    def test_valid_subdomain(self):
        """อีเมลที่มี subdomain"""
        assert validate_email("john@mail.acme.com") is True

    def test_missing_at(self):
        """ไม่มี @ ต้องไม่ผ่าน"""
        assert validate_email("johngmail.com") is False

    def test_missing_domain(self):
        """มี @ แต่ไม่มี domain"""
        assert validate_email("john@") is False

    def test_missing_local(self):
        """ไม่มี local part"""
        assert validate_email("@gmail.com") is False

    def test_missing_tld(self):
        """ไม่มี TLD เช่น .com"""
        assert validate_email("john@gmail") is False

    def test_nan_is_invalid(self):
        """NaN ต้องไม่ผ่าน"""
        assert validate_email(float("nan")) is False

    def test_non_ascii_is_invalid(self):
        """
        ตัวอักษรไทยใน email = พิมพ์ผิด = invalid
        นี่คือ bug ที่เจอจากข้อมูลจริง
        เช่น natwuฒ.buญrat@gmail.com
        """
        assert validate_email("natwuฒ.buญrat@gmail.com") is False

    def test_non_ascii_with_valid_structure_is_invalid(self):
        """
        แม้โครงสร้างถูก (มี @ มี .) แต่มีตัวไทย = invalid
        validate_email ต้องจับได้
        """
        assert validate_email("user@gมail.com") is False

    def test_all_caps_is_valid(self):
        """ALL CAPS ยังเป็น valid email (แค่ไม่สวย)"""
        assert validate_email("JOHN@GMAIL.COM") is True


# ============================================================
# ทดสอบ flag_typo_domain()
# ทำไมต้องทดสอบ: มี bug ที่เจอจริง
# non-ASCII email ถูก flag เป็น TYPO? แทนที่จะเป็น INVALID
# ============================================================

class TestFlagTypoDomain:
    """ทดสอบการตรวจจับ domain ที่น่าจะพิมพ์ผิด"""

    def test_gmail_typo(self):
        """gamil.com ต้อง flag"""
        result = flag_typo_domain("john@gamil.com")
        assert result.startswith("TYPO?")
        assert "gmail.com" in result

    def test_gmail_con_typo(self):
        """.con แทน .com ต้อง flag"""
        result = flag_typo_domain("john@gmail.con")
        assert result.startswith("TYPO?")

    def test_correct_domain_unchanged(self):
        """domain ถูกต้อง ไม่ต้องแตะ"""
        assert flag_typo_domain("john@gmail.com") == "john@gmail.com"

    def test_apple_me_com_unchanged(self):
        """
        @me.com เป็น Apple email ที่ถูกต้อง
        ห้าม flag เป็น TYPO เด็ดขาด
        """
        assert flag_typo_domain("user@me.com") == "user@me.com"

    def test_skips_already_invalid(self):
        """
        BUG FIX TEST — bug ที่เจอจริงจากข้อมูลลูกค้า
        email ที่ขึ้นต้น INVALID: แล้ว ต้องไม่ถูก flag เป็น TYPO? ซ้ำ

        ถ้า test นี้ fail = bug กลับมาแล้ว!
        """
        already_invalid = "INVALID: yupin.aiprpฝ@yahoo.com"
        result = flag_typo_domain(already_invalid)
        assert result == already_invalid
        assert not result.startswith("TYPO?")

    def test_non_ascii_email_unchanged(self):
        """
        BUG FIX TEST — email ที่มีตัวไทย
        ต้องไม่ถูก flag เป็น TYPO? (ถูกจัดการโดย validate_email แล้ว)
        """
        thai_email = "natwuฒ@gmail.com"
        result = flag_typo_domain(thai_email)
        assert not result.startswith("TYPO?")

    def test_nan_unchanged(self):
        """NaN ต้องคืน NaN กลับ"""
        result = flag_typo_domain(float("nan"))
        assert pd.isna(result)


# ============================================================
# ทดสอบ handle_missing()
# ทำไมต้องทดสอบ: เป็น business logic สำคัญ
# ตัดสินใจว่าลูกค้าคนไหนถูกลบ
# ============================================================

class TestHandleMissing:
    """ทดสอบการจัดการค่าที่หายไป"""

    def _make_df(self, rows):
        """helper: สร้าง DataFrame จาก list of dict"""
        return pd.DataFrame(rows)

    def test_drops_row_with_no_phone_no_email(self):
        """
        ไม่มีทั้งเบอร์และอีเมล = ติดต่อไม่ได้ = ลบทิ้ง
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
        """มีเบอร์แต่ไม่มีอีเมล = ยังติดต่อได้ = เก็บไว้"""
        df = self._make_df([
            {"name": "Jane", "phone": "(415) 555-0199", "email": None},
        ])
        result, dropped = handle_missing(df)
        assert dropped == 0
        assert len(result) == 1
        assert result.iloc[0]["email"] == "N/A"

    def test_keeps_row_with_email_only(self):
        """มีอีเมลแต่ไม่มีเบอร์ = ยังติดต่อได้ = เก็บไว้"""
        df = self._make_df([
            {"name": "Bob", "phone": None, "email": "bob@acme.com"},
        ])
        result, dropped = handle_missing(df)
        assert dropped == 0
        assert result.iloc[0]["phone"] == "N/A"

    def test_fills_missing_name_with_unknown(self):
        """ไม่มีชื่อ = ใส่ Unknown"""
        df = self._make_df([
            {"name": None, "phone": "(415) 555-0182", "email": "x@x.com"},
        ])
        result, _ = handle_missing(df)
        assert result.iloc[0]["name"] == "Unknown"

    def test_clean_row_untouched(self):
        """แถวที่ครบทุกอย่างต้องไม่ถูกแตะ"""
        df = self._make_df([
            {"name": "Alice", "phone": "(415) 555-0100", "email": "alice@acme.com"},
        ])
        result, dropped = handle_missing(df)
        assert dropped == 0
        assert result.iloc[0]["name"] == "Alice"


# ============================================================
# ทดสอบ remove_duplicates()
# ทำไมต้องทดสอบ: ต้องรันหลัง clean เสมอ
# ถ้ารันก่อน clean อาจลบไม่ครบ
# ============================================================

class TestRemoveDuplicates:
    """ทดสอบการลบข้อมูลซ้ำ"""

    def _make_df(self, rows):
        return pd.DataFrame(rows)

    def test_removes_exact_duplicate(self):
        """แถวเหมือนกัน 100% เหลือแค่ 1"""
        df = self._make_df([
            {"name": "John", "phone": "(415) 555-0182", "email": "john@acme.com"},
            {"name": "John", "phone": "(415) 555-0182", "email": "john@acme.com"},
        ])
        result, removed = remove_duplicates(df)
        assert removed == 1
        assert len(result) == 1

    def test_keeps_different_records(self):
        """แถวต่างกัน ต้องไม่ถูกลบ"""
        df = self._make_df([
            {"name": "John", "phone": "(415) 555-0182", "email": "john@acme.com"},
            {"name": "Jane", "phone": "(415) 555-0199", "email": "jane@acme.com"},
        ])
        result, removed = remove_duplicates(df)
        assert removed == 0
        assert len(result) == 2

    def test_keeps_first_occurrence(self):
        """เจอซ้ำ เก็บแถวแรก ลบแถวหลัง"""
        df = self._make_df([
            {"name": "John A", "phone": "(415) 555-0182", "email": "john@acme.com"},
            {"name": "John B", "phone": "(415) 555-0182", "email": "john@acme.com"},
        ])
        result, _ = remove_duplicates(df)
        assert result.iloc[0]["name"] == "John A"

    def test_same_phone_different_email_not_duplicate(self):
        """เบอร์เดียวกันแต่อีเมลต่างกัน = คนละคน = ไม่ลบ"""
        df = self._make_df([
            {"name": "John", "phone": "(415) 555-0182", "email": "john@work.com"},
            {"name": "John", "phone": "(415) 555-0182", "email": "john@home.com"},
        ])
        result, removed = remove_duplicates(df)
        assert removed == 0

    def test_empty_dataframe(self):
        """DataFrame ว่างเปล่า ต้องไม่พัง"""
        df = pd.DataFrame(columns=["name", "phone", "email"])
        result, removed = remove_duplicates(df)
        assert removed == 0
        assert len(result) == 0

from __future__ import annotations

from backend.agent.redaction import (
    hash_address,
    hash_tax_id,
    mask_name,
    mask_phone,
    redact_invoice,
    redact_shipping,
)
from fixture import canonical as fixture_canonical
from tests.backend.helpers import TEST_INVOICE, TEST_SHIPPING


def test_redaction_masks_name_phone_and_hashes_address_tax_id() -> None:
    assert mask_name("张三") == "张*"
    assert mask_name("王小明") == "王**"
    assert mask_name("") == ""
    assert mask_phone("13800001234") == "138****1234"
    assert mask_phone("12345") == "12*45"
    assert mask_phone("123") == "***"
    address_hash = hash_address(TEST_SHIPPING["address"])
    assert address_hash == hash_address("  " + TEST_SHIPPING["address"].upper() + " ")
    assert address_hash.startswith("sha256:")
    assert TEST_SHIPPING["address"] not in address_hash
    assert hash_tax_id("91310000TESTTAX") == fixture_canonical.hash_tax_id("91310000TESTTAX")
    assert hash_tax_id("") == ""


def test_redaction_matches_fixture_outputs_and_contains_no_raw_pii() -> None:
    redacted_shipping = redact_shipping(TEST_SHIPPING)
    redacted_invoice = redact_invoice(TEST_INVOICE)
    assert redacted_shipping == fixture_canonical.redact_shipping(TEST_SHIPPING)
    assert redacted_invoice == fixture_canonical.redact_invoice(TEST_INVOICE)
    flattened = f"{redacted_shipping} {redacted_invoice}"
    assert TEST_SHIPPING["recipient"] not in flattened
    assert TEST_SHIPPING["phone"] not in flattened
    assert TEST_SHIPPING["address"] not in flattened
    assert redacted_shipping["recipient"] == "张*"
    assert redacted_shipping["phone"] == "138****1234"
    assert redacted_shipping["address_hash"].startswith("sha256:")
    assert redacted_invoice["title"] == "张*"

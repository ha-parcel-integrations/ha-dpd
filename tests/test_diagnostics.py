"""Tests for the DPD diagnostics handler."""

from datetime import timedelta
from unittest.mock import MagicMock

from homeassistant.helpers.redact import async_redact_data
import pytest

from custom_components.dpd import DpdData
from custom_components.dpd.countries.de import normalize_parcel_de
from custom_components.dpd.countries.de.page import Page, detail, list_rows
from custom_components.dpd.diagnostics import (
    TO_REDACT,
    async_get_config_entry_diagnostics,
)

from .payloads import DE_BARCODE, DE_POSTCODE, de_inbox_page, de_slots

REDACTED = "**REDACTED**"


def _entry_with_runtime_data(
    *,
    incoming_active: list[dict] | None = None,
    incoming_delivered: list[dict] | None = None,
    outgoing_active: list[dict] | None = None,
    outgoing_delivered: list[dict] | None = None,
    last_update_success: bool = True,
    current_tier_minutes: int | None = 45,
    update_interval: timedelta | None = timedelta(minutes=45),
) -> MagicMock:
    coordinator = MagicMock()
    coordinator.data = {
        "incoming_active": incoming_active or [],
        "incoming_delivered": incoming_delivered or [],
        "outgoing_active": outgoing_active or [],
        "outgoing_delivered": outgoing_delivered or [],
    }
    coordinator.last_update_success = last_update_success
    # Explicit, not left as an unconfigured MagicMock attribute, or the
    # "polling" block below would carry a MagicMock instead of a real value.
    coordinator.current_tier_minutes = current_tier_minutes
    coordinator.update_interval = update_interval
    coordinator.consecutive_failures = 0

    entry = MagicMock()
    entry.data = {"email": "user@example.com", "password": "secret", "bu": "DPD-NL"}
    entry.options = {"delivered_filter_type": "days", "delivered_filter_amount": 7}
    entry.runtime_data = DpdData(client=MagicMock(), coordinator=coordinator)
    return entry


@pytest.mark.asyncio
async def test_diagnostics_redacts_credentials():
    entry = _entry_with_runtime_data()
    result = await async_get_config_entry_diagnostics(MagicMock(), entry)
    assert result["entry_data"]["email"] == REDACTED
    assert result["entry_data"]["password"] == REDACTED


@pytest.mark.asyncio
async def test_diagnostics_passes_through_options_and_bu():
    entry = _entry_with_runtime_data()
    result = await async_get_config_entry_diagnostics(MagicMock(), entry)
    assert result["entry_data"]["bu"] == "DPD-NL"
    assert result["entry_options"]["delivered_filter_type"] == "days"


@pytest.mark.asyncio
async def test_diagnostics_redacts_parcel_pii():
    entry = _entry_with_runtime_data(
        incoming_active=[
            {
                "parcelNumber": "01668235086385",
                "senderName": "Online Retailer",
                "status": {"description": "IN_TRANSIT"},
                "recipientName": "Peter",
            }
        ],
    )
    result = await async_get_config_entry_diagnostics(MagicMock(), entry)
    parcel = result["incoming_active"][0]
    assert parcel["parcelNumber"] == REDACTED
    assert parcel["senderName"] == REDACTED
    assert parcel["recipientName"] == REDACTED
    # Status is not PII
    assert parcel["status"]["description"] == "IN_TRANSIT"


@pytest.mark.asyncio
async def test_diagnostics_redacts_sensitive_dpd_poland_raw_data():
    entry = _entry_with_runtime_data(
        incoming_active=[
            {
                "raw": {
                    "waybill": "12345678901234",
                    "sender": {"name": "Shop", "address": {"city": "Warsaw"}},
                    "user_actions": [{"validation_token": "secret"}],
                    "mps": {"parcels": [{"waybill": "other"}]},
                }
            }
        ],
    )
    result = await async_get_config_entry_diagnostics(MagicMock(), entry)
    raw = result["incoming_active"][0]["raw"]
    assert raw["waybill"] == REDACTED
    assert raw["sender"] == REDACTED
    assert raw["user_actions"][0]["validation_token"] == REDACTED
    assert raw["mps"] == REDACTED


@pytest.mark.asyncio
async def test_diagnostics_reports_counts_and_update_success():
    entry = _entry_with_runtime_data(
        incoming_active=[{"parcelNumber": "A"}, {"parcelNumber": "B"}],
        incoming_delivered=[{"parcelNumber": "C"}],
        outgoing_active=[{"parcelNumber": "D"}],
        outgoing_delivered=[{"parcelNumber": "E"}],
        last_update_success=False,
    )
    result = await async_get_config_entry_diagnostics(MagicMock(), entry)
    assert result["counts"] == {
        "incoming_active": 2,
        "incoming_delivered": 1,
        "outgoing_active": 1,
        "outgoing_delivered": 1,
    }
    assert result["outgoing_delivered"][0]["parcelNumber"] == "**REDACTED**"
    assert result["last_update_success"] is False


@pytest.mark.asyncio
async def test_diagnostics_surfaces_polling_state():
    entry = _entry_with_runtime_data(
        current_tier_minutes=15, update_interval=timedelta(minutes=15)
    )
    result = await async_get_config_entry_diagnostics(MagicMock(), entry)
    assert result["polling"] == {
        "current_tier_minutes": 15,
        "update_interval_seconds": 15 * 60,
        "consecutive_failures": 0,
    }


@pytest.mark.asyncio
async def test_diagnostics_polling_handles_suspended_interval():
    entry = _entry_with_runtime_data(current_tier_minutes=None, update_interval=None)
    result = await async_get_config_entry_diagnostics(MagicMock(), entry)
    assert result["polling"] == {
        "current_tier_minutes": None,
        "update_interval_seconds": None,
        "consecutive_failures": 0,
    }


def test_to_redact_includes_pii_keys():
    for key in ("email", "password", "parcelNumber", "senderName", "postalCode"):
        assert key in TO_REDACT


def test_to_redact_covers_every_austrian_pii_key():
    """Austria's spellings match no existing entry, so each needs listing.

    Regression: an earlier guess at ``plz``/``city`` from the reconstructed
    field names matched nothing in the real payload, leaving the whole
    address block, the coordinates and the postcode in clear text.
    """
    for key in (
        "consignee_name1",
        "consignee_addr_postcode",
        "consignee_addr_city",
        "consignee_addr_street",
        "sender_name1",
        "sender_addr_postcode",
        "sender_addr_city",
        "sender_addr_street",
        "verifiedPlz",
        "parcelno",
        "dstCoords",
        "lstCoords",
        "infoData",
    ):
        assert key in TO_REDACT, key


def test_no_austrian_pii_survives_redaction():
    """Walk a realistic record and assert nothing identifying comes through."""

    raw = {
        "parcelno": "06215258772803",
        "cusr_id": "1116037",
        "sender_name1": "Hans Muster",
        "sender_addr_postcode": "1010",
        "sender_addr_city": "Wien",
        "sender_addr_street": "Teststrasse 1",
        "consignee_name1": "Recipient Name",
        "consignee_addr_postcode": "8010",
        "consignee_addr_city": "Graz",
        "consignee_addr_street": "Hauptplatz 2",
        "verifiedPlz": "8010",
        "dstCoords": [48.2, 16.3],
        "state": {"statusMessage": "irrelevant"},
        "lifecycle": {
            "entries": [{"state": {"infoType": "pers", "infoData": "NEIGHBOUR NAME"}}]
        },
    }
    secrets = (
        "Muster",
        "Recipient",
        "Neighbour",
        "NEIGHBOUR",
        "Wien",
        "Graz",
        "Hauptplatz",
        "Teststrasse",
        "8010",
        "1010",
        "06215258772803",
    )

    leaked: list[str] = []

    def walk(value, path=""):
        if isinstance(value, dict):
            for key, item in value.items():
                walk(item, f"{path}.{key}")
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, f"{path}[{index}]")
        elif (
            isinstance(value, str) and any(s in value for s in secrets)
        ) or isinstance(value, float):
            leaked.append(path)

    walk(async_redact_data(raw, TO_REDACT))
    assert leaked == []


def test_no_german_account_data_survives_the_reader_or_the_redaction():
    """From a page carrying a postcode to the redacted diagnostics."""

    row = {
        "barcode": DE_BARCODE,
        "label": "Geschenk fuer Erika",
        "sentence": "Unterwegs",
        "icon": 2,
    }
    page = Page(
        de_inbox_page(
            [row],
            detail={
                "barcode": DE_BARCODE,
                "slots": de_slots(("Paketinfo an DPD \u00fcbergeben", "01.10.")),
                "weight": "1,5",
            },
        )
    )
    assert DE_POSTCODE in page.html  # the page does carry it
    (listed,) = list_rows(page)
    parcel = normalize_parcel_de(
        {
            "barcode": listed["barcode"],
            "label": listed["label"],
            "status_sentence": listed["status_sentence"],
            "status_icon": listed["status_icon"],
            "tab": "incoming",
            "detail": detail(page, "incoming"),
            "stale_detail": None,
        },
        include_history=True,
    )
    assert DE_POSTCODE not in repr(parcel)

    entry = {
        "email": "user@example.de",
        "password": "secret",
        "de_hardware_id": "old-device-id",
    }
    redacted = repr(async_redact_data(entry, TO_REDACT)) + repr(
        async_redact_data(parcel, TO_REDACT)
    )
    for secret in ("user@example.de", "secret", "old-device-id", "Erika"):
        assert secret not in redacted


@pytest.mark.asyncio
async def test_diagnostics_redacts_the_contents():
    entry = _entry_with_runtime_data(
        incoming_active=[{"barcode": "X", "contents": "Running shoes", "raw": {}}],
        outgoing_delivered=[{"barcode": "Y", "contents": "Winter socks", "raw": {}}],
    )
    result = await async_get_config_entry_diagnostics(MagicMock(), entry)
    assert result["incoming_active"][0]["contents"] == REDACTED
    assert result["outgoing_delivered"][0]["contents"] == REDACTED
    assert "contents" in TO_REDACT


@pytest.mark.asyncio
async def test_diagnostics_redacts_the_contents_of_a_uk_parcel():
    entry = _entry_with_runtime_data(
        incoming_active=[{"barcode": "X", "contents": "Running shoes", "raw": {}}]
    )
    entry.data["country"] = "UK"
    result = await async_get_config_entry_diagnostics(MagicMock(), entry)
    assert result["incoming_active"][0]["contents"] == REDACTED


@pytest.mark.asyncio
async def test_diagnostics_redacts_canonical_identifiers_and_names():
    entry = _entry_with_runtime_data(
        incoming_active=[
            {
                "barcode": "01668235086385",
                "url": "https://example.com/?parcelNumber=01668235086385",
                "pickup_point": "Example Shop",
                "raw": {
                    "courier_name": "Jan",
                    "availableActions": {"FOLLOW_MY_PARCEL": [{"hashcode": "x"}]},
                },
            }
        ],
    )
    result = await async_get_config_entry_diagnostics(MagicMock(), entry)
    parcel = result["incoming_active"][0]
    assert parcel["barcode"] == REDACTED
    assert parcel["url"] == REDACTED
    assert parcel["pickup_point"] == REDACTED
    assert parcel["raw"]["courier_name"] == REDACTED
    action = parcel["raw"]["availableActions"]["FOLLOW_MY_PARCEL"][0]
    assert action["hashcode"] == REDACTED

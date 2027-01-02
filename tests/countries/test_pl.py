"""Tests for DPD Polska canonical normalization."""

import pytest

from custom_components.dpd.const import ParcelStatus
from custom_components.dpd.countries.pl import (
    _timestamp,
    map_parcel_status_pl,
    normalize_parcel_pl,
)


def _parcel(status: str = "HANDED_OVER_FOR_DELIVERY") -> dict:
    return {
        "waybill": "12345678901234",
        "sender": {"name": "Example Shop", "address": {"city": "Warsaw"}},
        "main_status": {"status": status, "date": "2026-09-09T08:00:00Z"},
        "statuses": [{"status": "READY_TO_SEND", "date": "2026-09-08T10:00:00Z"}],
        "delivery": {"planned_delivery_date": "2026-09-10", "delivered_datetime": None},
        "is_manageable": True,
        "user_actions": [{"code": "MANAGE_PACKAGE", "validation_token": "secret"}],
        "mps": {
            "current_parcel_number": 1,
            "parcels_count": 2,
            "parcels": [{"waybill": "other"}],
        },
    }


def test_normalize_maps_canonical_fields_and_keeps_raw_without_action_tokens():
    parcel = normalize_parcel_pl(_parcel())
    assert parcel["carrier"] == "DPD Polska"
    assert parcel["barcode"] == "12345678901234"
    assert parcel["sender"] == "Example Shop"
    assert parcel["status"] is ParcelStatus.OUT_FOR_DELIVERY
    assert parcel["planned_from"] == "2026-09-10T00:00:00+02:00"
    assert parcel["planned_to"] == "2026-09-10T23:59:59+02:00"
    assert parcel["history"] is None
    assert parcel["raw"] == {
        **_parcel(),
        "user_actions": [{"code": "MANAGE_PACKAGE"}],
    }


@pytest.mark.parametrize(
    ("sender", "expected"),
    [
        ({"name": " Jan Kowalski "}, "Jan Kowalski"),
        ({"company": " Example Ltd "}, "Example Ltd"),
        ({"name": "  ", "company": "Example Ltd"}, "Example Ltd"),
        ({"name": None, "company": "Example Ltd"}, "Example Ltd"),
        ({"name": "Jan Kowalski", "company": "Example Ltd"}, "Jan Kowalski"),
        ({"name": "", "company": " "}, None),
        ({"name": 1, "company": ["Example Ltd"]}, None),
        ({}, None),
        (None, None),
        ("Example Ltd", None),
    ],
)
def test_normalize_reads_the_sender_name_then_company(sender, expected):
    assert normalize_parcel_pl({**_parcel(), "sender": sender})["sender"] == expected


def test_normalize_includes_history_only_when_requested():
    parcel = normalize_parcel_pl(_parcel(), include_history=True)
    assert parcel["history"] == [
        {
            "timestamp": "2026-09-08T10:00:00+00:00",
            "status": ParcelStatus.REGISTERED,
            "raw_status": "READY_TO_SEND",
        }
    ]


def test_normalize_accepts_the_apk_create_time_timestamp_alias():
    raw = _parcel()
    raw["statuses"] = [
        {"status": "READY_TO_SEND", "create_time": "2026-09-08T10:00:00Z"}
    ]
    parcel = normalize_parcel_pl(raw, include_history=True)
    assert parcel["history"][0]["timestamp"] == "2026-09-08T10:00:00+00:00"


def test_status_map_covers_the_parcel_locker_variants():
    assert (
        map_parcel_status_pl("HANDED_OVER_FOR_DELIVERY_SP")
        is ParcelStatus.OUT_FOR_DELIVERY
    )
    assert map_parcel_status_pl("READY_TO_PICK_UP_SP") is ParcelStatus.AT_PICKUP_POINT


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("HARD_RESERVED", ParcelStatus.REGISTERED),
        ("COMPARTMENT_RESERVED", ParcelStatus.REGISTERED),
        ("COMPARTMENT_RESERVATION_EXPIRED", ParcelStatus.REGISTERED),
        ("RECEIVED_FROM_SENDER_TO_CONFIRM", ParcelStatus.IN_TRANSIT),
        ("REDIRECT_PENDING", ParcelStatus.IN_TRANSIT),
        ("HANDED_OVER_TO_PUDO", ParcelStatus.IN_TRANSIT),
        ("HANDED_OVER_TO_SP", ParcelStatus.IN_TRANSIT),
        ("HANDED_OVER_FOR_DELIVERY_PUDO", ParcelStatus.OUT_FOR_DELIVERY),
        ("READY_TO_PICK_UP_PUDO", ParcelStatus.AT_PICKUP_POINT),
        ("READY_TO_PICK_UP_SUBSTITUTE_POINT", ParcelStatus.AT_PICKUP_POINT),
        ("READY_TO_PICK_UP_SUBSTITUTE_POINT_COURIER", ParcelStatus.AT_PICKUP_POINT),
        ("PICKED_UP_TO_CONFIRM", ParcelStatus.DELIVERED),
        ("PICKED_UP_SUBSTITUTE_POINT", ParcelStatus.DELIVERED),
        ("PICKED_UP_SUBSTITUTE_POINT_TO_CONFIRM", ParcelStatus.DELIVERED),
        ("RETURNED_TO_SENDER_SUBSTITUTE_POINT", ParcelStatus.RETURNING),
        ("EXPIRED_PICKUP_SUBSTITUTE_POINT", ParcelStatus.RETURNING),
        ("HAND_OVER_TO_PICKUP_FAILURE_PUDO", ParcelStatus.PROBLEM),
        ("HAND_OVER_TO_PICKUP_FAILURE_SP", ParcelStatus.PROBLEM),
    ],
)
def test_status_map_covers_the_pickup_point_and_locker_statuses(raw, expected):
    assert map_parcel_status_pl(raw) is expected


def test_a_sender_locker_booking_is_not_a_pickup():
    raw = _parcel("IN_TRANSPORT")
    raw["statuses"] = [{"status": "HARD_RESERVED", "date": "2026-09-08T10:00:00Z"}]
    assert normalize_parcel_pl(raw)["pickup"] is False


def test_status_map_covers_terminal_and_unknown_values():
    assert map_parcel_status_pl("PICKED_UP") is ParcelStatus.DELIVERED
    assert map_parcel_status_pl("RETURNED_TO_SENDER") is ParcelStatus.RETURNING
    assert map_parcel_status_pl("UNSUCCESSFUL_DELIVERY") is ParcelStatus.PROBLEM
    assert map_parcel_status_pl("FUTURE_STATUS") is ParcelStatus.UNKNOWN


def test_timestamp_returns_none_for_missing_or_non_string_values():
    assert _timestamp(None) is None
    assert _timestamp("") is None
    assert _timestamp(12345) is None


def test_timestamp_without_offset_is_local_polish_time():
    assert _timestamp("2026-09-10T10:00:00") == "2026-09-10T10:00:00+02:00"
    assert _timestamp("2026-09-10T10:00:00Z") == "2026-09-10T10:00:00+00:00"


def test_timestamp_logs_once_and_returns_none_for_unparseable_shape(caplog):
    with caplog.at_level("WARNING"):
        assert _timestamp("not-a-timestamp") is None
        assert _timestamp("not-a-timestamp") is None
    assert sum("unparseable timestamp" in r.message for r in caplog.records) == 1


def test_normalize_warns_once_on_unexpected_main_status_shape(caplog):
    raw = _parcel()
    raw["main_status"] = "not-a-dict"
    with caplog.at_level("WARNING"):
        parcel = normalize_parcel_pl(raw)
        normalize_parcel_pl(raw)
    assert parcel["status"] is ParcelStatus.UNKNOWN
    assert sum("unexpected payload shape" in r.message for r in caplog.records) == 1


def test_normalize_warns_once_on_unexpected_delivery_shape(caplog):
    raw = _parcel()
    raw["delivery"] = "not-a-dict"
    with caplog.at_level("WARNING"):
        parcel = normalize_parcel_pl(raw)
    assert parcel["planned_from"] is None
    assert any("unexpected payload shape" in r.message for r in caplog.records)


def test_normalize_warns_once_on_unexpected_statuses_shape(caplog):
    raw = _parcel()
    raw["statuses"] = "not-a-list"
    with caplog.at_level("WARNING"):
        parcel = normalize_parcel_pl(raw, include_history=True)
    assert parcel["history"] == []
    assert any("unexpected payload shape" in r.message for r in caplog.records)

"""Tests for DPD Polska canonical normalization."""

import pytest

from custom_components.dpd.const import ParcelStatus
from custom_components.dpd.countries.pl import (
    _timestamp,
    is_finished,
    map_parcel_status_pl,
    merge_detail,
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
    assert parcel["status"] is ParcelStatus.REGISTERED
    assert parcel["raw_status"] is None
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


def _event(status, date: str | None) -> dict:
    return {"status": status, "date": date}


def test_history_is_sorted_and_capped_with_undated_events_first():
    raw = _parcel("IN_TRANSPORT")
    raw["statuses"] = [
        _event("SENT", f"2026-09-{day:02}T10:00:00Z") for day in range(25, 0, -1)
    ]
    history = normalize_parcel_pl(raw, include_history=True)["history"]
    assert [entry["timestamp"][8:10] for entry in history] == [
        f"{day:02}" for day in range(6, 26)
    ]

    raw["statuses"] = [
        _event("IN_TRANSPORT", "2026-09-09T10:00:00"),
        _event("SENT", None),
        _event("RECEIVED_FROM_SENDER", "2026-09-09T07:00:00Z"),
    ]
    history = normalize_parcel_pl(raw, include_history=True)["history"]
    assert [entry["raw_status"] for entry in history] == [
        "SENT",
        "RECEIVED_FROM_SENDER",
        "IN_TRANSPORT",
    ]


def test_unmapped_event_has_no_status():
    raw = _parcel()
    raw["statuses"] = [_event("FUTURE_EVENT", "2026-09-09T10:00:00Z")]
    parcel = normalize_parcel_pl(raw, include_history=True)
    assert parcel["history"][0]["status"] is None


@pytest.mark.parametrize("current", ["FUTURE_STATUS", None, {"code": 1}])
@pytest.mark.parametrize("include_history", [True, False])
def test_unmapped_status_falls_back_to_the_newest_mapped_event(
    current, include_history
):
    raw = _parcel(current)
    raw["statuses"] = [
        _event("FUTURE_EVENT", "2026-09-10T10:00:00Z"),
        _event("HANDED_OVER_FOR_DELIVERY", "2026-09-09T10:00:00Z"),
        _event("SENT", "2026-09-08T10:00:00Z"),
        _event("DELIVERED", None),
    ]
    parcel = normalize_parcel_pl(raw, include_history=include_history)
    assert parcel["status"] is ParcelStatus.OUT_FOR_DELIVERY
    assert parcel["raw_status"] == current


def test_missing_status_is_reported_once(caplog, monkeypatch):
    monkeypatch.setattr("custom_components.dpd.countries.pl._UNKNOWN", set())
    with caplog.at_level("WARNING"):
        for _ in range(3):
            assert map_parcel_status_pl(None) is ParcelStatus.UNKNOWN
    assert caplog.text.count("Unrecognised DPD Poland status") == 1


@pytest.mark.parametrize(
    ("explicit", "current", "date", "expected"),
    [
        ("2026-09-10T12:00:00Z", "DELIVERED", "2026-09-10T13:00:00Z", "12"),
        (None, "DELIVERED", "2026-09-10T13:00:00Z", "13"),
        (None, "DELIVERED", None, "11"),
        # The newest event is not the delivery.
        (None, "FUTURE_STATUS", "2026-09-10T13:00:00Z", None),
    ],
)
def test_delivered_at_falls_back_to_the_delivered_status(
    explicit, current, date, expected
):
    raw = _parcel()
    raw["delivery"] = {"delivered_datetime": explicit}
    raw["main_status"] = {"status": current, "date": date}
    raw["statuses"] = [
        _event("DELIVERED", "2026-09-10T11:00:00Z"),
        _event("SENT", "2026-09-09T11:00:00Z"),
    ]
    parcel = normalize_parcel_pl(raw)
    assert parcel["delivered"] is True
    assert parcel["delivered_at"] == f"2026-09-10T{expected or '11'}:00:00+00:00"


def test_delivered_at_is_none_without_any_time():
    raw = _parcel("DELIVERED")
    raw["main_status"]["date"] = None
    assert normalize_parcel_pl(raw)["delivered_at"] is None


def test_merge_detail_never_empties_a_known_field():
    listed = {"main_status": {"status": "SENT", "date": "x"}, "statuses": [1], "a": 1}
    assert merge_detail(
        listed,
        {"main_status": None, "statuses": [], "a": False, "delivery": None},
    ) == {**listed, "a": False, "delivery": None}
    assert merge_detail(
        listed, {"main_status": {"status": None, "date": "y"}, "statuses": [2]}
    ) == {"main_status": {"status": "SENT", "date": "y"}, "statuses": [2], "a": 1}


@pytest.mark.parametrize(
    ("main_status", "expected"),
    [
        ({"status": "PICKED_UP"}, True),
        ({"status": "SENT"}, False),
        ({"status": ["PICKED_UP"]}, False),
        ("PICKED_UP", False),
        (None, False),
    ],
)
def test_is_finished_reads_any_status_shape(main_status, expected):
    assert is_finished({"main_status": main_status}) is expected

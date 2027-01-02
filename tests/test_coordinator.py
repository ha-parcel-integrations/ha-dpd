"""Tests for the DPD coordinator filter functions, data shape and error handling."""

from datetime import UTC, datetime, timedelta
from unittest.mock import ANY, AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import aiohttp
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import UpdateFailed
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.dpd.api import DpdApiError, DpdAuthError
from custom_components.dpd.const import (
    CAPABILITIES_BY_VARIANT,
    CONF_DELIVERED_FILTER_AMOUNT,
    CONF_DELIVERED_FILTER_TYPE,
    CONF_INCLUDE_HISTORY,
    DOMAIN,
    HOT_INTERVAL_MINUTES,
    KNOWN_CAPABILITIES,
    MID_INTERVAL_MINUTES,
    PENDING_CAPABILITIES_BY_VARIANT,
    RETRY_INTERVAL_MINUTES,
    STAGGER_MINUTES,
    DpdCaptchaError,
    ParcelStatus,
)
from custom_components.dpd.coordinator import (
    _ANCHOR_SLACK,
    DpdCoordinator,
    _hottest_tier_minutes,
    _in_quiet_window,
    _next_anchor,
    _next_update_interval,
    _stagger_minutes,
)
from custom_components.dpd.parcels import (
    _apply_delivered_filter_canonical,
    _augment_dimensions,
    _tracking_url,
    _unknown_descriptions_logged,
    build_history,
    filter_active_shipments,
    filter_delivered_shipments,
    fmp_hashcode,
    log_unknown_descriptions,
    map_event_status,
    map_parcel_status,
    normalize_parcel,
    shipment_delivery_dt,
    shipment_from_detail,
    shipment_planned_dt,
    shipment_planned_window,
    sort_parcels_by_ts,
)

from .payloads import detail_sample, envelope, shipment_sample


def _mock_entry(
    filter_type: str = "days",
    filter_amount: int = 7,
    *,
    include_history: bool = False,
    legacy_refresh_interval: str | int | None = None,
) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = "test-entry-id"
    entry.options = {
        CONF_DELIVERED_FILTER_TYPE: filter_type,
        CONF_DELIVERED_FILTER_AMOUNT: filter_amount,
        CONF_INCLUDE_HISTORY: include_history,
    }
    if legacy_refresh_interval is not None:
        # A value left behind by the removed polling dropdown; never read.
        entry.options["refresh_interval"] = legacy_refresh_interval
    return entry


# ---------------------------------------------------------------------------
# filter_active_shipments / filter_delivered_shipments
# ---------------------------------------------------------------------------


def test_active_filter_excludes_delivered():
    assert filter_active_shipments([shipment_sample("DELIVERED")]) == []


def test_active_filter_includes_order_created():
    assert filter_active_shipments([shipment_sample("ORDER_CREATED")]) != []


def test_active_filter_includes_unknown_status():
    assert filter_active_shipments([shipment_sample("OUT_FOR_DELIVERY")]) != []


def test_active_filter_handles_missing_status():
    assert filter_active_shipments([{"parcelNumber": "X"}]) != []


def test_delivered_filter_only_includes_delivered():
    shipments = [shipment_sample("DELIVERED"), shipment_sample("ORDER_CREATED")]
    result = filter_delivered_shipments(shipments)
    assert len(result) == 1
    assert (result[0]["status"] or {}).get("description") == "DELIVERED"


# ---------------------------------------------------------------------------
# shipment_delivery_dt
# ---------------------------------------------------------------------------


def test_delivery_dt_parses_event_datetime_with_tz():
    dt = shipment_delivery_dt(
        shipment_sample(event_dt="2026-06-05T21:50:30", tz_id="Europe/Amsterdam")
    )
    assert dt is not None
    assert dt.year == 2026 and dt.month == 6 and dt.day == 5
    assert dt.tzinfo is not None


def test_delivery_dt_falls_back_to_delivery_date():
    dt = shipment_delivery_dt(
        shipment_sample(event_dt=None, tz_id=None, delivery_date="2026-06-05")
    )
    assert dt == datetime(2026, 6, 5, tzinfo=UTC)


def test_delivery_dt_returns_none_when_unknown():
    assert shipment_delivery_dt(shipment_sample(event_dt=None, tz_id=None)) is None


def test_delivery_dt_invalid_tz_falls_back_to_utc():
    dt = shipment_delivery_dt(
        shipment_sample(event_dt="2026-06-05T21:50:30", tz_id="Not/A/Zone")
    )
    assert dt is not None
    assert dt.tzinfo is not None


# ---------------------------------------------------------------------------
# shipment_planned_dt
# ---------------------------------------------------------------------------


def test_planned_dt_parses_delivery_date_at_local_midnight():
    dt = shipment_planned_dt(
        shipment_sample(
            event_dt=None, tz_id="Europe/Amsterdam", delivery_date="2026-06-17"
        )
    )
    assert dt is not None
    assert (dt.year, dt.month, dt.day) == (2026, 6, 17)
    assert (dt.hour, dt.minute) == (0, 0)
    assert dt.tzinfo is not None
    # 00:00 Europe/Amsterdam is offset from UTC
    assert dt.utcoffset() is not None


def test_planned_dt_returns_none_when_no_date():
    assert shipment_planned_dt(shipment_sample(event_dt=None, tz_id=None)) is None


def test_planned_dt_returns_none_for_garbage_date():
    assert shipment_planned_dt({"deliveryDate": "not a date"}) is None


def test_planned_dt_falls_back_to_utc_for_bad_tz():
    dt = shipment_planned_dt(
        shipment_sample(event_dt=None, tz_id="Not/A/Zone", delivery_date="2026-06-17")
    )
    assert dt is not None
    assert dt.tzinfo is not None


# ---------------------------------------------------------------------------
# DpdCoordinator._apply_delivered_filter
# ---------------------------------------------------------------------------


async def test_delivered_filter_days_excludes_old_parcels(hass):
    recent_date = (datetime.now(UTC) - timedelta(days=2)).date().isoformat()
    old_date = (datetime.now(UTC) - timedelta(days=30)).date().isoformat()
    shipments = [
        shipment_sample(event_dt=None, tz_id=None, delivery_date=recent_date),
        shipment_sample(event_dt=None, tz_id=None, delivery_date=old_date),
    ]

    coordinator = DpdCoordinator(hass, MagicMock(), _mock_entry("days", 7))
    result = coordinator._apply_delivered_filter(shipments)
    assert len(result) == 1
    assert result[0]["deliveryDate"] == recent_date


async def test_delivered_filter_days_includes_parcel_without_date(hass):
    shipments = [shipment_sample(event_dt=None, tz_id=None)]
    coordinator = DpdCoordinator(hass, MagicMock(), _mock_entry("days", 7))
    assert len(coordinator._apply_delivered_filter(shipments)) == 1


async def test_delivered_filter_parcels_limits_count(hass):
    shipments = [shipment_sample(parcel_number=f"P{i}") for i in range(10)]
    coordinator = DpdCoordinator(hass, MagicMock(), _mock_entry("parcels", 3))
    result = coordinator._apply_delivered_filter(shipments)
    assert len(result) == 3


# ---------------------------------------------------------------------------
# _apply_delivered_filter_canonical — DE's coordinator path (already-normalized
# parcels, reading ``delivered_at`` directly instead of DPD's raw status shape)
# ---------------------------------------------------------------------------


def test_delivered_filter_canonical_days_excludes_old_parcels():
    recent = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    old = (datetime.now(UTC) - timedelta(days=30)).isoformat()
    parcels = [
        {"barcode": "new", "delivered_at": recent},
        {"barcode": "old", "delivered_at": old},
    ]
    result = _apply_delivered_filter_canonical(parcels, _mock_entry("days", 7))
    assert [p["barcode"] for p in result] == ["new"]


def test_delivered_filter_canonical_includes_parcel_without_delivered_at():
    parcels = [{"barcode": "x", "delivered_at": None}]
    result = _apply_delivered_filter_canonical(parcels, _mock_entry("days", 7))
    assert len(result) == 1


def test_delivered_filter_canonical_ignores_unparseable_delivered_at():
    parcels = [{"barcode": "x", "delivered_at": "not-a-date"}]
    result = _apply_delivered_filter_canonical(parcels, _mock_entry("days", 7))
    assert len(result) == 1


def test_delivered_filter_canonical_parcels_limits_count():
    parcels = [{"barcode": f"P{i}", "delivered_at": None} for i in range(10)]
    result = _apply_delivered_filter_canonical(parcels, _mock_entry("parcels", 3))
    assert len(result) == 3


# ---------------------------------------------------------------------------
# DpdCoordinator._async_update_data
# ---------------------------------------------------------------------------


async def test_coordinator_splits_active_and_delivered(hass):
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        return_value={
            "incomingShipments": [
                shipment_sample("ORDER_CREATED", parcel_number="A"),
                shipment_sample("DELIVERED", parcel_number="B"),
            ],
            "sendingShipments": [shipment_sample("DELIVERED", parcel_number="C")],
        }
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry("days", 30))
    result = await coordinator._async_update_data()

    assert [s["barcode"] for s in result["incoming_active"]] == ["A"]
    assert [s["barcode"] for s in result["incoming_delivered"]] == ["B"]
    assert result["outgoing_active"] == []
    # Delivered outgoing shipments now land in their own bucket.
    assert [s["barcode"] for s in result["outgoing_delivered"]] == ["C"]


async def test_coordinator_applies_delivered_filter_to_outgoing(hass):
    recent = (datetime.now(UTC) - timedelta(days=2)).date().isoformat()
    old = (datetime.now(UTC) - timedelta(days=30)).date().isoformat()
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        return_value={
            "incomingShipments": [],
            "sendingShipments": [
                shipment_sample(
                    "DELIVERED",
                    parcel_number="new",
                    event_dt=None,
                    tz_id=None,
                    delivery_date=recent,
                ),
                shipment_sample(
                    "DELIVERED",
                    parcel_number="old",
                    event_dt=None,
                    tz_id=None,
                    delivery_date=old,
                ),
            ],
        }
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry("days", 7))
    result = await coordinator._async_update_data()

    assert [s["barcode"] for s in result["outgoing_delivered"]] == ["new"]


async def test_coordinator_handles_empty_response(hass):
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        return_value={
            "incomingShipments": [],
            "sendingShipments": [],
        }
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry())
    assert await coordinator._async_update_data() == {
        "incoming_active": [],
        "incoming_delivered": [],
        "outgoing_active": [],
        "outgoing_delivered": [],
    }


async def test_coordinator_raises_config_entry_auth_failed_on_auth_error(hass):

    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(side_effect=DpdAuthError("bad creds"))

    coordinator = DpdCoordinator(hass, client, _mock_entry())

    with pytest.raises(ConfigEntryAuthFailed):
        await coordinator._async_update_data()


async def test_coordinator_raises_update_failed_on_api_error(hass):

    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(side_effect=DpdApiError(500))

    coordinator = DpdCoordinator(hass, client, _mock_entry())

    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()


# ---------------------------------------------------------------------------
# DpdCoordinator._async_fetch_de — DPD Germany's SOAP backend
# ---------------------------------------------------------------------------


def _de_parcel(
    barcode: str,
    *,
    delivered: bool = False,
    delivered_at: str | None = None,
    planned_from: str | None = None,
) -> dict:
    """A minimal already-normalized parcel, matching normalize_parcel_de's shape."""
    return {
        "carrier": "DPD",
        "barcode": barcode,
        "status": ParcelStatus.DELIVERED
        if delivered
        else ParcelStatus.OUT_FOR_DELIVERY,
        "delivered": delivered,
        "delivered_at": delivered_at,
        "planned_from": planned_from,
        "planned_to": None,
        "raw": {},
    }


async def test_coordinator_de_splits_active_and_delivered(hass):
    de_session = MagicMock()
    coordinator = DpdCoordinator(
        hass, None, _mock_entry("days", 30), de_session=de_session
    )

    with patch(
        "custom_components.dpd.coordinator.async_get_all_parcels_de",
        new=AsyncMock(
            return_value=(
                [_de_parcel("A"), _de_parcel("B", delivered=True)],
                [_de_parcel("C", delivered=True)],
            )
        ),
    ):
        result = await coordinator._async_update_data()

    assert [p["barcode"] for p in result["incoming_active"]] == ["A"]
    assert [p["barcode"] for p in result["incoming_delivered"]] == ["B"]
    assert result["outgoing_active"] == []
    assert [p["barcode"] for p in result["outgoing_delivered"]] == ["C"]


async def test_coordinator_de_applies_canonical_delivered_filter(hass):
    recent = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    old = (datetime.now(UTC) - timedelta(days=30)).isoformat()
    de_session = MagicMock()
    coordinator = DpdCoordinator(
        hass, None, _mock_entry("days", 7), de_session=de_session
    )

    with patch(
        "custom_components.dpd.coordinator.async_get_all_parcels_de",
        new=AsyncMock(
            return_value=(
                [
                    _de_parcel("new", delivered=True, delivered_at=recent),
                    _de_parcel("old", delivered=True, delivered_at=old),
                ],
                [],
            )
        ),
    ):
        result = await coordinator._async_update_data()

    assert [p["barcode"] for p in result["incoming_delivered"]] == ["new"]


async def test_coordinator_de_raises_config_entry_auth_failed_on_auth_error(hass):

    de_session = MagicMock()
    coordinator = DpdCoordinator(hass, None, _mock_entry(), de_session=de_session)

    with (
        patch(
            "custom_components.dpd.coordinator.async_get_all_parcels_de",
            new=AsyncMock(side_effect=DpdAuthError("bad creds")),
        ),
        pytest.raises(ConfigEntryAuthFailed),
    ):
        await coordinator._async_update_data()


async def test_coordinator_de_logs_fetch_summary_and_raw_payload(hass, caplog):
    """Mirrors the general path's debug logging — without it, a successful
    poll leaves no trace that parcels were actually fetched/normalized."""
    de_session = MagicMock()
    coordinator = DpdCoordinator(hass, None, _mock_entry(), de_session=de_session)

    with (
        patch(
            "custom_components.dpd.coordinator.async_get_all_parcels_de",
            new=AsyncMock(return_value=([_de_parcel("A")], [])),
        ),
        caplog.at_level("DEBUG"),
    ):
        await coordinator._async_update_data()

    assert any("shipments fetched: 1 incoming" in r.message for r in caplog.records)
    assert any("raw parcels payload" in r.message for r in caplog.records)


async def test_coordinator_de_skips_raw_payload_log_when_empty(hass, caplog):
    de_session = MagicMock()
    coordinator = DpdCoordinator(hass, None, _mock_entry(), de_session=de_session)

    with (
        patch(
            "custom_components.dpd.coordinator.async_get_all_parcels_de",
            new=AsyncMock(return_value=([], [])),
        ),
        caplog.at_level("DEBUG"),
    ):
        await coordinator._async_update_data()

    assert not any("raw parcels payload" in r.message for r in caplog.records)


async def test_coordinator_de_raises_update_failed_on_api_error(hass):

    de_session = MagicMock()
    coordinator = DpdCoordinator(hass, None, _mock_entry(), de_session=de_session)

    with (
        patch(
            "custom_components.dpd.coordinator.async_get_all_parcels_de",
            new=AsyncMock(side_effect=DpdApiError(500)),
        ),
        pytest.raises(UpdateFailed),
    ):
        await coordinator._async_update_data()


@pytest.mark.asyncio
async def test_coordinator_de_captcha_is_a_failed_poll_not_a_reauth(hass):

    coordinator = DpdCoordinator(hass, None, _mock_entry(), de_session=MagicMock())

    with (
        patch(
            "custom_components.dpd.coordinator.async_get_all_parcels_de",
            new=AsyncMock(side_effect=DpdCaptchaError()),
        ),
        pytest.raises(UpdateFailed),
    ):
        await coordinator._async_update_data()


# ---------------------------------------------------------------------------
# DpdCoordinator._async_fetch_pl — DPD Poland's receiver inbox
# ---------------------------------------------------------------------------


def _pl_parcel(waybill: str, status: str = "HANDED_OVER_FOR_DELIVERY") -> dict:
    return {
        "waybill": waybill,
        "sender": {"name": "Example Shop"},
        "main_status": {"status": status, "date": "2026-09-09T08:00:00Z"},
        "statuses": [],
        "delivery": {"planned_delivery_date": None, "delivered_datetime": None},
    }


async def test_coordinator_pl_splits_active_and_delivered(hass):
    pl_session = MagicMock()
    pl_session.async_get_parcels = AsyncMock(
        return_value=[
            _pl_parcel("A"),
            _pl_parcel("B", status="DELIVERED"),
        ]
    )
    pl_session.async_get_parcel_detail = AsyncMock(return_value={})
    coordinator = DpdCoordinator(
        hass, None, _mock_entry("parcels", 10), pl_session=pl_session
    )

    result = await coordinator._async_update_data()

    assert [p["barcode"] for p in result["incoming_active"]] == ["A"]
    assert [p["barcode"] for p in result["incoming_delivered"]] == ["B"]
    assert result["outgoing_active"] == []
    assert result["outgoing_delivered"] == []
    pl_session.async_get_parcel_detail.assert_awaited_once_with("A")


async def test_coordinator_pl_merges_detail_payload_into_active_parcel(hass):
    pl_session = MagicMock()
    pl_session.async_get_parcels = AsyncMock(return_value=[_pl_parcel("A")])
    pl_session.async_get_parcel_detail = AsyncMock(
        return_value={
            "delivery": {
                "planned_delivery_date": "2026-09-10",
                "delivered_datetime": None,
            }
        }
    )
    coordinator = DpdCoordinator(hass, None, _mock_entry(), pl_session=pl_session)

    result = await coordinator._async_update_data()

    assert result["incoming_active"][0]["planned_from"] == "2026-09-10T00:00:00+02:00"


async def test_coordinator_pl_survives_a_timestamp_without_offset(hass):
    naive = _pl_parcel("A", status="DELIVERED")
    naive["delivery"]["delivered_datetime"] = "2026-09-10T10:00:00"
    aware = _pl_parcel("B", status="DELIVERED")
    aware["delivery"]["delivered_datetime"] = "2026-09-10T09:00:00Z"
    pl_session = MagicMock()
    pl_session.async_get_parcels = AsyncMock(return_value=[naive, aware])
    coordinator = DpdCoordinator(
        hass, None, _mock_entry("parcels", 10), pl_session=pl_session
    )

    result = await coordinator._async_update_data()

    assert [p["barcode"] for p in result["incoming_delivered"]] == ["B", "A"]
    coordinator.config_entry = _mock_entry("days", 7)
    assert (await coordinator._async_update_data())["incoming_delivered"] == []


@pytest.mark.parametrize(
    "error",
    [DpdApiError(500), aiohttp.ClientError(), TimeoutError(), ValueError("html")],
)
async def test_coordinator_pl_falls_back_to_undetailed_parcel_on_detail_failure(
    hass, error
):
    pl_session = MagicMock()
    pl_session.async_get_parcels = AsyncMock(return_value=[_pl_parcel("A")])
    pl_session.async_get_parcel_detail = AsyncMock(side_effect=error)
    coordinator = DpdCoordinator(hass, None, _mock_entry(), pl_session=pl_session)

    result = await coordinator._async_update_data()

    assert [p["barcode"] for p in result["incoming_active"]] == ["A"]


@pytest.mark.parametrize(
    "status",
    [
        "DELIVERED",
        "PICKED_UP",
        "PICKED_UP_SUBSTITUTE_POINT",
        "RETURNED_TO_SENDER",
        "EXPIRED_PICKUP",
        "EXPIRED_PICKUP_SUBSTITUTE_POINT",
    ],
)
async def test_coordinator_pl_does_not_fetch_detail_for_finished_parcels(hass, status):
    pl_session = MagicMock()
    pl_session.async_get_parcels = AsyncMock(
        return_value=[_pl_parcel("A", status=status)]
    )
    pl_session.async_get_parcel_detail = AsyncMock(return_value={})
    coordinator = DpdCoordinator(hass, None, _mock_entry(), pl_session=pl_session)

    await coordinator._async_update_data()

    pl_session.async_get_parcel_detail.assert_not_awaited()


async def test_coordinator_pl_raises_config_entry_auth_failed_on_auth_error(hass):

    pl_session = MagicMock()
    pl_session.async_get_parcels = AsyncMock(side_effect=DpdAuthError("bad creds"))
    coordinator = DpdCoordinator(hass, None, _mock_entry(), pl_session=pl_session)

    with pytest.raises(ConfigEntryAuthFailed):
        await coordinator._async_update_data()


async def test_coordinator_pl_raises_update_failed_on_api_error(hass):

    pl_session = MagicMock()
    pl_session.async_get_parcels = AsyncMock(side_effect=DpdApiError(500))
    coordinator = DpdCoordinator(hass, None, _mock_entry(), pl_session=pl_session)

    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()


# ---------------------------------------------------------------------------
# log_unknown_descriptions
# ---------------------------------------------------------------------------


def test_known_descriptions_are_not_logged(caplog):
    _unknown_descriptions_logged.clear()
    caplog.set_level("INFO", logger="custom_components.dpd.coordinator")
    log_unknown_descriptions(
        [
            shipment_sample("ORDER_CREATED"),
            shipment_sample("PARCEL_OUT_FOR_DELIVERY"),
            shipment_sample("DELIVERED"),
        ]
    )
    assert "not yet catalogued" not in caplog.text


def test_unknown_description_is_logged_once(caplog):
    _unknown_descriptions_logged.clear()
    caplog.set_level("INFO", logger="custom_components.dpd.coordinator")
    log_unknown_descriptions([shipment_sample("TIME_TRAVELLING")])
    log_unknown_descriptions([shipment_sample("TIME_TRAVELLING")])
    log_unknown_descriptions([shipment_sample("TIME_TRAVELLING")])
    assert caplog.text.count("TIME_TRAVELLING") == 1


def test_unknown_descriptions_each_logged_once(caplog):
    _unknown_descriptions_logged.clear()
    caplog.set_level("INFO", logger="custom_components.dpd.coordinator")
    log_unknown_descriptions(
        [
            shipment_sample("MYSTERY_ONE"),
            shipment_sample("MYSTERY_TWO"),
            shipment_sample("MYSTERY_ONE"),  # repeat — should not log again
        ]
    )
    assert caplog.text.count("MYSTERY_ONE") == 1
    assert caplog.text.count("MYSTERY_TWO") == 1


def test_missing_description_is_ignored(caplog):
    _unknown_descriptions_logged.clear()
    caplog.set_level("INFO", logger="custom_components.dpd.coordinator")
    log_unknown_descriptions(
        [{"parcelNumber": "X"}, {"parcelNumber": "Y", "status": {}}]
    )
    assert "not yet catalogued" not in caplog.text


# ---------------------------------------------------------------------------
# fmp_hashcode
# ---------------------------------------------------------------------------


def test_fmp_hashcode_picks_from_available_actions():
    assert fmp_hashcode(shipment_sample(fmp_hashcode="abc")) == "abc"


def test_fmp_hashcode_returns_none_when_action_missing():
    assert fmp_hashcode(shipment_sample()) is None


def test_fmp_hashcode_returns_none_when_actions_empty():
    shipment = shipment_sample()
    shipment["availableActions"] = {"FOLLOW_MY_PARCEL": []}
    assert fmp_hashcode(shipment) is None


def test_fmp_hashcode_returns_none_when_action_has_no_hashcode():
    shipment = shipment_sample()
    shipment["availableActions"] = {"FOLLOW_MY_PARCEL": [{}]}
    assert fmp_hashcode(shipment) is None


def test_fmp_hashcode_returns_none_for_empty_string():
    assert fmp_hashcode(shipment_sample(fmp_hashcode="")) is None


# ---------------------------------------------------------------------------
# shipment_planned_dt with Follow My Parcel window
# ---------------------------------------------------------------------------


def test_planned_dt_prefers_fmp_window_over_date_midnight():
    fmp = {
        "deliveryDate": "2026-06-17",
        "timeRange": {"from": "10:34:00", "to": "11:34:00"},
    }
    dt = shipment_planned_dt(
        shipment_sample(
            delivery_date="2026-06-17",
            tz_id="Europe/Amsterdam",
            fmp_window=fmp,
        )
    )
    assert dt is not None
    assert (dt.hour, dt.minute, dt.second) == (10, 34, 0)
    assert dt.tzinfo is not None


def test_planned_dt_falls_back_to_midnight_when_fmp_window_lacks_from():
    fmp = {"deliveryDate": "2026-06-17", "timeRange": {}}
    dt = shipment_planned_dt(
        shipment_sample(
            delivery_date="2026-06-17",
            tz_id="Europe/Amsterdam",
            fmp_window=fmp,
        )
    )
    assert dt is not None
    assert (dt.hour, dt.minute) == (0, 0)


def test_planned_dt_falls_back_to_midnight_when_fmp_from_is_garbage():
    fmp = {"deliveryDate": "2026-06-17", "timeRange": {"from": "not-a-time"}}
    dt = shipment_planned_dt(
        shipment_sample(
            delivery_date="2026-06-17",
            tz_id="Europe/Amsterdam",
            fmp_window=fmp,
        )
    )
    assert dt is not None
    assert (dt.hour, dt.minute) == (0, 0)


# ---------------------------------------------------------------------------
# DpdCoordinator._enrich_with_fmp
# ---------------------------------------------------------------------------


async def test_enrich_with_fmp_skips_shipments_without_hashcode(hass):
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value={"deliveryDate": "x"})
    coordinator = DpdCoordinator(hass, client, _mock_entry())

    await coordinator._enrich_with_fmp([shipment_sample("PARCEL_HANDED")])

    client.async_fmp_delivery_window.assert_not_called()


async def test_enrich_with_fmp_stores_window_on_shipment(hass):
    window = {
        "deliveryDate": "2026-06-17",
        "timeRange": {"from": "10:34:00", "to": "11:34:00"},
    }
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=window)
    coordinator = DpdCoordinator(hass, client, _mock_entry())

    shipment = shipment_sample("PARCEL_OUT_FOR_DELIVERY", fmp_hashcode="xyz123")
    await coordinator._enrich_with_fmp([shipment])

    client.async_fmp_delivery_window.assert_awaited_once_with("xyz123")
    assert shipment["fmpDeliveryDateAndTime"] == window


async def test_enrich_with_fmp_leaves_shipment_alone_when_window_unavailable(hass):
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    coordinator = DpdCoordinator(hass, client, _mock_entry())

    shipment = shipment_sample("PARCEL_OUT_FOR_DELIVERY", fmp_hashcode="xyz123")
    await coordinator._enrich_with_fmp([shipment])

    assert "fmpDeliveryDateAndTime" not in shipment


# ---------------------------------------------------------------------------
# DpdCoordinator._enrich_detail_cache
# ---------------------------------------------------------------------------


async def test_enrich_detail_cache_populates_receiver_weight_dimensions(hass):
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(
        return_value={
            "receiver": {"name": "Jane Doe"},
            "weight": 4.40,
            "dimensions": {"length": 31, "width": 23, "height": 17},
        }
    )
    coordinator = DpdCoordinator(hass, client, _mock_entry())

    shipment = shipment_sample("PARCEL_HANDED", parcel_number="01ABC")
    shipment["shipmentBUCode"] = "021"
    await coordinator._enrich_detail_cache([shipment], [])

    client.async_get_parcel_detail.assert_awaited_once_with(
        "01ABC", shipment_bu_code="021", parcel_type="INCOMING"
    )
    assert coordinator._detail_cache == {
        "01ABC": {
            "receiver_name": "Jane Doe",
            "weight": 4.40,
            "dimensions": {
                "length": 31,
                "width": 23,
                "height": 17,
                "text": "31 x 23 x 17 cm",
            },
            # History off by default → None; status remembered for refresh.
            "history": None,
            "extra": {},
            "_status_description": "PARCEL_HANDED",
            "_parcel_shop": False,
            "event": None,
            "reached_pickup": False,
        }
    }


async def test_enrich_detail_cache_uses_outgoing_parcel_type(hass):
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(
        return_value={
            "receiver": {"name": "Out Receiver"},
            "weight": None,
            "dimensions": None,
        }
    )
    coordinator = DpdCoordinator(hass, client, _mock_entry())

    shipment = shipment_sample("PARCEL_HANDED", parcel_number="01OUT")
    await coordinator._enrich_detail_cache([], [shipment])

    args = client.async_get_parcel_detail.await_args
    assert args.kwargs["parcel_type"] == "OUTGOING"


async def test_enrich_detail_cache_caches_failure_and_skips_same_status(hass):
    """A failed detail call is cached so we don't retry on every refresh
    and hammer DPD when the endpoint is flaky."""
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    coordinator = DpdCoordinator(hass, client, _mock_entry())

    shipment = shipment_sample("PARCEL_HANDED", parcel_number="01ABC")
    await coordinator._enrich_detail_cache([shipment], [])
    assert coordinator._detail_cache == {
        "01ABC": {
            "_failed": True,
            "_status_description": "PARCEL_HANDED",
            "_failed_at": ANY,
        }
    }

    # Same status again → no new call.
    await coordinator._enrich_detail_cache([shipment], [])
    assert client.async_get_parcel_detail.await_count == 1


async def test_enrich_detail_cache_retries_failure_without_timestamp(hass):
    """A failure entry without ``_failed_at`` counts as old, not as a crash."""
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    coordinator = DpdCoordinator(hass, client, _mock_entry())
    coordinator._detail_cache["01ABC"] = {
        "_failed": True,
        "_status_description": "PARCEL_HANDED",
    }

    await coordinator._enrich_detail_cache(
        [shipment_sample("PARCEL_HANDED", parcel_number="01ABC")], []
    )
    assert client.async_get_parcel_detail.await_count == 1


async def test_enrich_detail_cache_retries_failure_on_status_change(hass):
    """A cached failure is retried once the parcel's status moves, so one
    hiccup does not mean missing receiver/weight until an HA restart."""
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    coordinator = DpdCoordinator(hass, client, _mock_entry())

    await coordinator._enrich_detail_cache(
        [shipment_sample("PARCEL_HANDED", parcel_number="01ABC")], []
    )
    assert client.async_get_parcel_detail.await_count == 1

    client.async_get_parcel_detail = AsyncMock(
        return_value={
            "receiver": {"name": "Jane Doe"},
            "weight": 1.2,
            "dimensions": None,
        }
    )
    await coordinator._enrich_detail_cache(
        [shipment_sample("IN_TRANSIT", parcel_number="01ABC")], []
    )
    assert client.async_get_parcel_detail.await_count == 1
    cached = coordinator._detail_cache["01ABC"]
    assert cached["receiver_name"] == "Jane Doe"
    assert not cached.get("_failed")


async def test_enrich_detail_cache_skips_already_cached_barcodes(hass):
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock()
    coordinator = DpdCoordinator(hass, client, _mock_entry())
    coordinator._detail_cache = {
        "01ABC": {"receiver_name": "Cached Person", "weight": 1.0, "dimensions": None}
    }

    await coordinator._enrich_detail_cache(
        [shipment_sample("PARCEL_HANDED", parcel_number="01ABC")], []
    )

    client.async_get_parcel_detail.assert_not_called()
    assert coordinator._detail_cache["01ABC"]["receiver_name"] == "Cached Person"


def _delivery(delivery_type: str, description: str = "PARCEL_HANDED") -> dict:
    shipment = shipment_sample(
        description, parcel_number="01ABC", fmp_hashcode="secret-hash"
    )
    shipment["status"]["deliveryType"] = delivery_type
    return shipment


def _reroute_client(*details: dict | None) -> MagicMock:
    client = MagicMock()
    client.bu = "DPD-NL"
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(side_effect=details)
    return client


async def _poll_one(coordinator, client, shipment: dict) -> dict:
    client.async_get_parcels = AsyncMock(return_value=envelope([shipment]))
    return (await coordinator._async_update_data())["incoming_active"][0]


async def test_reroute_to_a_shop_reads_the_detail_again(hass):
    client = _reroute_client(
        {"receiver": {"name": "Jane Doe"}}, {"receiver": {"name": "Example Shop"}}
    )
    coordinator = DpdCoordinator(hass, client, _mock_entry())

    first = await _poll_one(coordinator, client, _delivery("HOME"))
    assert (first["receiver"], first["pickup_point"]) == ("Jane Doe", None)

    for _ in range(2):
        shop = await _poll_one(coordinator, client, _delivery("PARCELSHOP"))
        assert (shop["receiver"], shop["pickup_point"]) == (None, "Example Shop")
    assert client.async_get_parcel_detail.await_count == 2


async def test_reroute_with_a_failed_detail_never_shows_the_person_as_shop(hass):
    client = _reroute_client(
        {
            "receiver": {"name": "Jane Doe"},
            "weight": 2.0,
            "status": {"countryCode": "NL"},
        },
        None,
    )
    coordinator = DpdCoordinator(hass, client, _mock_entry())
    await _poll_one(coordinator, client, _delivery("HOME"))

    for _ in range(2):
        shop = await _poll_one(coordinator, client, _delivery("PARCELSHOP"))
        assert (shop["receiver"], shop["pickup_point"]) == (None, None)
        assert shop["weight"] == 2.0
    # The failure waits for its retry moment like any other.
    assert client.async_get_parcel_detail.await_count == 2


async def test_live_tracking_sign_in_is_used_but_not_published(hass, caplog):
    client = _reroute_client({})
    coordinator = DpdCoordinator(hass, client, _mock_entry())
    shipment = _delivery("HOME", "PARCEL_OUT_FOR_DELIVERY")
    shipment["availableActions"]["FOLLOW_MY_PARCEL"][0].update(
        url="https://example.com/secret-hash", state="ENABLED"
    )

    with caplog.at_level("DEBUG", logger="custom_components.dpd"):
        parcel = await _poll_one(coordinator, client, shipment)

    client.async_fmp_delivery_window.assert_awaited_once_with("secret-hash")
    assert parcel["raw"]["availableActions"] == {
        "FOLLOW_MY_PARCEL": [{"state": "ENABLED"}]
    }
    assert "raw parcels payload" in caplog.text
    assert "secret-hash" not in caplog.text


# ---------------------------------------------------------------------------
# Multi-parcel shipments — the siblings the parcels list leaves out
# ---------------------------------------------------------------------------

MASTER = "01MASTER000001"
CHILD = "01MASTER000002"


def _master_listed(description: str = "DELIVERED") -> dict:
    """The one entry the parcels list carries for a two-parcel shipment."""
    shipment = shipment_sample(
        description, parcel_number=MASTER, event_dt="2026-11-04T12:00:00"
    )
    shipment["senderName"] = "Example Shop"
    shipment["shipmentBUCode"] = "010"
    return shipment


def _detail_client(child_details: list[dict | None], master_fails: int = 0):
    """A client whose detail call answers for the master, then the child.

    The master's detail lists both parcels, after ``master_fails`` failed
    calls; each child call takes the next answer from ``child_details``
    (``None`` = a failed call).
    """
    answers = iter(child_details)
    failures = iter([None] * master_fails)

    async def detail(number, **_kwargs):
        if number == MASTER:
            # Plus the junk a schema change could bring, which is skipped.
            master = detail_sample(MASTER, "DELIVERED", parcels=[MASTER, CHILD])
            master["parcels"] += ["", None]
            return next(failures, master)
        return next(answers)

    client = MagicMock()
    client.async_get_parcels = AsyncMock(return_value=envelope([_master_listed()]))
    client.async_get_parcel_detail = AsyncMock(side_effect=detail)
    return client


def _child_calls(client: MagicMock) -> list:
    return [
        call
        for call in client.async_get_parcel_detail.await_args_list
        if call.args[0] == CHILD
    ]


def test_shipment_from_detail_keeps_only_list_keys():
    detail = detail_sample(CHILD, parcels=[MASTER, CHILD])

    assert shipment_from_detail(detail) == {
        "parcelNumber": CHILD,
        "shipmentId": MASTER,
        "status": detail["status"],
        "refused": False,
        "shipmentBUCode": "010",
        "shipmentType": "SHIPMENT",
    }


async def test_coordinator_adds_sibling_the_parcels_list_leaves_out(hass):
    """A delivered master no longer hides a sibling still on its way."""
    client = _detail_client(
        [detail_sample(CHILD, "IN_TRANSIT", parcels=[MASTER, CHILD], weight=4.9)]
    )
    coordinator = DpdCoordinator(hass, client, _mock_entry("parcels", 10))

    result = await coordinator._async_update_data()

    assert [p["barcode"] for p in result["incoming_active"]] == [CHILD]
    assert [p["barcode"] for p in result["incoming_delivered"]] == [MASTER]
    child = result["incoming_active"][0]
    assert child["status"] == ParcelStatus.IN_TRANSIT
    # The list's name for the shipment's sender, not the detail's.
    assert child["sender"] == "Example Shop"
    assert child["receiver"] == "Jane Doe"
    assert child["weight"] == 4.9
    assert child["raw"]["shipmentId"] == MASTER
    assert "receiver" not in child["raw"]
    # Asked on the master's business unit, as an incoming parcel.
    assert _child_calls(client)[0].kwargs == {
        "shipment_bu_code": "010",
        "parcel_type": "INCOMING",
    }


async def test_coordinator_sibling_sender_falls_back_to_its_detail(hass):
    """Without a sender on the list entry, the sibling's own detail names it."""
    client = _detail_client(
        [detail_sample(CHILD, "IN_TRANSIT", parcels=[MASTER, CHILD])]
    )
    listed = _master_listed()
    del listed["senderName"]
    client.async_get_parcels = AsyncMock(return_value=envelope([listed]))
    coordinator = DpdCoordinator(hass, client, _mock_entry("parcels", 10))

    result = await coordinator._async_update_data()

    assert result["incoming_active"][0]["sender"] == "Example Shop B.V."


async def test_coordinator_refetches_sibling_until_delivered(hass):
    client = _detail_client(
        [
            detail_sample(CHILD, "IN_TRANSIT", parcels=[MASTER, CHILD]),
            detail_sample(
                CHILD,
                "DELIVERED",
                parcels=[MASTER, CHILD],
                event_dt="2026-11-07T11:02:00",
            ),
        ]
    )
    # Retention keeps only the newest delivered parcel: a sibling goes through
    # it like any listed parcel.
    coordinator = DpdCoordinator(hass, client, _mock_entry("parcels", 1))

    await coordinator._async_update_data()
    result = await coordinator._async_update_data()

    assert result["incoming_active"] == []
    assert [p["barcode"] for p in result["incoming_delivered"]] == [CHILD]
    assert len(_child_calls(client)) == 2

    # Delivered is final: kept as it was, never fetched again.
    result = await coordinator._async_update_data()
    assert [p["barcode"] for p in result["incoming_delivered"]] == [CHILD]
    assert len(_child_calls(client)) == 2


async def test_coordinator_does_not_fetch_sibling_the_list_carries(hass):
    master = _master_listed("IN_TRANSIT")
    child = shipment_sample("IN_TRANSIT", parcel_number=CHILD)
    client = MagicMock()
    client.async_get_parcels = AsyncMock(return_value=envelope([master, child]))
    client.async_get_parcel_detail = AsyncMock(
        side_effect=lambda number, **_kwargs: detail_sample(
            number, "IN_TRANSIT", parcels=[MASTER, CHILD]
        )
    )
    coordinator = DpdCoordinator(hass, client, _mock_entry())

    result = await coordinator._async_update_data()

    assert sorted(p["barcode"] for p in result["incoming_active"]) == [MASTER, CHILD]
    # One enrichment call each, nothing more.
    assert client.async_get_parcel_detail.await_count == 2


async def test_coordinator_failed_sibling_detail_keeps_last_record(hass):
    client = _detail_client(
        [
            None,
            detail_sample(CHILD, "IN_TRANSIT", parcels=[MASTER, CHILD]),
            # An answer about another parcel counts as a failed call.
            detail_sample(MASTER, "DELIVERED", parcels=[MASTER, CHILD]),
        ]
    )
    coordinator = DpdCoordinator(hass, client, _mock_entry("parcels", 10))

    # No record yet: left out, and asked again on the next poll.
    result = await coordinator._async_update_data()
    assert result["incoming_active"] == []

    result = await coordinator._async_update_data()
    assert [p["barcode"] for p in result["incoming_active"]] == [CHILD]

    # A failed refetch keeps what the last good one said.
    result = await coordinator._async_update_data()
    assert [p["barcode"] for p in result["incoming_active"]] == [CHILD]
    assert len(_child_calls(client)) == 3


async def test_coordinator_retries_failed_master_detail_after_an_hour(hass):
    """A delivered master's status never moves, so its failure has to age out."""
    client = _detail_client(
        [detail_sample(CHILD, "IN_TRANSIT", parcels=[MASTER, CHILD])],
        master_fails=1,
    )
    coordinator = DpdCoordinator(hass, client, _mock_entry("parcels", 10))

    await coordinator._async_update_data()
    result = await coordinator._async_update_data()
    assert result["incoming_active"] == []
    assert client.async_get_parcel_detail.await_count == 1

    coordinator._detail_cache[MASTER]["_failed_at"] -= timedelta(hours=1)
    result = await coordinator._async_update_data()
    assert [p["barcode"] for p in result["incoming_active"]] == [CHILD]


# ---------------------------------------------------------------------------
# DpdCoordinator._enrich_uk_tracking_cache
# ---------------------------------------------------------------------------


async def test_enrich_uk_tracking_cache_populates_resolved_code(hass):
    client = MagicMock()
    client.async_get_uk_tracking_code = AsyncMock(return_value="01234567890123*99999")
    coordinator = DpdCoordinator(hass, client, _mock_entry())

    shipment = shipment_sample(
        "PARCEL_OUT_FOR_DELIVERY", parcel_number="01234567890123"
    )
    await coordinator._enrich_uk_tracking_cache([shipment])

    client.async_get_uk_tracking_code.assert_awaited_once_with("01234567890123")
    assert coordinator._uk_tracking_cache == {"01234567890123": "01234567890123*99999"}


async def test_enrich_uk_tracking_cache_caches_failure_without_retry(hass):
    client = MagicMock()
    client.async_get_uk_tracking_code = AsyncMock(return_value=None)
    coordinator = DpdCoordinator(hass, client, _mock_entry())

    shipment = shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="01ABC")
    await coordinator._enrich_uk_tracking_cache([shipment])
    await coordinator._enrich_uk_tracking_cache([shipment])

    assert coordinator._uk_tracking_cache == {"01ABC": None}
    client.async_get_uk_tracking_code.assert_awaited_once()


async def test_enrich_uk_tracking_cache_skips_already_cached_barcodes(hass):
    client = MagicMock()
    client.async_get_uk_tracking_code = AsyncMock()
    coordinator = DpdCoordinator(hass, client, _mock_entry())
    coordinator._uk_tracking_cache = {"01ABC": "01ABC*999"}

    await coordinator._enrich_uk_tracking_cache(
        [shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="01ABC")]
    )

    client.async_get_uk_tracking_code.assert_not_called()
    assert coordinator._uk_tracking_cache["01ABC"] == "01ABC*999"


async def test_async_update_data_only_enriches_uk_tracking_for_uk_bu(hass):
    client = MagicMock()
    client.bu = "DPD-NL"
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_uk_tracking_code = AsyncMock()
    client.async_get_parcels = AsyncMock(
        return_value={
            "incomingShipments": [shipment_sample("ORDER_CREATED", parcel_number="A")],
            "sendingShipments": [],
        }
    )
    coordinator = DpdCoordinator(hass, client, _mock_entry())

    await coordinator._async_update_data()

    client.async_get_uk_tracking_code.assert_not_called()


async def test_async_update_data_resolves_uk_tracking_url_for_uk_bu(hass):
    client = MagicMock()
    client.bu = "DPD-UK"
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_uk_tracking_code = AsyncMock(return_value="01234567890123*99999")
    client.async_get_parcels = AsyncMock(
        return_value={
            "incomingShipments": [
                shipment_sample("ORDER_CREATED", parcel_number="01234567890123")
            ],
            "sendingShipments": [],
        }
    )
    coordinator = DpdCoordinator(hass, client, _mock_entry())

    result = await coordinator._async_update_data()

    client.async_get_uk_tracking_code.assert_awaited_once_with("01234567890123")
    assert result["incoming_active"][0]["url"] == (
        "https://track.dpd.co.uk/parcels/01234567890123*99999"
    )


# ---------------------------------------------------------------------------
# map_parcel_status
# ---------------------------------------------------------------------------


def test_map_status_order_created_is_registered():
    assert (
        map_parcel_status(shipment_sample("ORDER_CREATED")) == ParcelStatus.REGISTERED
    )


def test_map_status_handed_in_transit_at_center_all_map_to_in_transit():
    assert (
        map_parcel_status(shipment_sample("PARCEL_HANDED")) == ParcelStatus.IN_TRANSIT
    )
    assert map_parcel_status(shipment_sample("IN_TRANSIT")) == ParcelStatus.IN_TRANSIT
    assert (
        map_parcel_status(shipment_sample("AT_DELIVERY_CENTER"))
        == ParcelStatus.IN_TRANSIT
    )


def test_map_status_parcel_out_for_delivery_is_out_for_delivery():
    assert (
        map_parcel_status(shipment_sample("PARCEL_OUT_FOR_DELIVERY"))
        == ParcelStatus.OUT_FOR_DELIVERY
    )


def test_map_status_delivered_is_delivered():
    assert map_parcel_status(shipment_sample("DELIVERED")) == ParcelStatus.DELIVERED


def test_map_status_parcelshop_and_return_statuses():
    """Statuses confirmed from the myDPD app (never seen in early sample data)."""
    assert (
        map_parcel_status(shipment_sample("AVAILABLE_FOR_COLLECTION"))
        == ParcelStatus.AT_PICKUP_POINT
    )
    assert (
        map_parcel_status(shipment_sample("RETURN_TO_SENDER")) == ParcelStatus.RETURNING
    )
    assert (
        map_parcel_status(shipment_sample("UNSUCCESSFUL_DELIVERY_ATTEMPT"))
        == ParcelStatus.IN_TRANSIT
    )


def test_new_parcelshop_statuses_are_known_and_not_logged(caplog):
    """The new descriptions are in KNOWN_DESCRIPTIONS → no 'unrecognised' warning."""
    log_unknown_descriptions(
        [
            shipment_sample("AVAILABLE_FOR_COLLECTION"),
            shipment_sample("RETURN_TO_SENDER"),
            shipment_sample("UNSUCCESSFUL_DELIVERY_ATTEMPT"),
        ]
    )
    assert "issues/new" not in caplog.text


def test_map_status_unknown_description_falls_back_to_unknown():
    assert map_parcel_status(shipment_sample("INVENTED_BY_DPD")) == ParcelStatus.UNKNOWN


def test_map_status_missing_status_field_falls_back_to_unknown():
    assert map_parcel_status({"parcelNumber": "X"}) == ParcelStatus.UNKNOWN


# ---------------------------------------------------------------------------
# _tracking_url
# ---------------------------------------------------------------------------


def test_tracking_url_built_from_parcel_number():
    assert _tracking_url({"parcelNumber": "01ABC"}) == (
        "https://www.dpdgroup.com/nl/mydpd/my-parcels/search?parcelNumber=01ABC"
    )


def test_tracking_url_uses_bu_country_segment():
    assert _tracking_url({"parcelNumber": "01ABC"}, "DPD-DE") == (
        "https://www.dpdgroup.com/de/mydpd/my-parcels/search?parcelNumber=01ABC"
    )
    assert _tracking_url({"parcelNumber": "01ABC"}, "DPD-CH") == (
        "https://www.dpdgroup.com/ch/mydpd/my-parcels/search?parcelNumber=01ABC"
    )


def test_tracking_url_uses_override_for_non_dpd_prefixed_brands():
    """BRT (Italy) is a wholly separate domain; CHR-PT (Portugal) keeps mydpd."""
    assert _tracking_url({"parcelNumber": "01ABC"}, "BRT") == (
        "https://www.mybrt.it/it/mybrt/my-parcels/incoming?parcelNumber=01ABC"
    )
    assert _tracking_url({"parcelNumber": "01ABC"}, "CHR-PT") == (
        "https://www.dpdgroup.com/pt/mydpd/my-parcels/search?parcelNumber=01ABC"
    )


def test_tracking_url_uses_nl_interim_override_for_uk():
    """DPD-UK has no confirmed tracking link yet (see discussions/14) — it
    falls back to the confirmed-working NL page rather than the unconfirmed
    default-derived /uk/ segment, which public evidence says doesn't exist."""
    assert _tracking_url({"parcelNumber": "01ABC"}, "DPD-UK") == (
        "https://www.dpdgroup.com/nl/mydpd/my-parcels/search?parcelNumber=01ABC"
    )


def test_tracking_url_returns_none_without_parcel_number():
    assert _tracking_url({}) is None
    assert _tracking_url({"parcelNumber": ""}) is None


# ---------------------------------------------------------------------------
# normalize_parcel
# ---------------------------------------------------------------------------


def test_normalize_returns_carrier_agnostic_keys():
    raw = shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="01XYZ")
    raw["senderName"] = "Acme Webshop"
    raw["status"]["deliveryType"] = "HOME"
    normalized = normalize_parcel(raw)
    assert normalized["carrier"] == "DPD"
    assert normalized["barcode"] == "01XYZ"
    assert normalized["sender"] == "Acme Webshop"
    assert normalized["receiver"] is None
    assert normalized["weight"] is None
    assert normalized["dimensions"] is None
    assert normalized["status"] == ParcelStatus.OUT_FOR_DELIVERY
    assert normalized["raw_status"] == "PARCEL_OUT_FOR_DELIVERY"
    assert normalized["delivered"] is False
    assert normalized["pickup"] is False
    assert normalized["pickup_point"] is None
    assert normalized["url"].endswith("parcelNumber=01XYZ")
    assert normalized["raw"] is raw  # original payload preserved by identity


def test_capabilities_are_known_values():
    """A typo here would silently misreport this carrier on the docs site."""
    for variant, fields in CAPABILITIES_BY_VARIANT.items():
        assert fields <= KNOWN_CAPABILITIES, variant


def test_pending_capabilities_are_known_values_for_known_variants():
    """Same docs-site risk as the declaration above, same guard."""

    for variant, fields in PENDING_CAPABILITIES_BY_VARIANT.items():
        assert variant in CAPABILITIES_BY_VARIANT, variant
        assert fields <= KNOWN_CAPABILITIES, variant
        # A field cannot be both populated and awaiting data.
        assert not (fields & CAPABILITIES_BY_VARIANT[variant]), variant


def test_capabilities_match_normalize_parcel():
    """CAPABILITIES_BY_VARIANT["Other"] must agree with
    test_normalize_returns_carrier_agnostic_keys and
    test_normalize_carries_weight_and_dimensions_when_provided — both exercise
    the general (myDPD) normalize_parcel(), not DE's. See
    countries/test_de.py for the DE-side equivalent."""
    assert CAPABILITIES_BY_VARIANT["Other"] == {
        "weight",
        "dimensions",
        "delivery_window",
        "pickup_point",
        "url",
        "history",
    }


def test_normalize_url_country_segment_follows_bu():
    raw = shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="01XYZ")
    normalized = normalize_parcel(raw, bu="DPD-DE")
    assert normalized["url"].startswith("https://www.dpdgroup.com/de/mydpd/")


def test_normalize_url_uses_uk_tracking_code_when_resolved():
    raw = shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="01XYZ")
    normalized = normalize_parcel(
        raw, bu="DPD-UK", uk_tracking_code="01234567890123*99999"
    )
    assert normalized["url"] == ("https://track.dpd.co.uk/parcels/01234567890123*99999")


def test_normalize_url_falls_back_to_nl_when_uk_code_unresolved():
    """No live track.dpd.co.uk match yet (or the lookup failed) — the NL
    myDPD page (BU_COUNTRY_OVERRIDES["DPD-UK"]) is the deliberate fallback."""
    raw = shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="01XYZ")
    normalized = normalize_parcel(raw, bu="DPD-UK", uk_tracking_code=None)
    assert normalized["url"] == (
        "https://www.dpdgroup.com/nl/mydpd/my-parcels/search?parcelNumber=01XYZ"
    )


def test_normalize_carries_receiver_when_provided():
    raw = shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="01XYZ")
    normalized = normalize_parcel(raw, receiver="Jane Doe")
    assert normalized["receiver"] == "Jane Doe"


def test_normalize_carries_weight_and_dimensions_when_provided():
    raw = shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="01XYZ")
    dims = {"length": 31, "width": 23, "height": 17}
    normalized = normalize_parcel(raw, weight=4.40, dimensions=dims)
    assert normalized["weight"] == 4.40
    assert normalized["dimensions"] == dims


def test_normalize_marks_pickup_for_parcelshop_delivery():
    raw = shipment_sample("PARCEL_OUT_FOR_DELIVERY")
    raw["status"]["deliveryType"] = "PARCELSHOP"
    assert normalize_parcel(raw)["pickup"] is True


def test_normalize_repurposes_receiver_as_pickup_point_for_parcelshop_delivery():
    """DPD's detail call returns the ParcelShop's name in receiver.name, not
    a person, for a PARCELSHOP delivery — that becomes pickup_point instead."""
    raw = shipment_sample("PARCEL_OUT_FOR_DELIVERY")
    raw["status"]["deliveryType"] = "PARCELSHOP"
    normalized = normalize_parcel(raw, receiver="AlzaBox Jilove u Prahy Sokol")
    assert normalized["pickup_point"] == "AlzaBox Jilove u Prahy Sokol"
    assert normalized["receiver"] is None


def test_normalize_carries_receiver_for_home_delivery():
    raw = shipment_sample("PARCEL_OUT_FOR_DELIVERY")
    raw["status"]["deliveryType"] = "HOME"
    normalized = normalize_parcel(raw, receiver="Jane Doe")
    assert normalized["receiver"] == "Jane Doe"
    assert normalized["pickup_point"] is None


def test_normalize_delivered_parcel_carries_delivered_at_not_planned_window():
    raw = shipment_sample(
        "DELIVERED",
        delivery_date="2026-06-05",
        event_dt="2026-06-05T14:23:12",
        tz_id="Europe/Amsterdam",
    )
    normalized = normalize_parcel(raw)
    assert normalized["delivered"] is True
    assert normalized["delivered_at"] is not None
    assert "2026-06-05T14:23:12" in normalized["delivered_at"]
    assert normalized["planned_from"] is None
    assert normalized["planned_to"] is None


def test_normalize_active_parcel_derives_planned_window_from_fmp():
    raw = shipment_sample(
        "PARCEL_OUT_FOR_DELIVERY",
        delivery_date="2026-06-17",
        tz_id="Europe/Amsterdam",
        fmp_window={
            "deliveryDate": "2026-06-17",
            "timeRange": {"from": "10:34:00", "to": "11:34:00"},
        },
    )
    normalized = normalize_parcel(raw)
    assert normalized["planned_from"].startswith("2026-06-17T10:34:00")
    assert normalized["planned_to"].startswith("2026-06-17T11:34:00")


def test_normalize_does_not_mutate_raw_payload():
    raw = shipment_sample(
        "PARCEL_OUT_FOR_DELIVERY",
        delivery_date="2026-06-22",
        tz_id="Europe/Amsterdam",
        delivery_time_from="21:03:00",
        delivery_time_to="22:03:00",
    )
    snapshot = set(raw.keys())
    normalized = normalize_parcel(raw)
    assert set(normalized["raw"].keys()) == snapshot
    assert "plannedDeliveryFrom" not in normalized["raw"]
    assert "plannedDeliveryTo" not in normalized["raw"]


# ---------------------------------------------------------------------------
# shipment_planned_window (from, to)
# ---------------------------------------------------------------------------


def test_planned_window_returns_fmp_range_when_available():
    fmp = {
        "deliveryDate": "2026-06-17",
        "timeRange": {"from": "10:34:00", "to": "11:34:00"},
    }
    start, end = shipment_planned_window(
        shipment_sample(
            delivery_date="2026-06-17",
            tz_id="Europe/Amsterdam",
            fmp_window=fmp,
        )
    )
    assert start is not None and end is not None
    assert (start.hour, start.minute) == (10, 34)
    assert (end.hour, end.minute) == (11, 34)
    assert start.tzinfo is not None
    assert end.tzinfo is not None


def test_planned_window_full_day_when_only_date_known():
    start, end = shipment_planned_window(
        shipment_sample(
            delivery_date="2026-06-17",
            tz_id="Europe/Amsterdam",
        )
    )
    assert start is not None and end is not None
    assert (start.hour, start.minute, start.second) == (0, 0, 0)
    assert (end.hour, end.minute, end.second) == (23, 59, 59)
    assert start.date() == end.date()


def test_planned_window_returns_none_when_no_date():
    assert shipment_planned_window({}) == (None, None)


def test_planned_window_full_day_when_fmp_lacks_from_or_to():
    fmp = {"deliveryDate": "2026-06-17", "timeRange": {"from": "10:34:00"}}
    start, end = shipment_planned_window(
        shipment_sample(
            delivery_date="2026-06-17",
            tz_id="Europe/Amsterdam",
            fmp_window=fmp,
        )
    )
    # No `to` in FMP → fall back to the top-level / full-day window
    assert (start.hour, end.hour) == (0, 23)


def test_planned_window_uses_top_level_delivery_time_when_fmp_absent():
    start, end = shipment_planned_window(
        shipment_sample(
            delivery_date="2026-06-22",
            tz_id="Europe/Amsterdam",
            delivery_time_from="21:03:00",
            delivery_time_to="22:03:00",
        )
    )
    assert start is not None and end is not None
    assert (start.hour, start.minute) == (21, 3)
    assert (end.hour, end.minute) == (22, 3)
    assert start.tzinfo is not None
    assert end.tzinfo is not None


def test_planned_window_top_level_takes_precedence_over_full_day_fallback():
    # Only one bound present → fall back to full-day, not a half-window.
    start, end = shipment_planned_window(
        shipment_sample(
            delivery_date="2026-06-22",
            tz_id="Europe/Amsterdam",
            delivery_time_from="21:03:00",
        )
    )
    assert (start.hour, end.hour) == (0, 23)


# ---------------------------------------------------------------------------
# Coordinator publishes planned windows without mutating raw payloads
# ---------------------------------------------------------------------------


async def test_coordinator_publishes_planned_window_without_touching_raw(hass):
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        return_value={
            "incomingShipments": [
                shipment_sample(
                    "ORDER_CREATED", parcel_number="A", delivery_date="2026-06-17"
                ),
                shipment_sample(
                    "DELIVERED", parcel_number="B", delivery_date="2026-06-10"
                ),
            ],
            "sendingShipments": [
                shipment_sample(
                    "PARCEL_HANDED", parcel_number="C", delivery_date="2026-06-18"
                ),
            ],
        }
    )
    client.async_fmp_delivery_window = AsyncMock(return_value=None)

    coordinator = DpdCoordinator(hass, client, _mock_entry("days", 30))
    result = await coordinator._async_update_data()

    # Active buckets carry the from/to on the normalised fields; delivered
    # parcels clear them because delivered_at carries the truth instead.
    for parcel in result["incoming_active"] + result["outgoing_active"]:
        assert parcel["planned_from"] is not None
        assert parcel["planned_to"] is not None
    for parcel in result["incoming_delivered"]:
        assert parcel["planned_from"] is None
        assert parcel["planned_to"] is None

    # `raw` must be pristine — no derived plannedDelivery* fields leaked in.
    for bucket in (
        "incoming_active",
        "incoming_delivered",
        "outgoing_active",
        "outgoing_delivered",
    ):
        for parcel in result[bucket]:
            assert "plannedDeliveryFrom" not in parcel["raw"]
            assert "plannedDeliveryTo" not in parcel["raw"]


# ---------------------------------------------------------------------------
# Parcel events
# ---------------------------------------------------------------------------


def _capture(hass, event_type: str) -> list:
    events: list = []
    hass.bus.async_listen(event_type, events.append)
    return events


async def test_first_refresh_suppresses_registered_events(hass):
    """Parcels present on the first poll do not yield registered events."""
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        return_value={
            "incomingShipments": [
                shipment_sample("ORDER_CREATED", parcel_number="A"),
                shipment_sample("PARCEL_HANDED", parcel_number="B"),
            ],
            "sendingShipments": [],
        }
    )
    client.async_fmp_delivery_window = AsyncMock(return_value=None)

    coordinator = DpdCoordinator(hass, client, _mock_entry())
    captured = _capture(hass, "dpd_parcel_registered")

    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert captured == []


async def test_second_refresh_fires_registered_event_for_new_parcel(hass):
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        side_effect=[
            {
                "incomingShipments": [
                    shipment_sample("PARCEL_HANDED", parcel_number="A")
                ],
                "sendingShipments": [],
            },
            {
                "incomingShipments": [
                    shipment_sample("PARCEL_HANDED", parcel_number="A"),
                    shipment_sample("ORDER_CREATED", parcel_number="NEW"),
                ],
                "sendingShipments": [],
            },
        ]
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry())
    await coordinator._async_update_data()

    captured = _capture(hass, "dpd_parcel_registered")
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert len(captured) == 1
    payload = captured[0].data
    assert payload["barcode"] == "NEW"
    assert payload["status"] == ParcelStatus.REGISTERED
    assert payload["carrier"] == "DPD"


async def test_status_change_fires_status_changed_event(hass):
    """A known parcel whose status transitions yields one status_changed event."""
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        side_effect=[
            {
                "incomingShipments": [
                    shipment_sample("PARCEL_HANDED", parcel_number="A")
                ],
                "sendingShipments": [],
            },
            {
                "incomingShipments": [
                    shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="A"),
                ],
                "sendingShipments": [],
            },
        ]
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry())
    await coordinator._async_update_data()

    captured = _capture(hass, "dpd_parcel_status_changed")
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert len(captured) == 1
    payload = captured[0].data
    assert payload["barcode"] == "A"
    assert payload["old_status"] == ParcelStatus.IN_TRANSIT
    assert payload["new_status"] == ParcelStatus.OUT_FOR_DELIVERY
    assert payload["status"] == ParcelStatus.OUT_FOR_DELIVERY


async def test_incoming_delivered_fires_dedicated_event(hass):
    """An incoming parcel that transitions to delivered fires parcel_delivered
    and NOT parcel_status_changed (delivered takes precedence)."""
    recent = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        side_effect=[
            {
                "incomingShipments": [
                    shipment_sample("PARCEL_HANDED", parcel_number="A")
                ],
                "sendingShipments": [],
            },
            {
                "incomingShipments": [
                    shipment_sample(
                        "DELIVERED",
                        parcel_number="A",
                        event_dt=None,
                        tz_id=None,
                        delivery_date=recent,
                    ),
                ],
                "sendingShipments": [],
            },
        ]
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry("days", 7))
    await coordinator._async_update_data()

    delivered = _capture(hass, "dpd_parcel_delivered")
    changed = _capture(hass, "dpd_parcel_status_changed")
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert len(delivered) == 1
    assert delivered[0].data["barcode"] == "A"
    assert delivered[0].data["status"] == ParcelStatus.DELIVERED
    assert changed == []


async def test_no_events_for_new_already_delivered_incoming(hass):
    """A barcode first seen already delivered fires neither registered nor delivered."""
    recent = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        side_effect=[
            {
                "incomingShipments": [
                    shipment_sample("PARCEL_HANDED", parcel_number="A")
                ],
                "sendingShipments": [],
            },
            {
                "incomingShipments": [
                    shipment_sample("PARCEL_HANDED", parcel_number="A"),
                    shipment_sample(
                        "DELIVERED",
                        parcel_number="B",
                        event_dt=None,
                        tz_id=None,
                        delivery_date=recent,
                    ),
                ],
                "sendingShipments": [],
            },
        ]
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry("days", 7))
    await coordinator._async_update_data()

    registered = _capture(hass, "dpd_parcel_registered")
    delivered = _capture(hass, "dpd_parcel_delivered")
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert registered == []
    assert delivered == []


async def test_unchanged_status_fires_no_event(hass):
    """Polling the same parcel with the same mapped status fires nothing."""
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    # Same description across two polls — should not trigger a change.
    shipment = shipment_sample("PARCEL_HANDED", parcel_number="A")
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        return_value={
            "incomingShipments": [shipment],
            "sendingShipments": [],
        }
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry())
    await coordinator._async_update_data()

    captured_registered = _capture(hass, "dpd_parcel_registered")
    captured_changed = _capture(hass, "dpd_parcel_status_changed")
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert captured_registered == []
    assert captured_changed == []


async def test_first_refresh_suppresses_outgoing_events(hass):
    """Outgoing parcels present on the first poll do not yield events."""
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        return_value={
            "incomingShipments": [],
            "sendingShipments": [shipment_sample("PARCEL_HANDED", parcel_number="S")],
        }
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry())
    changed = _capture(hass, "dpd_outgoing_parcel_status_changed")
    delivered = _capture(hass, "dpd_outgoing_parcel_delivered")

    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert changed == []
    assert delivered == []


async def test_outgoing_status_change_fires_outgoing_status_changed(hass):
    """A sent shipment whose status transitions fires outgoing_parcel_status_changed."""
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        side_effect=[
            {
                "incomingShipments": [],
                "sendingShipments": [
                    shipment_sample("ORDER_CREATED", parcel_number="S")
                ],
            },
            {
                "incomingShipments": [],
                "sendingShipments": [
                    shipment_sample("PARCEL_HANDED", parcel_number="S")
                ],
            },
        ]
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry())
    await coordinator._async_update_data()

    captured = _capture(hass, "dpd_outgoing_parcel_status_changed")
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert len(captured) == 1
    payload = captured[0].data
    assert payload["barcode"] == "S"
    assert payload["old_status"] == ParcelStatus.REGISTERED
    assert payload["new_status"] == ParcelStatus.IN_TRANSIT


async def test_outgoing_delivered_fires_dedicated_event(hass):
    """A sent shipment that transitions to delivered fires outgoing_parcel_delivered
    and NOT outgoing_parcel_status_changed (delivered takes precedence)."""
    recent = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        side_effect=[
            {
                "incomingShipments": [],
                "sendingShipments": [
                    shipment_sample("PARCEL_HANDED", parcel_number="S")
                ],
            },
            {
                "incomingShipments": [],
                "sendingShipments": [
                    shipment_sample(
                        "DELIVERED",
                        parcel_number="S",
                        event_dt=None,
                        tz_id=None,
                        delivery_date=recent,
                    ),
                ],
            },
        ]
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry("days", 7))
    await coordinator._async_update_data()

    delivered = _capture(hass, "dpd_outgoing_parcel_delivered")
    changed = _capture(hass, "dpd_outgoing_parcel_status_changed")
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert len(delivered) == 1
    assert delivered[0].data["barcode"] == "S"
    assert changed == []


async def test_inter_in_transit_descriptions_do_not_fire(hass):
    """PARCEL_HANDED → IN_TRANSIT → AT_DELIVERY_CENTER all map to IN_TRANSIT.

    The canonical status does not change, so no status_changed event fires
    even though the raw description does — that's the whole point of the
    enum: cross-carrier automations react to canonical lifecycle changes,
    not to internal renaming inside the carrier's tracking timeline.
    """
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        side_effect=[
            {
                "incomingShipments": [
                    shipment_sample("PARCEL_HANDED", parcel_number="A")
                ],
                "sendingShipments": [],
            },
            {
                "incomingShipments": [shipment_sample("IN_TRANSIT", parcel_number="A")],
                "sendingShipments": [],
            },
            {
                "incomingShipments": [
                    shipment_sample("AT_DELIVERY_CENTER", parcel_number="A")
                ],
                "sendingShipments": [],
            },
        ]
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry())
    await coordinator._async_update_data()

    captured = _capture(hass, "dpd_parcel_status_changed")
    await coordinator._async_update_data()
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert captured == []


async def test_delivery_time_changed_fires_when_planned_time_appears(hass):
    """A parcel that gains a planned_from value fires delivery_time_changed."""
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        side_effect=[
            {
                "incomingShipments": [
                    shipment_sample("PARCEL_HANDED", parcel_number="A")
                ],
                "sendingShipments": [],
            },
            {
                "incomingShipments": [
                    shipment_sample(
                        "PARCEL_HANDED",
                        parcel_number="A",
                        delivery_date="2026-06-27",
                    ),
                ],
                "sendingShipments": [],
            },
        ]
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry())
    await coordinator._async_update_data()

    captured = _capture(hass, "dpd_parcel_delivery_time_changed")
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert len(captured) == 1
    payload = captured[0].data
    assert payload["barcode"] == "A"
    assert payload["old_planned_from"] is None
    assert payload["new_planned_from"] is not None


async def test_delivery_time_changed_fires_when_planned_time_shifts(hass):
    """A parcel whose planned_from changes to a new value fires the event."""
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        side_effect=[
            {
                "incomingShipments": [
                    shipment_sample(
                        "PARCEL_HANDED",
                        parcel_number="A",
                        delivery_date="2026-06-27",
                    ),
                ],
                "sendingShipments": [],
            },
            {
                "incomingShipments": [
                    shipment_sample(
                        "PARCEL_HANDED",
                        parcel_number="A",
                        delivery_date="2026-06-28",
                    ),
                ],
                "sendingShipments": [],
            },
        ]
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry())
    await coordinator._async_update_data()

    captured = _capture(hass, "dpd_parcel_delivery_time_changed")
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert len(captured) == 1
    assert captured[0].data["old_planned_from"] != captured[0].data["new_planned_from"]
    assert captured[0].data["new_planned_from"] is not None


async def test_no_delivery_time_changed_event_when_planned_time_clears(hass):
    """value → null transitions are silent (don't page users on lost ETAs)."""
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        side_effect=[
            {
                "incomingShipments": [
                    shipment_sample(
                        "PARCEL_HANDED",
                        parcel_number="A",
                        delivery_date="2026-06-27",
                    ),
                ],
                "sendingShipments": [],
            },
            {
                "incomingShipments": [
                    shipment_sample("PARCEL_HANDED", parcel_number="A")
                ],
                "sendingShipments": [],
            },
        ]
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry())
    await coordinator._async_update_data()

    captured = _capture(hass, "dpd_parcel_delivery_time_changed")
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert captured == []


async def test_no_delivery_time_changed_event_when_planned_time_unchanged(hass):
    """An unchanged planned_from does not fire the event."""
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    shipment = shipment_sample(
        "PARCEL_HANDED", parcel_number="A", delivery_date="2026-06-27"
    )
    client.async_get_parcels = AsyncMock(
        return_value={
            "incomingShipments": [shipment],
            "sendingShipments": [],
        }
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry())
    await coordinator._async_update_data()

    captured = _capture(hass, "dpd_parcel_delivery_time_changed")
    await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert captured == []


async def test_coordinator_calls_fmp_for_eligible_shipments(hass):
    window = {
        "deliveryDate": "2026-06-17",
        "timeRange": {"from": "10:34:00", "to": "11:34:00"},
    }
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        return_value={
            "incomingShipments": [
                shipment_sample(
                    "PARCEL_OUT_FOR_DELIVERY", parcel_number="A", fmp_hashcode="hashA"
                ),
                shipment_sample("PARCEL_HANDED", parcel_number="B"),
            ],
            "sendingShipments": [],
        }
    )
    client.async_fmp_delivery_window = AsyncMock(return_value=window)

    coordinator = DpdCoordinator(hass, client, _mock_entry())
    result = await coordinator._async_update_data()

    client.async_fmp_delivery_window.assert_awaited_once_with("hashA")
    # FMP window lives under the preserved `raw` payload after normalisation.
    by_barcode = {p["barcode"]: p for p in result["incoming_active"]}
    assert by_barcode["A"]["raw"]["fmpDeliveryDateAndTime"] == window
    assert "fmpDeliveryDateAndTime" not in by_barcode["B"]["raw"]


# ---------------------------------------------------------------------------
# Dynamic polling (Section 2.2, account-based) — pure
# helpers
# ---------------------------------------------------------------------------


def test_quiet_window_is_midnight_to_six():
    assert _in_quiet_window(datetime(2026, 1, 1, 0, 0, tzinfo=UTC))
    assert _in_quiet_window(datetime(2026, 1, 1, 5, 59, tzinfo=UTC))
    assert not _in_quiet_window(datetime(2026, 1, 1, 6, 0, tzinfo=UTC))
    assert not _in_quiet_window(datetime(2026, 1, 1, 23, 59, tzinfo=UTC))


def test_next_anchor_before_six_is_six_today():
    now = datetime(2026, 1, 1, 2, 30, tzinfo=UTC)
    assert _next_anchor(now) == datetime(2026, 1, 1, 6, 0, tzinfo=UTC)


def test_next_anchor_after_six_is_midnight_tomorrow():
    now = datetime(2026, 1, 1, 14, 0, tzinfo=UTC)
    assert _next_anchor(now) == datetime(2026, 1, 2, 0, 0, tzinfo=UTC)


def test_stagger_is_stable_and_bounded():
    a = _stagger_minutes("entry-1")
    b = _stagger_minutes("entry-1")
    c = _stagger_minutes("entry-2")
    assert a == b
    assert 0 <= a < STAGGER_MINUTES
    assert 0 <= c < STAGGER_MINUTES


def test_tier_is_mid_when_nothing_active():
    assert (
        _hottest_tier_minutes([], datetime(2026, 1, 1, 12, tzinfo=UTC))
        == MID_INTERVAL_MINUTES
    )


def test_tier_is_mid_for_non_hot_statuses():
    now = datetime(2026, 1, 1, 12, tzinfo=UTC)
    parcels = [
        {"status": ParcelStatus.REGISTERED, "planned_from": None},
        {"status": ParcelStatus.PROBLEM, "planned_from": None},
        {"status": ParcelStatus.RETURNING, "planned_from": None},
    ]
    assert _hottest_tier_minutes(parcels, now) == MID_INTERVAL_MINUTES


def test_tier_is_hot_when_out_for_delivery_without_planned_from():
    now = datetime(2026, 1, 1, 12, tzinfo=UTC)
    parcels = [
        {"status": ParcelStatus.IN_TRANSIT, "planned_from": None},
        {"status": ParcelStatus.OUT_FOR_DELIVERY, "planned_from": None},
    ]
    assert _hottest_tier_minutes(parcels, now) == HOT_INTERVAL_MINUTES


def test_tier_is_hot_when_planned_from_is_unparseable():
    now = datetime(2026, 1, 1, 12, tzinfo=UTC)
    parcels = [{"status": ParcelStatus.OUT_FOR_DELIVERY, "planned_from": "not-a-date"}]
    assert _hottest_tier_minutes(parcels, now) == HOT_INTERVAL_MINUTES


def test_tier_is_hot_within_lookahead_of_planned_from():
    planned = datetime(2026, 1, 1, 13, 0, tzinfo=UTC)
    now = planned - timedelta(minutes=30)  # inside the 1h lookahead
    parcels = [
        {"status": ParcelStatus.OUT_FOR_DELIVERY, "planned_from": planned.isoformat()}
    ]
    assert _hottest_tier_minutes(parcels, now) == HOT_INTERVAL_MINUTES


def test_tier_is_mid_before_lookahead_of_planned_from():
    planned = datetime(2026, 1, 1, 13, 0, tzinfo=UTC)
    now = planned - timedelta(hours=3)  # well outside the 1h lookahead
    parcels = [
        {"status": ParcelStatus.OUT_FOR_DELIVERY, "planned_from": planned.isoformat()}
    ]
    assert _hottest_tier_minutes(parcels, now) == MID_INTERVAL_MINUTES


def test_daytime_candidate_outside_window_is_tier_plus_stagger():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    interval = _next_update_interval(now, MID_INTERVAL_MINUTES, "entry-1")
    stagger = _stagger_minutes("entry-1")
    assert interval == timedelta(minutes=MID_INTERVAL_MINUTES + stagger)


def test_now_inside_quiet_window_jumps_to_next_anchor():
    now = datetime(2026, 1, 1, 1, 0, tzinfo=UTC)  # an anchor poll itself
    interval = _next_update_interval(now, HOT_INTERVAL_MINUTES, "entry-1")
    assert now + interval == datetime(2026, 1, 1, 6, 0, tzinfo=UTC) + _ANCHOR_SLACK


def test_candidate_landing_in_quiet_window_clamps_to_the_midnight_anchor():
    now = datetime(2026, 1, 1, 23, 50, tzinfo=UTC)
    interval = _next_update_interval(now, MID_INTERVAL_MINUTES, "entry-1")
    assert now + interval == datetime(2026, 1, 2, 0, 0, tzinfo=UTC) + _ANCHOR_SLACK


# ---------------------------------------------------------------------------
# Dynamic polling — wired into _async_update_data
# ---------------------------------------------------------------------------


def test_coordinator_starts_on_the_hot_cadence(hass):
    """Before any refresh has run, the first poll is scheduled hot."""
    coordinator = DpdCoordinator(hass, MagicMock(), _mock_entry())

    assert coordinator.update_interval == timedelta(minutes=HOT_INTERVAL_MINUTES)
    assert coordinator.current_tier_minutes is None


async def test_polling_recomputes_interval_and_never_stops(hass):
    """Zero pending parcels must not suspend polling — it's the only discovery path."""
    entry = _mock_entry()
    client = MagicMock()
    client.bu = "DPD-NL"
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(return_value=envelope())
    coordinator = DpdCoordinator(hass, client, entry)

    await coordinator._async_update_data()

    assert coordinator.current_tier_minutes == MID_INTERVAL_MINUTES
    assert coordinator.update_interval is not None


async def test_polling_goes_hot_for_out_for_delivery(hass):
    entry = _mock_entry()
    client = MagicMock()
    client.bu = "DPD-NL"
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        return_value=envelope(incoming=[shipment_sample("PARCEL_OUT_FOR_DELIVERY")])
    )
    coordinator = DpdCoordinator(hass, client, entry)

    with patch(
        "custom_components.dpd.coordinator._hottest_tier_minutes",
        return_value=HOT_INTERVAL_MINUTES,
    ):
        await coordinator._async_update_data()

    assert coordinator.current_tier_minutes == HOT_INTERVAL_MINUTES


async def test_a_legacy_refresh_interval_option_is_ignored(hass):
    """An entry saved while the polling dropdown existed still polls dynamically.

    The stale ``refresh_interval`` value stays in the stored options until the
    user next saves the options form, and is simply never read.
    """
    entry = _mock_entry(legacy_refresh_interval=60)
    client = MagicMock()
    client.bu = "DPD-NL"
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(return_value=envelope())
    coordinator = DpdCoordinator(hass, client, entry)

    await coordinator._async_update_data()

    assert coordinator.current_tier_minutes == MID_INTERVAL_MINUTES
    assert coordinator.update_interval != timedelta(minutes=60)


# ---------------------------------------------------------------------------
# _augment_dimensions
# ---------------------------------------------------------------------------


def test_augment_dimensions_formats_l_w_h_with_lowercase_x_and_cm():
    result = _augment_dimensions({"length": 31, "width": 23, "height": 17})
    assert result["text"] == "31 x 23 x 17 cm"


def test_augment_dimensions_rounds_floats_to_int():
    result = _augment_dimensions({"length": 31.4, "width": 23.6, "height": 17.0})
    assert result["text"] == "31 x 24 x 17 cm"


@pytest.mark.parametrize("height", [None, 0, "17"])
def test_augment_dimensions_needs_three_real_sides(height):
    assert _augment_dimensions({"length": 31, "width": 23, "height": height}) is None


def test_augment_dimensions_returns_none_for_empty_input():
    assert _augment_dimensions(None) is None
    assert _augment_dimensions({}) is None


# ---------------------------------------------------------------------------
# sort_parcels_by_ts
# ---------------------------------------------------------------------------


def _norm(
    barcode: str, planned_from: str | None = None, delivered_at: str | None = None
) -> dict:
    return {
        "barcode": barcode,
        "planned_from": planned_from,
        "delivered_at": delivered_at,
    }


def test_sort_orders_ascending_by_planned_from():
    parcels = [
        _norm("late", planned_from="2026-06-15T10:00:00+00:00"),
        _norm("early", planned_from="2026-06-13T08:00:00+00:00"),
        _norm("mid", planned_from="2026-06-14T12:00:00+00:00"),
    ]
    ordered = [p["barcode"] for p in sort_parcels_by_ts(parcels, "planned_from")]
    assert ordered == ["early", "mid", "late"]


def test_sort_orders_descending_for_delivered_at():
    parcels = [
        _norm("oldest", delivered_at="2026-06-13T08:00:00+00:00"),
        _norm("newest", delivered_at="2026-06-15T10:00:00+00:00"),
        _norm("mid", delivered_at="2026-06-14T12:00:00+00:00"),
    ]
    ordered = [
        p["barcode"]
        for p in sort_parcels_by_ts(parcels, "delivered_at", descending=True)
    ]
    assert ordered == ["newest", "mid", "oldest"]


def test_sort_keeps_missing_or_garbage_timestamps_at_end():
    parcels = [
        _norm("no-ts"),
        _norm("garbage", planned_from="not-a-date"),
        _norm("early", planned_from="2026-06-13T08:00:00+00:00"),
        _norm("late", planned_from="2026-06-15T10:00:00+00:00"),
    ]
    ordered = [p["barcode"] for p in sort_parcels_by_ts(parcels, "planned_from")]
    assert ordered[:2] == ["early", "late"]
    assert set(ordered[2:]) == {"no-ts", "garbage"}


def test_sort_handles_z_suffix_timestamps():
    parcels = [
        _norm("a", planned_from="2026-06-15T10:00:00Z"),
        _norm("b", planned_from="2026-06-13T10:00:00Z"),
    ]
    ordered = [p["barcode"] for p in sort_parcels_by_ts(parcels, "planned_from")]
    assert ordered == ["b", "a"]


def test_sort_empty_input_returns_empty_list():
    assert sort_parcels_by_ts([], "planned_from") == []


# ---------------------------------------------------------------------------
# map_event_status
# ---------------------------------------------------------------------------


def test_map_event_status_known_codes():
    assert map_event_status("ENA") == ParcelStatus.REGISTERED
    assert map_event_status("ORI") == ParcelStatus.IN_TRANSIT
    assert map_event_status("SPW") == ParcelStatus.IN_TRANSIT
    assert (
        map_event_status("SPE") == ParcelStatus.IN_TRANSIT
    )  # Status parcel - Information (#4)
    assert map_event_status("DLO") == ParcelStatus.OUT_FOR_DELIVERY
    assert (
        map_event_status("MSDLO") == ParcelStatus.IN_TRANSIT
    )  # notification, not the physical OFD scan
    assert map_event_status("DEY") == ParcelStatus.DELIVERED
    assert map_event_status("DEYY") == ParcelStatus.DELIVERED


def test_map_event_status_gsmt_additions():
    """Codes added from DPD's GSMT matrix (Tier 1 + parcelshop/PUDO)."""
    # Hub / sort / scan / held / driver-return → in_transit
    for code in (
        "HUI",
        "HUS",
        "HUZ",
        "SPS",
        "SPV",
        "SPZ",
        "DLZ",
        "ORW",
        "HUW",
        "DLW",
        "DLR",
    ):
        assert map_event_status(code) == ParcelStatus.IN_TRANSIT, code
    # Exceptions / anomalies → problem
    for code in ("ENX", "ORX", "HUX", "SPX", "DLX", "DEX", "DODEX"):
        assert map_event_status(code) == ParcelStatus.PROBLEM, code
    # Return leg → returning
    for code in ("SPR", "DEN", "DODEN", "DODEH"):
        assert map_event_status(code) == ParcelStatus.RETURNING, code
    # Parcelshop / PUDO flow
    assert map_event_status("DEHD") == ParcelStatus.IN_TRANSIT
    assert (
        map_event_status("DODEI") == ParcelStatus.AT_PICKUP_POINT
    )  # ready for collection
    assert map_event_status("DODEY") == ParcelStatus.DELIVERED  # collected
    assert map_event_status("DODEYY") == ParcelStatus.DELIVERED


def test_map_event_status_none_for_missing_code():
    assert map_event_status(None) is None
    assert map_event_status("") is None


def test_map_event_status_none_for_unmapped_code(caplog):
    # Distinct code so the one-shot dedupe set does not hide the warning.
    assert map_event_status("ZZ9", "Some new event") is None
    assert "ZZ9" in caplog.text
    assert "issues/new" in caplog.text


# ---------------------------------------------------------------------------
# build_history
# ---------------------------------------------------------------------------


_EVENTS = [
    {
        "date": "2026-06-24",
        "time": "08:00:00",
        "eventType": "ENA",
        "eventTypeText": "Data received and integrated",
    },
    {
        "date": "2026-06-24",
        "time": "10:25:29",
        "eventType": "DLO",
        "eventTypeText": "Destination depot - Out for delivery",
    },
    {
        "date": "2026-06-24",
        "time": "13:09:04",
        "eventType": "DEY",
        "eventTypeText": "Delivery - Delivered",
    },
]


def test_build_history_entry_shape_and_order():
    history = build_history(_EVENTS)
    assert [e["status"] for e in history] == [
        ParcelStatus.REGISTERED,
        ParcelStatus.OUT_FOR_DELIVERY,
        ParcelStatus.DELIVERED,
    ]
    assert history[0]["timestamp"] == "2026-06-24T08:00:00+00:00"
    assert history[-1]["raw_status"] == "Delivery - Delivered"
    assert set(history[0]) == {"timestamp", "status", "raw_status"}


def test_build_history_sorts_unsorted_input_oldest_first():
    history = build_history(list(reversed(_EVENTS)))
    assert history[0]["status"] == ParcelStatus.REGISTERED
    assert history[-1]["status"] == ParcelStatus.DELIVERED


def test_build_history_caps_to_max_events():
    many = [
        {
            "date": "2026-06-24",
            "time": f"{hour:02d}:00:00",
            "eventType": "ORI",
            "eventTypeText": "Origin depot",
        }
        for hour in range(24)
    ]
    history = build_history(many)
    assert len(history) == 20
    assert history[0]["timestamp"] == "2026-06-24T04:00:00+00:00"


def test_build_history_dates_events_in_the_parcels_own_zone():
    history = build_history(_EVENTS, zone=ZoneInfo("Europe/Amsterdam"))
    assert history[0]["timestamp"] == "2026-06-24T08:00:00+02:00"


def test_build_history_respects_custom_cap():
    assert len(build_history(_EVENTS, max_events=1)) == 1


def test_build_history_unmapped_code_is_null_status():
    history = build_history(
        [
            {
                "date": "2026-06-24",
                "time": "08:00:00",
                "eventType": "QQ1",
                "eventTypeText": "Onbekend",
            },
        ]
    )
    assert history[0]["status"] is None
    assert history[0]["raw_status"] == "Onbekend"


def test_build_history_skips_entries_without_date_or_time():
    history = build_history(
        [
            {"time": "08:00:00", "eventType": "ENA", "eventTypeText": "no date"},
            {"date": "2026-06-24", "eventType": "ENA", "eventTypeText": "no time"},
            {
                "date": "2026-06-24",
                "time": "09:00:00",
                "eventType": "ENA",
                "eventTypeText": "ok",
            },
        ]
    )
    assert len(history) == 1
    assert history[0]["raw_status"] == "ok"


def test_build_history_empty_for_no_events():
    assert build_history(None) == []
    assert build_history([]) == []


# ---------------------------------------------------------------------------
# log_unknown_descriptions — feature B warning
# ---------------------------------------------------------------------------


def test_log_unknown_descriptions_warns_with_issue_link(caplog):
    _unknown_descriptions_logged.discard("WARPED")
    shipment = {"status": {"description": "WARPED", "status": 9}}
    log_unknown_descriptions([shipment])
    assert "WARPED" in caplog.text
    assert "issues/new" in caplog.text


# ---------------------------------------------------------------------------
# normalize_parcel — history field
# ---------------------------------------------------------------------------


def test_normalize_parcel_history_defaults_to_none():
    raw = shipment_sample("PARCEL_HANDED", parcel_number="01XYZ")
    assert normalize_parcel(raw)["history"] is None


def test_normalize_parcel_history_passes_through_top_level():
    raw = shipment_sample("PARCEL_HANDED", parcel_number="01XYZ")
    events = [
        {
            "timestamp": "2026-06-24T13:09:04",
            "status": "delivered",
            "raw_status": "Delivery - Delivered",
        }
    ]
    normalized = normalize_parcel(raw, history=events)
    assert normalized["history"] == events
    # Top-level so it survives the aggregator's strip_raw(); not under raw.
    assert "history" not in normalized["raw"]


# ---------------------------------------------------------------------------
# _enrich_detail_cache — history wiring
# ---------------------------------------------------------------------------


_DETAIL_WITH_EVENTS = {
    "receiver": {"name": "Jane Doe"},
    "weight": 2.0,
    "dimensions": None,
    "parcelEvents": _EVENTS,
}


async def test_enrich_detail_cache_builds_history_when_option_on(hass):
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=_DETAIL_WITH_EVENTS)
    coordinator = DpdCoordinator(hass, client, _mock_entry(include_history=True))

    shipment = shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="01ABC")
    await coordinator._enrich_detail_cache([shipment], [])

    entry = coordinator._detail_cache["01ABC"]
    assert entry["history"][-1]["status"] == ParcelStatus.DELIVERED
    assert entry["_status_description"] == "PARCEL_OUT_FOR_DELIVERY"


async def test_enrich_detail_cache_no_history_when_option_off(hass):
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=_DETAIL_WITH_EVENTS)
    coordinator = DpdCoordinator(hass, client, _mock_entry(include_history=False))

    shipment = shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="01ABC")
    await coordinator._enrich_detail_cache([shipment], [])

    assert coordinator._detail_cache["01ABC"]["history"] is None


async def test_enrich_detail_cache_refetches_on_status_change_when_history_on(hass):
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=_DETAIL_WITH_EVENTS)
    coordinator = DpdCoordinator(hass, client, _mock_entry(include_history=True))
    coordinator._detail_cache = {
        "01ABC": {
            "receiver_name": "Jane Doe",
            "weight": 2.0,
            "dimensions": None,
            "history": [],
            "_status_description": "IN_TRANSIT",
        }
    }

    # Status has moved IN_TRANSIT -> PARCEL_OUT_FOR_DELIVERY → refetch to grow history.
    shipment = shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="01ABC")
    await coordinator._enrich_detail_cache([shipment], [])

    client.async_get_parcel_detail.assert_awaited_once()
    assert (
        coordinator._detail_cache["01ABC"]["_status_description"]
        == "PARCEL_OUT_FOR_DELIVERY"
    )


async def test_enrich_detail_cache_no_refetch_when_status_unchanged(hass):
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=_DETAIL_WITH_EVENTS)
    coordinator = DpdCoordinator(hass, client, _mock_entry(include_history=True))
    coordinator._detail_cache = {
        "01ABC": {
            "receiver_name": "Jane Doe",
            "weight": 2.0,
            "dimensions": None,
            "history": [],
            "_status_description": "PARCEL_OUT_FOR_DELIVERY",
        }
    }

    shipment = shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="01ABC")
    await coordinator._enrich_detail_cache([shipment], [])

    client.async_get_parcel_detail.assert_not_called()


async def test_enrich_detail_cache_no_refetch_with_history_off_even_on_status_change(
    hass,
):
    client = MagicMock()
    client.async_get_parcel_detail = AsyncMock(return_value=_DETAIL_WITH_EVENTS)
    coordinator = DpdCoordinator(hass, client, _mock_entry(include_history=False))
    coordinator._detail_cache = {
        "01ABC": {
            "receiver_name": "Jane Doe",
            "weight": 2.0,
            "dimensions": None,
            "history": None,
            "_status_description": "IN_TRANSIT",
        }
    }

    # Even though status moved, history is off → immutable fields, never refetch.
    shipment = shipment_sample("PARCEL_OUT_FOR_DELIVERY", parcel_number="01ABC")
    await coordinator._enrich_detail_cache([shipment], [])

    client.async_get_parcel_detail.assert_not_called()


# ---------------------------------------------------------------------------
# _device_id — resolved from the device registry, cached, attached to events
# ---------------------------------------------------------------------------


async def test_device_id_resolves_and_caches(hass):
    """_device_id finds the account's device and caches it for later events."""

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="DPD-NL:user@example.com",
        data={},
        options={
            CONF_DELIVERED_FILTER_TYPE: "days",
            CONF_DELIVERED_FILTER_AMOUNT: 7,
        },
    )
    entry.add_to_hass(hass)

    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
    )

    coordinator = DpdCoordinator(hass, MagicMock(), entry)

    assert coordinator._device_id() == device.id
    # Second call returns the cached value (no second registry lookup).
    assert coordinator._device_id() == device.id


async def test_device_id_none_when_no_device(hass):
    """_device_id stays None until a device has been registered."""

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="DPD-NL:nobody@example.com",
        data={},
        options={
            CONF_DELIVERED_FILTER_TYPE: "days",
            CONF_DELIVERED_FILTER_AMOUNT: 7,
        },
    )
    entry.add_to_hass(hass)

    coordinator = DpdCoordinator(hass, MagicMock(), entry)
    assert coordinator._device_id() is None


# ---------------------------------------------------------------------------
# DpdCoordinator._async_fetch_at — DPD Austria's mydpd.at inbox
# ---------------------------------------------------------------------------


# Austria stamps its scans in bare Vienna local time, and a delivered parcel has
# to stay inside the delivered window or these tests age out of it.
_AT_SCAN = (datetime.now(ZoneInfo("Europe/Vienna")) - timedelta(days=1)).replace(
    microsecond=0
)


def _at_parcel(parcelno: str, stage: int = 2, direction: str = "inc") -> dict:
    return {
        "parcelno": parcelno,
        "type": direction,
        "verified": True,
        "lifecycle": {
            "state": stage,
            "state_info": "Paket ist unterwegs",
            "entries": [
                {
                    "datetime": _AT_SCAN.strftime("%Y%m%d%H%M%S"),
                    "state": {"name": "ON_THE_WAY", "text": "Paket unterwegs"},
                }
            ],
        },
    }


def _at_inbox(inc=None, send=None, ret=None) -> dict:
    return {
        "inc": inc or [],
        "send": send or [],
        "ret": ret or [],
    }


async def test_coordinator_at_splits_active_and_delivered(hass):
    at_session = MagicMock()
    at_session.async_get_parcels = AsyncMock(
        return_value=_at_inbox(inc=[_at_parcel("A"), _at_parcel("B", stage=5)])
    )
    coordinator = DpdCoordinator(
        hass, None, _mock_entry("days", 30), at_session=at_session
    )

    result = await coordinator._async_update_data()

    assert [p["barcode"] for p in result["incoming_active"]] == ["A"]
    assert [p["barcode"] for p in result["incoming_delivered"]] == ["B"]


async def test_coordinator_at_fills_outgoing_from_sent_and_returns(hass):
    """Unlike Poland, Austria's one inbox call carries sent parcels too."""
    at_session = MagicMock()
    at_session.async_get_parcels = AsyncMock(
        return_value=_at_inbox(
            inc=[_at_parcel("A")],
            send=[_at_parcel("S", direction="send")],
            ret=[_at_parcel("R", stage=5, direction="ret")],
        )
    )
    coordinator = DpdCoordinator(
        hass, None, _mock_entry("days", 30), at_session=at_session
    )

    result = await coordinator._async_update_data()

    assert [p["barcode"] for p in result["incoming_active"]] == ["A"]
    assert [p["barcode"] for p in result["outgoing_active"]] == ["S"]
    assert [p["barcode"] for p in result["outgoing_delivered"]] == ["R"]


async def test_coordinator_at_needs_only_one_call(hass):
    """The lifecycle is embedded per parcel, so there is no detail fan-out."""
    at_session = MagicMock()
    at_session.async_get_parcels = AsyncMock(
        return_value=_at_inbox(inc=[_at_parcel("A")])
    )
    at_session.async_get_lifecycle = AsyncMock(return_value={})
    coordinator = DpdCoordinator(hass, None, _mock_entry(), at_session=at_session)

    await coordinator._async_update_data()

    at_session.async_get_parcels.assert_awaited_once()
    at_session.async_get_lifecycle.assert_not_awaited()


async def test_coordinator_at_includes_history_when_the_option_is_on(hass):
    at_session = MagicMock()
    at_session.async_get_parcels = AsyncMock(
        return_value=_at_inbox(inc=[_at_parcel("A")])
    )
    coordinator = DpdCoordinator(
        hass, None, _mock_entry(include_history=True), at_session=at_session
    )

    result = await coordinator._async_update_data()

    assert result["incoming_active"][0]["history"] == [
        {
            "timestamp": _AT_SCAN.isoformat(),
            "status": ParcelStatus.IN_TRANSIT,
            "raw_status": "ON_THE_WAY",
        }
    ]


async def test_coordinator_at_auth_error_requests_reauth(hass):

    at_session = MagicMock()
    at_session.async_get_parcels = AsyncMock(side_effect=DpdAuthError("nope"))
    coordinator = DpdCoordinator(hass, None, _mock_entry(), at_session=at_session)

    with pytest.raises(ConfigEntryAuthFailed):
        await coordinator._async_update_data()


async def test_coordinator_at_api_error_is_a_transient_update_failure(hass):
    """A 429 must retry, not push the user into reauth."""

    at_session = MagicMock()
    at_session.async_get_parcels = AsyncMock(side_effect=DpdApiError(429))
    coordinator = DpdCoordinator(hass, None, _mock_entry(), at_session=at_session)

    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()


async def test_coordinator_at_empty_inbox_is_not_an_error(hass):
    at_session = MagicMock()
    at_session.async_get_parcels = AsyncMock(return_value=_at_inbox())
    coordinator = DpdCoordinator(hass, None, _mock_entry(), at_session=at_session)

    result = await coordinator._async_update_data()

    assert result["incoming_active"] == []
    assert result["outgoing_active"] == []


async def test_failed_poll_drops_the_overnight_interval(hass):
    coordinator = DpdCoordinator(hass, MagicMock(), _mock_entry())
    coordinator.update_interval = timedelta(hours=5, minutes=40)

    noon = datetime(2026, 1, 15, 12, tzinfo=UTC)
    with (
        patch.object(coordinator, "_async_poll", side_effect=TimeoutError),
        patch("custom_components.dpd.coordinator.dt_util.now", return_value=noon),
        pytest.raises(TimeoutError),
    ):
        await coordinator._async_update_data()

    assert coordinator.update_interval is not None
    assert coordinator.update_interval <= timedelta(
        minutes=MID_INTERVAL_MINUTES + STAGGER_MINUTES
    )


async def test_a_parcel_the_delivered_list_leaves_out_still_fires_delivered(hass):
    """The retention option limits the delivered sensors, never the events."""
    recent = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()
    client = MagicMock()
    client.async_fmp_delivery_window = AsyncMock(return_value=None)
    client.async_get_parcel_detail = AsyncMock(return_value=None)
    client.async_get_parcels = AsyncMock(
        side_effect=[
            {
                "incomingShipments": [
                    shipment_sample("PARCEL_HANDED", parcel_number=code)
                    for code in ("A", "B")
                ],
                "sendingShipments": [],
            },
            {
                "incomingShipments": [
                    shipment_sample(
                        "DELIVERED",
                        parcel_number=code,
                        event_dt=None,
                        tz_id=None,
                        delivery_date=recent,
                    )
                    for code in ("A", "B")
                ],
                "sendingShipments": [],
            },
        ]
    )

    coordinator = DpdCoordinator(hass, client, _mock_entry("parcels", 1))
    await coordinator._async_update_data()

    delivered = _capture(hass, "dpd_parcel_delivered")
    result = await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert sorted(event.data["barcode"] for event in delivered) == ["A", "B"]
    assert len(result["incoming_delivered"]) == 1


async def test_a_delivered_parcel_the_filter_trims_fires_for_every_transport(hass):
    """The retention filter runs after the fetchers, so each transport shares it."""

    def parcel(barcode, status, delivered_at=None):
        return {
            "barcode": barcode,
            "status": status,
            "delivered": status == ParcelStatus.DELIVERED,
            "delivered_at": delivered_at,
            "planned_from": None,
            "planned_to": None,
        }

    coordinator = DpdCoordinator(hass, MagicMock(), _mock_entry("parcels", 1))
    fetched = [
        (
            [
                parcel("A", ParcelStatus.IN_TRANSIT),
                parcel("B", ParcelStatus.IN_TRANSIT),
            ],
            [],
        ),
        (
            [
                parcel("A", ParcelStatus.DELIVERED, "2026-10-30T10:00:00+00:00"),
                parcel("B", ParcelStatus.DELIVERED, "2026-10-29T10:00:00+00:00"),
            ],
            [],
        ),
    ]
    coordinator._async_fetch_general = AsyncMock(side_effect=fetched)
    await coordinator._async_update_data()

    delivered = _capture(hass, "dpd_parcel_delivered")
    result = await coordinator._async_update_data()
    await hass.async_block_till_done()

    assert sorted(event.data["barcode"] for event in delivered) == ["A", "B"]
    assert [p["barcode"] for p in result["incoming_delivered"]] == ["A"]


def test_a_poll_just_before_an_anchor_does_not_loop():
    # Home Assistant can fire the anchor poll up to a second early; its
    # follow-up must still land past the anchor, not a moment later.
    for anchor in (
        datetime(2026, 1, 2, 0, 0, tzinfo=UTC),
        datetime(2026, 1, 2, 6, 0, tzinfo=UTC),
    ):
        early = anchor - timedelta(milliseconds=500)
        interval = _next_update_interval(early, HOT_INTERVAL_MINUTES, "entry-1")
        assert interval is not None
        assert early + interval - timedelta(seconds=1) > anchor


# -- one transient failure keeps the last data -------------------------------


def _api_failure(error):
    failure = UpdateFailed("DPD error")
    failure.__cause__ = error
    return failure


def _response_error(status):
    return aiohttp.ClientResponseError(MagicMock(), (), status=status)


async def _loaded_coordinator(hass):
    client = MagicMock()
    client.async_get_parcels = AsyncMock(return_value=envelope())
    coordinator = DpdCoordinator(hass, client, _mock_entry())
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    return coordinator


@pytest.mark.parametrize(
    "error",
    [
        _api_failure(DpdApiError(500)),
        _api_failure(DpdApiError(503)),
        _response_error(502),
        TimeoutError(),
        aiohttp.ServerDisconnectedError(),
        aiohttp.ClientPayloadError(),
    ],
)
async def test_one_transient_failure_keeps_the_data_the_second_does_not(hass, error):
    coordinator = await _loaded_coordinator(hass)
    data, last_success = coordinator.data, coordinator.last_success_time

    with patch.object(coordinator, "_async_poll", side_effect=error):
        await coordinator.async_refresh()
        assert coordinator.last_update_success
        assert coordinator.data is data
        assert coordinator.last_success_time == last_success
        assert coordinator.consecutive_failures == 1
        assert coordinator.kept_data_since is not None
        assert coordinator.update_interval == timedelta(minutes=RETRY_INTERVAL_MINUTES)

        await coordinator.async_refresh()
        assert not coordinator.last_update_success
        assert coordinator.consecutive_failures == 2
        assert coordinator.kept_data_since is None
        assert coordinator.update_interval != timedelta(minutes=RETRY_INTERVAL_MINUTES)

    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert coordinator.consecutive_failures == 0


@pytest.mark.parametrize(
    "error",
    [
        _api_failure(DpdApiError(200)),
        _api_failure(DpdApiError(310)),
        _api_failure(DpdApiError(429)),
        _api_failure(DpdCaptchaError()),
        _response_error(200),
        ConfigEntryAuthFailed(),
    ],
)
async def test_any_other_failure_is_shown_at_once(hass, error):
    coordinator = await _loaded_coordinator(hass)

    with patch.object(coordinator, "_async_poll", side_effect=error):
        await coordinator.async_refresh()

    assert not coordinator.last_update_success
    assert coordinator.kept_data_since is None


async def test_the_retry_is_not_moved_out_of_the_quiet_window(hass):
    coordinator = await _loaded_coordinator(hass)
    midnight = datetime(2026, 1, 15, 0, 0, 5, tzinfo=UTC)
    failing = patch.object(coordinator, "_async_poll", side_effect=TimeoutError)
    clock = patch(
        "custom_components.dpd.coordinator.dt_util.now", return_value=midnight
    )
    with failing, clock:
        await coordinator.async_refresh()
        assert coordinator.update_interval == timedelta(minutes=RETRY_INTERVAL_MINUTES)
        await coordinator.async_refresh()
        assert coordinator.update_interval > timedelta(hours=5)


# ---------------------------------------------------------------------------
# A status we do not know, an unexpected inbox, and what history-off keeps
# ---------------------------------------------------------------------------


def _event(event_type: str, time: str) -> dict:
    return {
        "date": "2026-06-24",
        "time": time,
        "eventType": event_type,
        "eventTypeText": event_type,
    }


def _general_client(shipment: dict, *details: dict | None) -> MagicMock:
    client = MagicMock()
    client.bu = "DPD-NL"
    client.async_get_parcels = AsyncMock(return_value=envelope([shipment]))
    client.async_get_parcel_detail = AsyncMock(side_effect=details)
    return client


@pytest.mark.parametrize("include_history", [True, False])
async def test_unknown_status_falls_back_to_the_newest_mapped_event(
    hass, include_history
):
    shipment = shipment_sample("WARPED", parcel_number="01ABC")
    client = _general_client(
        shipment,
        {
            "parcelEvents": [
                _event("QQ9", "12:00:00"),
                _event("DLO", "09:00:00"),
                _event("ORI", "08:00:00"),
            ]
        },
    )
    coordinator = DpdCoordinator(
        hass, client, _mock_entry(include_history=include_history)
    )
    for _ in range(2):
        parcel = (await coordinator._async_update_data())["incoming_active"][0]
        assert parcel["status"] is ParcelStatus.OUT_FOR_DELIVERY
        assert parcel["raw_status"] == "WARPED"
        assert (parcel["history"] is None) is not include_history
    assert client.async_get_parcel_detail.await_count == 1


async def test_unknown_status_on_a_delivered_parcel_is_filed_as_delivered(hass):
    shipment = shipment_sample(
        "WARPED", parcel_number="01ABC", event_dt="2026-06-25T10:00:00"
    )
    client = _general_client(shipment, {"parcelEvents": [_event("DEY", "14:00:00")]})
    coordinator = DpdCoordinator(hass, client, _mock_entry("parcels", 5))

    result = await coordinator._async_update_data()

    assert result["incoming_active"] == []
    delivered = result["incoming_delivered"][0]
    assert delivered["status"] is ParcelStatus.DELIVERED
    # The event's own moment, not that of the status we do not know.
    assert delivered["delivered_at"] == "2026-06-24T14:00:00+02:00"


async def test_pickup_survives_collection_with_history_off(hass):
    waiting = shipment_sample("AVAILABLE_FOR_COLLECTION", parcel_number="01ABC")
    client = _general_client(waiting, {"receiver": {"name": "Jane Doe"}})
    coordinator = DpdCoordinator(hass, client, _mock_entry("parcels", 5))
    await coordinator._async_update_data()

    client.async_get_parcels.return_value = envelope(
        [shipment_sample("DELIVERED", parcel_number="01ABC")]
    )
    result = await coordinator._async_update_data()
    assert result["incoming_delivered"][0]["pickup"] is True


async def test_pickup_is_read_from_the_events_after_a_restart(hass):
    client = _general_client(
        shipment_sample("DELIVERED", parcel_number="01ABC"),
        {"parcelEvents": [_event("DODEI", "09:00:00"), _event("DODEY", "10:00:00")]},
    )
    coordinator = DpdCoordinator(hass, client, _mock_entry("parcels", 5))
    parcel = (await coordinator._async_update_data())["incoming_delivered"][0]
    assert parcel["pickup"] is True
    assert parcel["history"] is None


async def test_zero_weight_and_dimensions_are_not_published(hass):
    client = _general_client(
        shipment_sample("IN_TRANSIT", parcel_number="01ABC"),
        {"weight": 0, "dimensions": {"length": 0, "width": 0, "height": 0}},
    )
    coordinator = DpdCoordinator(hass, client, _mock_entry())
    parcel = (await coordinator._async_update_data())["incoming_active"][0]
    assert parcel["weight"] is None
    assert parcel["dimensions"] is None


def test_date_only_delivery_is_the_start_of_the_parcels_own_day():
    shipment = shipment_sample("DELIVERED", delivery_date="2026-06-24")
    assert shipment_delivery_dt(shipment).isoformat() == "2026-06-24T00:00:00+02:00"


@pytest.mark.parametrize(
    "payload",
    [{}, [], {"shipments": []}, {"incomingShipments": {}, "sendingShipments": []}],
)
async def test_an_inbox_without_usable_lists_is_a_failed_poll(
    hass, caplog, monkeypatch, payload
):
    monkeypatch.setattr(
        "custom_components.dpd.countries.general._inbox_problems_logged", set()
    )
    client = _general_client({})
    client.async_get_parcels.return_value = payload
    coordinator = DpdCoordinator(hass, client, _mock_entry())
    for _ in range(2):
        with pytest.raises(UpdateFailed):
            await coordinator._async_update_data()
    assert caplog.text.count("unexpected parcel list") in (1, 2)


async def test_one_absent_or_empty_list_is_not_an_outage(hass):
    client = _general_client(shipment_sample("IN_TRANSIT"), {})
    client.async_get_parcels.return_value.pop("sendingShipments")
    coordinator = DpdCoordinator(hass, client, _mock_entry())
    assert len((await coordinator._async_update_data())["incoming_active"]) == 1

    client.async_get_parcels.return_value = {
        "incomingShipments": None,
        "sendingShipments": None,
    }
    assert (await coordinator._async_update_data())["incoming_active"] == []


async def test_n_most_recent_reads_the_details_of_the_parcels_it_shows(hass):
    client = _general_client({}, {"weight": 1.5})
    client.async_get_parcels.return_value = envelope(
        [
            shipment_sample(parcel_number="OLD", event_dt="2026-06-01T10:00:00"),
            shipment_sample(parcel_number="NEW", event_dt="2026-06-09T10:00:00"),
        ]
    )
    coordinator = DpdCoordinator(hass, client, _mock_entry("parcels", 1))
    shown = (await coordinator._async_update_data())["incoming_delivered"]
    assert [(p["barcode"], p["weight"]) for p in shown] == [("NEW", 1.5)]

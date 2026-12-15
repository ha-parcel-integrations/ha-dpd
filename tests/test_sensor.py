"""Tests for DPD sensor property logic.

The sensors read from ``coordinator.data``, which after the 1.x → 2.0
normalisation now carries carrier-agnostic parcel dicts (``barcode``,
``status`` enum, ``planned_from`` / ``planned_to`` ISO strings,
``pickup`` bool, etc.). The ``_parcel`` helper here builds that
shape directly — bypassing the coordinator's raw-to-normalised
transformation tested in ``test_coordinator.py``.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.dpd.const import DOMAIN, ParcelStatus
from custom_components.dpd.sensor import (
    DpdAwaitingPickupSensor,
    DpdDeliveredParcelsSensor,
    DpdEnRouteToPickupPointSensor,
    DpdIncomingParcelsSensor,
    DpdLastUpdateSensor,
    DpdNextDeliverySensor,
    DpdNextUpdateSensor,
    DpdOutgoingDeliveredParcelsSensor,
    DpdOutgoingParcelsSensor,
    DpdParcelSensor,
    _migrate_summary_unique_ids,
)


def _make_coordinator(data: dict | None) -> MagicMock:
    coordinator = MagicMock()
    coordinator.data = data
    return coordinator


def _make_entry(
    entry_id: str = "test_entry", title: str = "user@example.com"
) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = entry_id
    entry.title = title
    return entry


def _parcel(
    barcode: str = "01XXXXXXXXXXXX",
    status: ParcelStatus = ParcelStatus.REGISTERED,
    sender: str = "Test Sender",
    pickup: bool = False,
    planned_from: str | None = None,
    planned_to: str | None = None,
    delivered: bool = False,
    delivered_at: str | None = None,
    raw: dict | None = None,
) -> dict:
    return {
        "carrier": "DPD",
        "barcode": barcode,
        "sender": sender,
        "status": status,
        "raw_status": "ORDER_CREATED",
        "delivered": delivered,
        "delivered_at": delivered_at,
        "planned_from": planned_from,
        "planned_to": planned_to,
        "pickup": pickup,
        "pickup_point": None,
        "url": f"https://www.dpdgroup.com/nl/mydpd/my-parcels/search?parcelNumber={barcode}",
        "raw": raw if raw is not None else {"_": "raw payload"},
    }


# ---------------------------------------------------------------------------
# DpdIncomingParcelsSensor
# ---------------------------------------------------------------------------


def test_incoming_sensor_counts_active_parcels():
    coordinator = _make_coordinator(
        {
            "incoming_active": [_parcel("A"), _parcel("B")],
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdIncomingParcelsSensor(coordinator, _make_entry(), lambda _: None)
    assert sensor.native_value == 2


def test_incoming_sensor_zero_when_no_data():
    sensor = DpdIncomingParcelsSensor(
        _make_coordinator(None), _make_entry(), lambda _: None
    )
    assert sensor.native_value == 0
    assert sensor.extra_state_attributes == {"parcels": []}


def test_incoming_sensor_unique_id_uses_entry_id():
    sensor = DpdIncomingParcelsSensor(
        _make_coordinator(None), _make_entry(entry_id="abc"), lambda _: None
    )
    assert sensor.unique_id == "abc_incoming_parcels"


def test_summary_sensor_removes_stale_per_parcel_entity_from_registry():
    """When a barcode falls out of coordinator data, the summary sensor must
    remove the per-parcel entity from the registry. The previous self-remove
    pattern raced with the coordinator-listener cleanup and could leave a
    ghost entity behind.
    """
    coordinator = _make_coordinator(
        {
            "incoming_active": [_parcel("A1")],
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdIncomingParcelsSensor(
        coordinator,
        _make_entry(entry_id="cfg"),
        MagicMock(),
        known_parcel_numbers={"A1", "A2"},
    )
    sensor.hass = MagicMock()

    registry = MagicMock()
    registry.async_get_entity_id.return_value = "sensor.dpd_parcel_a2"

    with (
        patch(
            "custom_components.dpd.sensor.er.async_get",
            return_value=registry,
        ),
        patch.object(
            DpdIncomingParcelsSensor.__bases__[0], "_handle_coordinator_update"
        ),
    ):
        sensor._handle_coordinator_update()

    registry.async_get_entity_id.assert_called_once_with("sensor", "dpd", "cfg_A2")
    registry.async_remove.assert_called_once_with("sensor.dpd_parcel_a2")


# ---------------------------------------------------------------------------
# DpdParcelSensor
# ---------------------------------------------------------------------------


def test_parcel_sensor_returns_parcel_status_enum_value():
    parcel = _parcel("X1", status=ParcelStatus.OUT_FOR_DELIVERY)
    coordinator = _make_coordinator(
        {
            "incoming_active": [parcel],
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdParcelSensor(coordinator, _make_entry(), "X1")
    assert sensor.native_value == ParcelStatus.OUT_FOR_DELIVERY
    assert sensor.native_value == "out_for_delivery"


def test_parcel_sensor_returns_none_when_missing():
    coordinator = _make_coordinator(
        {
            "incoming_active": [_parcel("A")],
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdParcelSensor(coordinator, _make_entry(), "MISSING")
    assert sensor.native_value is None
    assert sensor.extra_state_attributes == {}


def test_parcel_sensor_attributes_contain_full_parcel():
    parcel = _parcel("A")
    coordinator = _make_coordinator(
        {
            "incoming_active": [parcel],
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdParcelSensor(coordinator, _make_entry(), "A")
    assert sensor.extra_state_attributes == parcel


def test_parcel_sensor_unique_id_is_namespaced():
    sensor = DpdParcelSensor(_make_coordinator(None), _make_entry(entry_id="abc"), "P1")
    assert sensor.unique_id == "abc_P1"
    # Friendly name is rendered by HA from `parcel` translation key plus the
    # barcode placeholder; the sensor object exposes the contract pieces.
    assert sensor.translation_key == "parcel"
    assert sensor.translation_placeholders == {"barcode": "P1"}


# ---------------------------------------------------------------------------
# DpdOutgoingParcelsSensor
# ---------------------------------------------------------------------------


def test_outgoing_sensor_counts_active_shipments():
    coordinator = _make_coordinator(
        {
            "incoming_active": [],
            "incoming_delivered": [],
            "outgoing_active": [_parcel("X"), _parcel("Y")],
        }
    )
    sensor = DpdOutgoingParcelsSensor(coordinator, _make_entry())
    assert sensor.native_value == 2


def test_outgoing_sensor_zero_when_no_data():
    sensor = DpdOutgoingParcelsSensor(_make_coordinator(None), _make_entry())
    assert sensor.native_value == 0
    assert sensor.extra_state_attributes == {"parcels": []}


# ---------------------------------------------------------------------------
# DpdOutgoingDeliveredParcelsSensor
# ---------------------------------------------------------------------------


def test_outgoing_delivered_sensor_counts_delivered_shipments():
    coordinator = _make_coordinator(
        {
            "incoming_active": [],
            "incoming_delivered": [],
            "outgoing_active": [],
            "outgoing_delivered": [
                _parcel("X", status=ParcelStatus.DELIVERED, delivered=True),
                _parcel("Y", status=ParcelStatus.DELIVERED, delivered=True),
            ],
        }
    )
    sensor = DpdOutgoingDeliveredParcelsSensor(coordinator, _make_entry())
    assert sensor.native_value == 2


def test_outgoing_delivered_sensor_zero_when_no_data():
    sensor = DpdOutgoingDeliveredParcelsSensor(_make_coordinator(None), _make_entry())
    assert sensor.native_value == 0
    assert sensor.extra_state_attributes == {"parcels": []}


def test_outgoing_delivered_sensor_attributes_pass_through_parcels():
    parcel = _parcel(
        "R1",
        status=ParcelStatus.DELIVERED,
        delivered=True,
        delivered_at="2026-06-05T14:23:12+02:00",
    )
    coordinator = _make_coordinator(
        {
            "incoming_active": [],
            "incoming_delivered": [],
            "outgoing_active": [],
            "outgoing_delivered": [parcel],
        }
    )
    sensor = DpdOutgoingDeliveredParcelsSensor(coordinator, _make_entry())
    attrs = sensor.extra_state_attributes
    assert attrs["parcels"][0]["barcode"] == "R1"
    assert attrs["parcels"][0]["delivered"] is True


# ---------------------------------------------------------------------------
# DpdDeliveredParcelsSensor
# ---------------------------------------------------------------------------


def test_delivered_sensor_count_matches_coordinator():
    coordinator = _make_coordinator(
        {
            "incoming_active": [],
            "incoming_delivered": [
                _parcel("A", status=ParcelStatus.DELIVERED, delivered=True),
                _parcel("B", status=ParcelStatus.DELIVERED, delivered=True),
            ],
            "outgoing_active": [],
        }
    )
    sensor = DpdDeliveredParcelsSensor(coordinator, _make_entry())
    assert sensor.native_value == 2


def test_delivered_sensor_zero_when_no_data():
    sensor = DpdDeliveredParcelsSensor(_make_coordinator(None), _make_entry())
    assert sensor.native_value == 0
    assert sensor.extra_state_attributes == {"parcels": []}


def test_delivered_sensor_attributes_pass_through_normalized_parcels():
    parcel = _parcel(
        "A",
        status=ParcelStatus.DELIVERED,
        sender="Ha-Ra GmbH",
        delivered=True,
        delivered_at="2026-06-05T14:23:12+02:00",
    )
    coordinator = _make_coordinator(
        {
            "incoming_active": [],
            "incoming_delivered": [parcel],
            "outgoing_active": [],
        }
    )
    sensor = DpdDeliveredParcelsSensor(coordinator, _make_entry())
    assert sensor.extra_state_attributes == {"parcels": [parcel]}


# ---------------------------------------------------------------------------
# DpdNextDeliverySensor
# ---------------------------------------------------------------------------


def test_next_delivery_picks_earliest_planned_from():
    parcels = [
        _parcel("A", planned_from="2099-06-20T10:00:00+02:00"),
        _parcel("B", planned_from="2099-06-17T08:00:00+02:00"),
        _parcel("C", planned_from="2099-06-19T15:00:00+02:00"),
    ]
    coordinator = _make_coordinator(
        {
            "incoming_active": parcels,
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdNextDeliverySensor(coordinator, _make_entry())
    result = sensor.native_value
    assert result is not None
    assert (result.year, result.month, result.day, result.hour) == (2099, 6, 17, 8)


def test_next_delivery_attributes_describe_earliest_parcel():
    parcels = [
        _parcel("A", sender="Sender A", planned_from="2099-06-17T10:00:00+02:00"),
        _parcel("B", sender="Sender B", planned_from="2099-06-20T10:00:00+02:00"),
    ]
    coordinator = _make_coordinator(
        {
            "incoming_active": parcels,
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdNextDeliverySensor(coordinator, _make_entry())
    attrs = sensor.extra_state_attributes
    assert attrs["barcode"] == "A"
    assert attrs["sender"] == "Sender A"


def test_next_delivery_carries_the_contents():
    parcel = _parcel("A", planned_from="2099-06-17T10:00:00+02:00")
    parcel["contents"] = "Running shoes"
    coordinator = _make_coordinator(
        {"incoming_active": [parcel], "incoming_delivered": [], "outgoing_active": []}
    )
    sensor = DpdNextDeliverySensor(coordinator, _make_entry())
    assert sensor.extra_state_attributes["contents"] == "Running shoes"


def test_next_delivery_skips_parcels_without_planned_from():
    parcels = [
        _parcel("A", planned_from=None),
        _parcel("B", planned_from="2099-06-17T10:00:00+02:00"),
    ]
    coordinator = _make_coordinator(
        {
            "incoming_active": parcels,
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdNextDeliverySensor(coordinator, _make_entry())
    assert sensor.native_value is not None
    assert sensor.extra_state_attributes["barcode"] == "B"


def test_next_delivery_none_when_no_parcels():
    sensor = DpdNextDeliverySensor(_make_coordinator(None), _make_entry())
    assert sensor.native_value is None
    assert sensor.extra_state_attributes == {}


def test_next_delivery_none_when_no_planned_from():
    parcels = [_parcel("A", planned_from=None)]
    coordinator = _make_coordinator(
        {
            "incoming_active": parcels,
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdNextDeliverySensor(coordinator, _make_entry())
    assert sensor.native_value is None


# ---------------------------------------------------------------------------
# DpdEnRouteToPickupPointSensor
# ---------------------------------------------------------------------------


def test_en_route_counts_pickup_parcels():
    parcels = [
        _parcel("A", pickup=True),
        _parcel("B", pickup=False),
        _parcel("C", pickup=True),
    ]
    coordinator = _make_coordinator(
        {
            "incoming_active": parcels,
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdEnRouteToPickupPointSensor(coordinator, _make_entry())
    assert sensor.native_value == 2


def test_en_route_excludes_home_delivery():
    parcels = [_parcel("A", pickup=False)]
    coordinator = _make_coordinator(
        {
            "incoming_active": parcels,
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdEnRouteToPickupPointSensor(coordinator, _make_entry())
    assert sensor.native_value == 0


def test_en_route_zero_when_no_parcels():
    sensor = DpdEnRouteToPickupPointSensor(_make_coordinator(None), _make_entry())
    assert sensor.native_value == 0


def test_en_route_attribute_lists_parcels():
    parcel = _parcel("A", pickup=True)
    coordinator = _make_coordinator(
        {
            "incoming_active": [parcel],
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdEnRouteToPickupPointSensor(coordinator, _make_entry())
    assert sensor.extra_state_attributes == {"parcels": [parcel]}


def test_en_route_excludes_parcels_ready_at_parcelshop():
    """A parcel that has arrived (at_pickup_point) is awaiting pickup, not en route."""
    parcels = [
        _parcel("A", pickup=True, status=ParcelStatus.IN_TRANSIT),
        _parcel("B", pickup=True, status=ParcelStatus.AT_PICKUP_POINT),
    ]
    coordinator = _make_coordinator(
        {
            "incoming_active": parcels,
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdEnRouteToPickupPointSensor(coordinator, _make_entry())
    assert sensor.native_value == 1
    assert sensor.extra_state_attributes["parcels"][0]["barcode"] == "A"


# ---------------------------------------------------------------------------
# DpdAwaitingPickupSensor
# ---------------------------------------------------------------------------


def test_awaiting_pickup_counts_every_parcel_at_pickup_point():
    parcels = [
        _parcel("A", pickup=True, status=ParcelStatus.AT_PICKUP_POINT),  # ready
        _parcel("B", pickup=True, status=ParcelStatus.IN_TRANSIT),  # still en route
        _parcel("C", pickup=False, status=ParcelStatus.AT_PICKUP_POINT),
    ]
    coordinator = _make_coordinator(
        {
            "incoming_active": parcels,
            "incoming_delivered": [],
            "outgoing_active": [],
        }
    )
    sensor = DpdAwaitingPickupSensor(coordinator, _make_entry())
    assert sensor.native_value == 2
    assert {p["barcode"] for p in sensor.extra_state_attributes["parcels"]} == {
        "A",
        "C",
    }


def test_awaiting_pickup_zero_when_no_parcels():
    sensor = DpdAwaitingPickupSensor(_make_coordinator(None), _make_entry())
    assert sensor.native_value == 0
    assert sensor.extra_state_attributes == {"parcels": []}


# ---------------------------------------------------------------------------
# DpdLastUpdateSensor
# ---------------------------------------------------------------------------


def test_last_update_sensor_reports_coordinator_timestamp():

    coordinator = _make_coordinator(None)
    moment = datetime(2026, 6, 30, 12, 0, tzinfo=UTC)
    coordinator.last_success_time = moment
    sensor = DpdLastUpdateSensor(coordinator, _make_entry())
    assert sensor.native_value == moment


def test_last_update_sensor_none_before_first_success():

    coordinator = _make_coordinator(None)
    coordinator.last_success_time = None
    sensor = DpdLastUpdateSensor(coordinator, _make_entry())
    assert sensor.native_value is None


# ---------------------------------------------------------------------------
# Canonical pickup-summary unique-ID migration
# ---------------------------------------------------------------------------

_SCOPE = "test_entry"
_RENAMES = [
    ("en_route_to_parcel_shop", "en_route_to_pickup_point"),
]


@pytest.mark.parametrize(("old_suffix", "new_suffix"), _RENAMES)
async def test_migration_keeps_custom_entity_id(hass, old_suffix, new_suffix):
    registry = er.async_get(hass)
    old = registry.async_get_or_create("sensor", DOMAIN, f"{_SCOPE}_{old_suffix}")
    registry.async_update_entity(
        old.entity_id, new_entity_id="sensor.my_pickup_parcels"
    )

    _migrate_summary_unique_ids(registry, _SCOPE)

    new_id = registry.async_get_entity_id("sensor", DOMAIN, f"{_SCOPE}_{new_suffix}")
    assert new_id == "sensor.my_pickup_parcels"
    assert (
        registry.async_get_entity_id("sensor", DOMAIN, f"{_SCOPE}_{old_suffix}") is None
    )


@pytest.mark.parametrize(("old_suffix", "new_suffix"), _RENAMES)
async def test_migration_is_idempotent(hass, old_suffix, new_suffix):
    registry = er.async_get(hass)
    old = registry.async_get_or_create("sensor", DOMAIN, f"{_SCOPE}_{old_suffix}")

    _migrate_summary_unique_ids(registry, _SCOPE)
    _migrate_summary_unique_ids(registry, _SCOPE)

    new_id = registry.async_get_entity_id("sensor", DOMAIN, f"{_SCOPE}_{new_suffix}")
    assert new_id == old.entity_id
    assert len(registry.entities) == 1


@pytest.mark.parametrize(("old_suffix", "new_suffix"), _RENAMES)
async def test_migration_collision_keeps_both_and_warns(
    hass, caplog, old_suffix, new_suffix
):
    registry = er.async_get(hass)
    old = registry.async_get_or_create("sensor", DOMAIN, f"{_SCOPE}_{old_suffix}")
    new = registry.async_get_or_create("sensor", DOMAIN, f"{_SCOPE}_{new_suffix}")

    _migrate_summary_unique_ids(registry, _SCOPE)

    old_id = registry.async_get_entity_id("sensor", DOMAIN, f"{_SCOPE}_{old_suffix}")
    new_id = registry.async_get_entity_id("sensor", DOMAIN, f"{_SCOPE}_{new_suffix}")
    assert old_id == old.entity_id
    assert new_id == new.entity_id
    assert "reconcile" in caplog.text


def _active_data(parcels: list[dict]) -> MagicMock:
    return _make_coordinator(
        {"incoming_active": parcels, "incoming_delivered": [], "outgoing_active": []}
    )


def test_next_delivery_skips_a_window_that_has_ended():
    parcels = [
        _parcel("A", planned_from="2000-06-20T10:00:00+02:00"),
        _parcel(
            "B",
            planned_from="2000-06-19T10:00:00+02:00",
            planned_to="2000-06-19T12:00:00+02:00",
        ),
        _parcel("C", planned_from="2099-06-20T10:00:00+02:00"),
    ]
    sensor = DpdNextDeliverySensor(_active_data(parcels), _make_entry())
    assert sensor.extra_state_attributes["barcode"] == "C"


def test_next_delivery_keeps_a_window_that_is_still_running():
    parcel = _parcel(
        "A",
        planned_from="2000-06-20T10:00:00+02:00",
        planned_to="2099-06-20T12:00:00+02:00",
    )
    sensor = DpdNextDeliverySensor(_active_data([parcel]), _make_entry())
    assert sensor.extra_state_attributes["barcode"] == "A"


def test_en_route_leaves_out_a_returning_pickup_parcel():
    parcels = [
        _parcel("BACK", status=ParcelStatus.RETURNING, pickup=True),
        _parcel("GOING", status=ParcelStatus.IN_TRANSIT, pickup=True),
    ]
    sensor = DpdEnRouteToPickupPointSensor(_active_data(parcels), _make_entry())
    assert [p["barcode"] for p in sensor.extra_state_attributes["parcels"]] == ["GOING"]


def test_next_update_sensor_estimates_schedule_and_distinguishes_pause():
    """Publish an account-specific estimate without hiding an unsuccessful poll."""
    coordinator = _make_coordinator(None)
    entry = _make_entry()
    entry.pref_disable_polling = False
    coordinator.last_update_success = True
    moment = datetime(2026, 6, 30, 0, 0, tzinfo=UTC)
    coordinator.last_success_time = moment
    coordinator.kept_data_since = None
    coordinator.update_interval = timedelta(minutes=31)
    sensor = DpdNextUpdateSensor(coordinator, entry)
    assert sensor.unique_id == f"{entry.entry_id}_next_update"
    assert sensor.translation_key == "next_update"
    assert sensor.native_value == moment + timedelta(minutes=31)
    assert sensor.extra_state_attributes == {"poll_paused": False}
    coordinator.update_interval = timedelta(hours=6)
    assert sensor.native_value == moment + timedelta(hours=6)
    assert sensor.extra_state_attributes == {"poll_paused": False}
    entry.pref_disable_polling = True
    assert sensor.native_value is None
    assert sensor.extra_state_attributes == {"poll_paused": True}
    entry.pref_disable_polling = False
    coordinator.update_interval = None
    assert sensor.native_value is None
    assert sensor.extra_state_attributes == {"poll_paused": True}
    coordinator.update_interval = timedelta(minutes=31)
    coordinator.last_success_time = None
    assert sensor.native_value is None
    assert sensor.extra_state_attributes == {"poll_paused": False}
    coordinator.last_success_time = moment
    coordinator.kept_data_since = moment + timedelta(minutes=45)
    coordinator.update_interval = timedelta(minutes=5)
    assert sensor.native_value == moment + timedelta(minutes=50)
    coordinator.last_update_success = False
    assert not sensor.available

"""DPD Polska parcel normalization."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
import logging
from typing import Any
from zoneinfo import ZoneInfo

from ...const import HISTORY_MAX_EVENTS, ParcelStatus
from ..contract import is_pickup, planned_for_status, planned_window
from .extra_fields import FIELDS

_LOGGER = logging.getLogger(__name__)
_WARSAW = ZoneInfo("Europe/Warsaw")
_UNKNOWN: set[str] = set()
_UNEXPECTED_SHAPES: set[str] = set()
_BAD_TIMESTAMPS: set[str] = set()
_ISSUE_URL = "https://github.com/ha-parcel-integrations/ha-dpd/issues/new?template=unrecognised_status.yml"
_STATUS_MAP = {
    "READY_TO_SEND": ParcelStatus.REGISTERED,
    # The sender's own locker booking, not a parcel waiting for the receiver.
    "HARD_RESERVED": ParcelStatus.REGISTERED,
    "COMPARTMENT_RESERVED": ParcelStatus.REGISTERED,
    "COMPARTMENT_RESERVATION_EXPIRED": ParcelStatus.REGISTERED,
    "RECEIVED_FROM_SENDER": ParcelStatus.IN_TRANSIT,
    "RECEIVED_FROM_SENDER_TO_CONFIRM": ParcelStatus.IN_TRANSIT,
    "SENT": ParcelStatus.IN_TRANSIT,
    "IN_TRANSPORT": ParcelStatus.IN_TRANSIT,
    "RECEIVED_IN_DEPOT": ParcelStatus.IN_TRANSIT,
    "REDIRECTED": ParcelStatus.IN_TRANSIT,
    "REDIRECT_PENDING": ParcelStatus.IN_TRANSIT,
    "RESCHEDULED": ParcelStatus.IN_TRANSIT,
    "HANDED_OVER_TO_PUDO": ParcelStatus.IN_TRANSIT,
    "HANDED_OVER_TO_SP": ParcelStatus.IN_TRANSIT,
    "HANDED_OVER_FOR_DELIVERY": ParcelStatus.OUT_FOR_DELIVERY,
    "HANDED_OVER_FOR_DELIVERY_SP": ParcelStatus.OUT_FOR_DELIVERY,
    "HANDED_OVER_FOR_DELIVERY_PUDO": ParcelStatus.OUT_FOR_DELIVERY,
    "READY_TO_PICK_UP": ParcelStatus.AT_PICKUP_POINT,
    "READY_TO_PICK_UP_SP": ParcelStatus.AT_PICKUP_POINT,
    "READY_TO_PICK_UP_PUDO": ParcelStatus.AT_PICKUP_POINT,
    "READY_TO_PICK_UP_SUBSTITUTE_POINT": ParcelStatus.AT_PICKUP_POINT,
    "READY_TO_PICK_UP_SUBSTITUTE_POINT_COURIER": ParcelStatus.AT_PICKUP_POINT,
    "SELF_PICKUP": ParcelStatus.AT_PICKUP_POINT,
    "DELIVERED": ParcelStatus.DELIVERED,
    "PICKED_UP": ParcelStatus.DELIVERED,
    "PICKED_UP_TO_CONFIRM": ParcelStatus.DELIVERED,
    "PICKED_UP_SUBSTITUTE_POINT": ParcelStatus.DELIVERED,
    "PICKED_UP_SUBSTITUTE_POINT_TO_CONFIRM": ParcelStatus.DELIVERED,
    "RETURNED_TO_SENDER": ParcelStatus.RETURNING,
    "RETURNED_TO_SENDER_SUBSTITUTE_POINT": ParcelStatus.RETURNING,
    "EXPIRED_PICKUP": ParcelStatus.RETURNING,
    "EXPIRED_PICKUP_SUBSTITUTE_POINT": ParcelStatus.RETURNING,
    "UNSUCCESSFUL_DELIVERY": ParcelStatus.PROBLEM,
    "HAND_OVER_TO_PICKUP_FAILURE_PUDO": ParcelStatus.PROBLEM,
    "HAND_OVER_TO_PICKUP_FAILURE_SP": ParcelStatus.PROBLEM,
}

# A tuple: an unexpected, unhashable status must not raise on the lookup.
_FINISHED_CODES = tuple(
    raw
    for raw, status in _STATUS_MAP.items()
    if status in (ParcelStatus.DELIVERED, ParcelStatus.RETURNING)
)


def _map_status(raw: Any) -> ParcelStatus | None:
    """Look one status up, reporting a value we do not know once."""
    code = raw if isinstance(raw, str) and raw else "<missing>"
    status = _STATUS_MAP.get(code)
    if status is None and code not in _UNKNOWN:
        _UNKNOWN.add(code)
        _LOGGER.warning(
            "Unrecognised DPD Poland status — report it at %s (status=%r)",
            _ISSUE_URL,
            code,
        )
    return status


def map_parcel_status_pl(
    raw: Any, history: Iterable[dict[str, Any]] = ()
) -> ParcelStatus:
    """Map the current status, else the newest dated event that does map.

    ``history`` runs oldest to newest. An event without a time says nothing
    about what came last, so it is not used.
    """
    if (status := _map_status(raw)) is not None:
        return status
    return next(
        (
            entry["status"]
            for entry in reversed(list(history))
            if entry["status"] is not None and entry["timestamp"]
        ),
        ParcelStatus.UNKNOWN,
    )


def is_finished(parcel: dict[str, Any]) -> bool:
    """Whether the parcel's own status says its journey is over."""
    main_status = parcel.get("main_status")
    return (
        isinstance(main_status, dict) and main_status.get("status") in _FINISHED_CODES
    )


def merge_detail(parcel: dict[str, Any], detail: dict[str, Any]) -> dict[str, Any]:
    """Lay the detail answer over the list entry, never emptying a field."""
    merged = dict(parcel)
    for key, value in detail.items():
        known = merged.get(key)
        if isinstance(known, dict) and isinstance(value, dict):
            merged[key] = merge_detail(known, value)
        elif value not in (None, [], {}) or key not in merged:
            merged[key] = value
    return merged


def _timestamp(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        shape = f"string length={len(value)} separators={sorted({c for c in value if not c.isalnum()})!r}"
        if shape not in _BAD_TIMESTAMPS:
            _BAD_TIMESTAMPS.add(shape)
            _LOGGER.warning(
                "DPD Poland returned an unparseable timestamp — report its "
                "shape at %s (%s)",
                _ISSUE_URL,
                shape,
            )
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_WARSAW)
    return moment.isoformat()


def _public_raw(parcel: dict[str, Any]) -> dict[str, Any]:
    """Return the record without the tokens that authorise its actions."""
    actions = parcel.get("user_actions")
    if not isinstance(actions, list):
        return parcel
    return {
        **parcel,
        "user_actions": [
            {k: v for k, v in action.items() if k != "validation_token"}
            for action in actions
            if isinstance(action, dict)
        ],
    }


def _warn_unexpected_shape(path: str, value: Any) -> None:
    """Log an unknown payload shape once, never its potentially private value."""
    description = f"{path}: {type(value).__name__}"
    if description in _UNEXPECTED_SHAPES:
        return
    _UNEXPECTED_SHAPES.add(description)
    _LOGGER.warning(
        "DPD Poland returned an unexpected payload shape — report it at %s (%s)",
        _ISSUE_URL,
        description,
    )


def _status_timestamp(status: dict[str, Any]) -> Any:
    """Read all timestamp spellings present in the Android API models."""
    return status.get("date") or status.get("create_time") or status.get("createTime")


def _sender(sender: Any) -> str | None:
    if not isinstance(sender, dict):
        return None
    # Business senders often fill in only the company.
    for key in ("name", "company"):
        value = sender.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _build_history(statuses: list[Any]) -> list[dict[str, Any]]:
    """Every event, oldest to newest; those without a time come first."""
    history = [
        {
            "timestamp": _timestamp(_status_timestamp(item)),
            "status": _map_status(item.get("status")),
            "raw_status": item.get("status"),
        }
        for item in statuses
        if isinstance(item, dict)
    ]
    dated = [entry for entry in history if entry["timestamp"]]
    dated.sort(key=lambda entry: datetime.fromisoformat(str(entry["timestamp"])))
    return [entry for entry in history if not entry["timestamp"]] + dated


def _delivered_at(
    delivery: dict[str, Any],
    main_status: dict[str, Any],
    history: list[dict[str, Any]],
) -> str | None:
    """DPD's own delivery time, else the time of the delivered status."""
    if explicit := _timestamp(delivery.get("delivered_datetime")):
        return explicit
    if _map_status(main_status.get("status")) is ParcelStatus.DELIVERED and (
        current := _timestamp(_status_timestamp(main_status))
    ):
        return current
    return next(
        (
            entry["timestamp"]
            for entry in reversed(history)
            if entry["status"] is ParcelStatus.DELIVERED and entry["timestamp"]
        ),
        None,
    )


def normalize_parcel_pl(
    parcel: dict[str, Any], *, include_history: bool = False
) -> dict[str, Any]:
    """Normalize one DPD Polska receiver-inbox record."""
    main_status = parcel.get("main_status")
    if main_status is not None and not isinstance(main_status, dict):
        _warn_unexpected_shape("main_status", main_status)
    if not isinstance(main_status, dict):
        main_status = {}
    raw_status = main_status.get("status")
    delivery = parcel.get("delivery") or {}
    if delivery and not isinstance(delivery, dict):
        _warn_unexpected_shape("delivery", delivery)
        delivery = {}
    statuses = parcel.get("statuses")
    if statuses is not None and not isinstance(statuses, list):
        _warn_unexpected_shape("statuses", statuses)
        statuses = []
    history = _build_history(statuses or [])
    status = map_parcel_status_pl(raw_status, history)
    delivered = status is ParcelStatus.DELIVERED
    planned_from, planned_to = planned_for_status(
        status,
        *planned_window(
            delivery.get("planned_delivery_date")
            or parcel.get("planned_delivery_date"),
            None,
            zone=_WARSAW,
        ),
    )
    pickup = is_pickup(
        None,
        status,
        (entry["status"] for entry in history),
    )
    return {
        "carrier": "DPD Polska",
        "barcode": parcel.get("waybill"),
        "sender": _sender(parcel.get("sender")),
        "receiver": None,
        "contents": None,
        "status": status,
        "raw_status": raw_status,
        "delivered": delivered,
        "delivered_at": (
            _delivered_at(delivery, main_status, history) if delivered else None
        ),
        "planned_from": planned_from,
        "planned_to": planned_to,
        "pickup": pickup,
        "pickup_point": None,
        "url": None,
        "weight": None,
        "dimensions": None,
        "history": history[-HISTORY_MAX_EVENTS:] if include_history else None,
        "raw": _public_raw(parcel),
        "extra": FIELDS.build_extra(parcel),
    }

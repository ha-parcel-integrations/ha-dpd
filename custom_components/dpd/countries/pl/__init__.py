"""DPD Polska parcel normalization."""

from __future__ import annotations

from datetime import datetime
import logging
from typing import Any
from zoneinfo import ZoneInfo

from ...const import ParcelStatus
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

TERMINAL_STATUSES = frozenset(
    raw
    for raw, status in _STATUS_MAP.items()
    if status in (ParcelStatus.DELIVERED, ParcelStatus.RETURNING)
)


def map_parcel_status_pl(raw: str | None) -> ParcelStatus:
    """Map Poland's observed status vocabulary to the parcel contract."""
    status = _STATUS_MAP.get(raw or "", ParcelStatus.UNKNOWN)
    if status is ParcelStatus.UNKNOWN and raw not in _UNKNOWN:
        _UNKNOWN.add(raw or "<missing>")
        _LOGGER.warning(
            "Unrecognised DPD Poland status — report it at %s (status=%r)",
            _ISSUE_URL,
            raw,
        )
    return status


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


def normalize_parcel_pl(
    parcel: dict[str, Any], *, include_history: bool = False
) -> dict[str, Any]:
    """Normalize one DPD Polska receiver-inbox record."""
    main_status = parcel.get("main_status")
    if main_status is not None and not isinstance(main_status, dict):
        _warn_unexpected_shape("main_status", main_status)
    raw_status = (
        (main_status or {}).get("status") if isinstance(main_status, dict) else None
    )
    delivery = parcel.get("delivery") or {}
    if delivery and not isinstance(delivery, dict):
        _warn_unexpected_shape("delivery", delivery)
        delivery = {}
    statuses = parcel.get("statuses")
    if statuses is not None and not isinstance(statuses, list):
        _warn_unexpected_shape("statuses", statuses)
        statuses = []
    history = (
        [
            {
                "timestamp": _timestamp(_status_timestamp(item)),
                "status": map_parcel_status_pl(item.get("status")),
                "raw_status": item.get("status"),
            }
            for item in statuses or []
            if isinstance(item, dict)
        ]
        if include_history
        else None
    )
    status = map_parcel_status_pl(raw_status)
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
        (
            _STATUS_MAP.get(item.get("status") or "")
            for item in statuses or []
            if isinstance(item, dict)
        ),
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
            _timestamp(delivery.get("delivered_datetime")) if delivered else None
        ),
        "planned_from": planned_from,
        "planned_to": planned_to,
        "pickup": pickup,
        "pickup_point": None,
        "url": None,
        "weight": None,
        "dimensions": None,
        "history": history,
        "raw": _public_raw(parcel),
        "extra": FIELDS.build_extra(parcel),
    }

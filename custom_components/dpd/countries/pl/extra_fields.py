"""Which DPD response fields are published under ``extra``, and which are not.

``extra`` holds what the parcel contract has no field for. It ends up in sensor
attributes and in events, which Home Assistant stores, so a field only reaches
it from ``EXTRA_FIELDS``. Every other known field is in ``WITHHELD_FIELDS``; one
in neither is left out and logged once, so it gets a deliberate place.
``docs/api-fields/poland.md`` explains the choice per field and a test keeps it in
step with this module.

A path is dotted and looks through lists: ``statuses[].date``
is ``date`` on every entry. Listing an object itself covers everything in it.
"""

from __future__ import annotations

from ..extra_common import FieldList, positive_int

# Response path -> name in ``extra``. A field other carriers have too gets the
# name they share; one only this carrier has keeps its own, in snake_case.
EXTRA_FIELDS = {
    "mps.parcels_count": "parcel_count",
}

WITHHELD_FIELDS = frozenset(
    {
        "is_manageable",
        "planned_delivery_date",
        "waybill",
        "delivery.courier_name",
        "delivery.courier_phone",
        "delivery.delivered_datetime",
        "delivery.planned_delivery_date",
        "delivery_point.latitude",
        "delivery_point.longitude",
        "main_status.createTime",
        "main_status.create_time",
        "main_status.date",
        "main_status.status",
        "mps.current_parcel_number",
        "mps.parcels[].waybill",
        "sender.address",
        "sender.company",
        "sender.name",
        "statuses[].date",
        "statuses[].status",
        "user_actions[].code",
        "user_actions[].validation_token",
    }
)

FIELDS = FieldList(
    "Poland",
    EXTRA_FIELDS,
    WITHHELD_FIELDS,
    {
        "parcel_count": positive_int,
    },
)

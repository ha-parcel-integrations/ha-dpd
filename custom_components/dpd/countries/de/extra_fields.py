"""Which DPD response fields are published under ``extra``, and which are not.

``extra`` holds what the parcel contract has no field for. It ends up in sensor
attributes and in events, which Home Assistant stores, so a field only reaches
it from ``EXTRA_FIELDS``. Every other known field is in ``WITHHELD_FIELDS``; one
in neither is left out and logged once, so it gets a deliberate place.
``docs/api-fields/germany.md`` explains the choice per field and a test keeps it in
step with this module.

A path is dotted and looks through lists: ``slots[].slot``
is ``slot`` on every entry. Listing an object itself covers everything in it.
"""

from __future__ import annotations

from ..extra_common import FieldList

# Response path -> name in ``extra``. A field other carriers have too gets the
# name they share; one only this carrier has keeps its own, in snake_case.
EXTRA_FIELDS = {
    "tab": "direction",
}

WITHHELD_FIELDS = frozenset(
    {
        "barcode",
        "detail_icon",
        "flow_type",
        "label",
        "status_icon",
        "status_sentence",
        "ucid",
        "weight_text",
        "slots[].date",
        "slots[].slot",
        "slots[].text",
    }
)

FIELDS = FieldList(
    "Germany",
    EXTRA_FIELDS,
    WITHHELD_FIELDS,
    {
        "direction": {"incoming": "incoming", "sending": "outgoing"}.get,
    },
)

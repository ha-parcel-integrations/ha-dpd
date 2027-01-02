"""Which DPD response fields are published under ``extra``, and which are not.

``extra`` holds what the parcel contract has no field for. It ends up in sensor
attributes and in events, which Home Assistant stores, so a field only reaches
it from ``EXTRA_FIELDS``. Every other known field is in ``WITHHELD_FIELDS``; one
in neither is left out and logged once, so it gets a deliberate place.
``docs/api-fields/austria.md`` explains the choice per field and a test keeps it in
step with this module.

A path is dotted and looks through lists: ``lifecycle.entries[].datetime``
is ``datetime`` on every entry. Listing an object itself covers everything in it.
"""

from __future__ import annotations

from ..extra_common import FieldList, country_code

# Response path -> name in ``extra``. A field other carriers have too gets the
# name they share; one only this carrier has keeps its own, in snake_case.
EXTRA_FIELDS = {
    "consignee_addr_country": "destination_country",
    "sender_addr_country": "origin_country",
    "date_created": "created_at",
}

WITHHELD_FIELDS = frozenset(
    {
        "cincoming_id",
        "city",
        "consignee_addr_city",
        "consignee_addr_postcode",
        "consignee_addr_street",
        "consignee_company_name",
        "consignee_name1",
        "cusr_id",
        "dstCoords",
        "gkz",
        "id",
        "lstCoords",
        "order_status",
        "parcel_name",
        "parcelno",
        "plz",
        "sender_addr_city",
        "sender_addr_postcode",
        "sender_addr_street",
        "sender_company_name",
        "sender_cust_no",
        "sender_name1",
        "type",
        "verified",
        "verifiedPlz",
        "lifecycle.deliver_date",
        "lifecycle.entries[].datetime",
        "lifecycle.entries[].depot",
        "lifecycle.entries[].depotData",
        "lifecycle.entries[].state.additionalInfo",
        "lifecycle.entries[].state.infoData",
        "lifecycle.entries[].state.infoType",
        "lifecycle.entries[].state.name",
        "lifecycle.entries[].state.text",
        "lifecycle.entries[].state.textShort",
        "lifecycle.entries[].state.value",
        "lifecycle.entries[].type",
        "lifecycle.hideInfo",
        "lifecycle.isRetoure",
        "lifecycle.isShopRetoure",
        "lifecycle.lang",
        "lifecycle.predict",
        "lifecycle.receiver",
        "lifecycle.state",
        "lifecycle.stateV",
        "lifecycle.state_info",
        "state.delivered",
        "state.delivery_times",
        "state.state",
        "state.statusMessage",
    }
)

FIELDS = FieldList(
    "Austria",
    EXTRA_FIELDS,
    WITHHELD_FIELDS,
    {
        "origin_country": country_code,
        "destination_country": country_code,
    },
)

"""Tests for the published and withheld fields of ``extra``."""

import copy
from datetime import date
import logging
from pathlib import Path
import re
from unittest.mock import AsyncMock, MagicMock

from homeassistant.components.diagnostics import REDACTED
import pytest

from custom_components.dpd.const import (
    CONF_DELIVERED_FILTER_AMOUNT,
    CONF_DELIVERED_FILTER_TYPE,
    CONF_INCLUDE_HISTORY,
)
from custom_components.dpd.coordinator import DpdCoordinator
from custom_components.dpd.countries import extra_common
from custom_components.dpd.countries.at import (
    extra_fields as at_fields,
    normalize_parcel_at,
)
from custom_components.dpd.countries.de import (
    extra_fields as de_fields,
    normalize_parcel_de,
)
from custom_components.dpd.countries.general import (
    extra_fields as general_fields,
    normalize_parcel,
)
from custom_components.dpd.countries.pl import (
    extra_fields as pl_fields,
    normalize_parcel_pl,
)
from custom_components.dpd.countries.uk import (
    extra_fields as uk_fields,
    normalize_parcel_uk,
)
from custom_components.dpd.countries.uk.fields import KNOWN_FIELDS
from custom_components.dpd.diagnostics import _redact_parcels, _uk_parcel
from custom_components.dpd.sensor import DpdParcelSensor

from .payloads import detail_sample, envelope, shipment_sample

MODULES = {
    "general": general_fields,
    "germany": de_fields,
    "austria": at_fields,
    "poland": pl_fields,
    "uk": uk_fields,
}

_DOCS = Path(__file__).parent.parent / "docs" / "api-fields"
_WARNING = "does not know yet"

# Published before a real response showed a value for them.
_TYPE_STILL_OPEN = {
    "general": set(),
    "germany": set(),
    "austria": {
        "consignee_addr_country",
        "sender_addr_country",
        "date_created",
    },
    "poland": {"mps.parcels_count"},
    "uk": {
        "collectFromDepotDiaryDate",
        "outOfHomeType",
        "packagingDescription",
        "perishableDate",
        "pickupAvailableDescription",
        "pickupExpiryDate",
        "pickupStatus",
        "pickupType",
        "reconsignedConsignmentCode",
        "reconsignedParcelCode",
        "relabelledAsParcelCode",
        "relabelledFromParcelCode",
        "duty.dueDate",
        "rfiReason.rfiReasonDescription",
        "rfiReason.rfiReasonExplanation",
        "shipperDetails.shippingRef3",
    },
}


@pytest.fixture(autouse=True)
def _forget_logged_fields():
    for module in MODULES.values():
        module.FIELDS.logged.clear()


def _general_detail() -> dict:
    return {
        **detail_sample("01999999999999"),
        "sender": {"name": "Example Shop", "address": {"country": "de"}},
        "receiver": {"name": "Jane Doe", "address": {"country": "NL"}},
        "parcelType": "INCOMING",
        "customerReference1": "REF-EXAMPLE",
        "isPredictiveDate": False,
        "pickupPass": {"available": True, "idCheck": False, "qrCode": "QR-EXAMPLE"},
        "digitalLabelAvailable": False,
    }


def _at_record() -> dict:
    return {
        "parcelno": "01999999999999",
        "type": "inc",
        "consignee_name1": "Jane Doe",
        "consignee_addr_country": "at",
        "sender_addr_country": "DE",
        "date_created": "2026-10-08 09:00:00",
        "lifecycle": {"state": 2, "state_info": "info", "entries": []},
    }


def _pl_record() -> dict:
    return {
        "waybill": "99999999999999",
        "main_status": {"status": "IN_TRANSPORT"},
        "mps": {"parcels_count": "2", "parcels": [{"waybill": "99999999999998"}]},
    }


def _uk_record() -> dict:
    return {
        "parcelNumber": "99999999999999",
        "parcelCode": "99999999999999*001",
        "consignmentNumber": "9999999999",
        "collectionCode": "000000",
        "collectionCodeDisplay": "00 00",
        "consumerTrackingShortCode": "fakeShort",
        "shipmentDate": "05/10/2026",
        "parcelTypeName": "Parcel",
        "service": {"serviceDescription": "Next Day"},
        "deliveryDetails": {
            "numberOfParcels": 2,
            "address": {"countryCode": "gb", "street": "1 Example Road"},
        },
        "shipperDetails": {"shippingRef1": "REF-EXAMPLE"},
        "reconsignedParcelCode": "99999999999997",
    }


def _de_row(tab: str = "incoming") -> dict:
    return {
        "barcode": "99999999999999",
        "label": "My label",
        "status_sentence": "Paket unterwegs",
        "status_icon": 2,
        "tab": tab,
        "detail": None,
    }


def _de(tab: str = "incoming") -> dict:
    return normalize_parcel_de(_de_row(tab), today=date(2026, 10, 20))


def test_general_extra_joins_the_list_entry_and_the_detail():
    detail = general_fields.FIELDS.build_extra(_general_detail())
    parcel = normalize_parcel(shipment_sample(), detail_extra=detail)

    assert parcel["extra"] == {
        "refused": False,
        "shipment_type": "SHIPMENT",
        "origin_country": "DE",
        "destination_country": "NL",
        "direction": "incoming",
        "customer_reference": "REF-EXAMPLE",
        "pickup_pass_available": True,
        "id_check_required": False,
        "digital_label_available": False,
        "is_predictive_date": False,
    }


def test_the_other_records():
    assert _de()["extra"] == {"direction": "incoming"}
    assert normalize_parcel_at(_at_record())["extra"] == {
        "destination_country": "AT",
        "origin_country": "DE",
        "created_at": "2026-10-08 09:00:00",
    }
    assert normalize_parcel_pl(_pl_record())["extra"] == {"parcel_count": 2}
    assert normalize_parcel_uk(_uk_record(), inactive=False)["extra"] == {
        "consignment_number": "9999999999",
        "destination_country": "GB",
        "parcel_count": 2,
        "parcel_type": "Parcel",
        "reconsigned_parcel_code": "99999999999997",
        "service_name": "Next Day",
        "shipment_date": "2026-10-05",
        "shipping_ref_1": "REF-EXAMPLE",
    }


def test_nothing_to_publish_is_an_empty_dict():
    assert normalize_parcel(shipment_sample())["extra"] == {}
    assert normalize_parcel_at({"parcelno": "1"})["extra"] == {}
    assert normalize_parcel_pl({"waybill": "1"})["extra"] == {}
    assert normalize_parcel_uk({"parcelCode": "1"}, inactive=False)["extra"] == {}


@pytest.mark.parametrize(
    ("record", "normalize"),
    [
        (shipment_sample(fmp_hashcode="x"), normalize_parcel),
        (_at_record(), normalize_parcel_at),
        (_pl_record(), normalize_parcel_pl),
    ],
)
def test_raw_is_the_record_unchanged(record, normalize):
    before = copy.deepcopy(record)

    assert normalize(record)["raw"] == before


def test_uk_raw_still_only_drops_the_pass_fields():
    record = _uk_record()
    expected = copy.deepcopy(record)
    for key in ("collectionCode", "collectionCodeDisplay", "consumerTrackingShortCode"):
        del expected[key]

    assert normalize_parcel_uk(record, inactive=False)["raw"] == expected


def test_german_raw_is_the_built_record():
    assert _de()["raw"] == {
        "barcode": "99999999999999",
        "label": "My label",
        "status_sentence": "Paket unterwegs",
        "status_icon": 2,
        "detail_icon": None,
        "tab": "incoming",
        "slots": None,
        "weight_text": "",
        "flow_type": "",
        "ucid": "",
    }


@pytest.mark.parametrize(
    ("value", "expected"),
    [("nl", "NL"), ("DE", "DE"), ("NLD", None), ("5", None), (52, None), ("éé", None)],
)
def test_country_codes_need_two_letters(value, expected):
    assert extra_common.country_code(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1, 1),
        ("3", 3),
        (2.0, 2),
        (0, None),
        (-1, None),
        (1.5, None),
        ("x", None),
        (True, None),
    ],
)
@pytest.mark.parametrize(
    ("module", "path"),
    [(uk_fields, "deliveryDetails.numberOfParcels"), (pl_fields, "mps.parcels_count")],
)
def test_parcel_count_is_a_positive_int(module, path, value, expected):
    outer, inner = path.split(".")
    extra = module.FIELDS.build_extra({outer: {inner: value}})

    assert extra == ({} if expected is None else {"parcel_count": expected})


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("05/10/2026", "2026-10-05"),
        ("31/02/2026", None),
        ("2026-10-05", "2026-10-05"),
        ("2026-10-05T12:00:00", "2026-10-05"),
        ("soon", None),
    ],
)
@pytest.mark.parametrize(
    ("field", "name"),
    [("shipmentDate", "shipment_date"), ("pickupExpiryDate", "pickup_deadline")],
)
def test_uk_dates(field, name, value, expected):
    extra = uk_fields.FIELDS.build_extra({field: value})

    assert extra.get(name) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("INCOMING", "incoming"), ("OUTGOING", "outgoing"), ("RETURN", None)],
)
def test_general_direction(value, expected):
    extra = general_fields.FIELDS.build_extra({"parcelType": value})

    assert extra.get("direction") == expected


@pytest.mark.parametrize(
    ("tab", "expected"),
    [("incoming", "incoming"), ("sending", "outgoing"), ("returning", None)],
)
def test_german_direction(tab, expected):
    assert _de(tab)["extra"].get("direction") == expected


@pytest.mark.parametrize("value", [{"name": "x"}, ["x"], "", None])
@pytest.mark.parametrize("module", MODULES.values(), ids=MODULES)
def test_extra_only_holds_single_filled_values(module, value):
    record: dict = {}
    for path in module.EXTRA_FIELDS:
        node = record
        *parents, last = path.split(".")
        for key in parents:
            node = node.setdefault(key, {})
        node[last] = value

    assert module.FIELDS.build_extra(record) == {}


def test_uk_codes_never_reach_extra():
    extra = normalize_parcel_uk(_uk_record(), inactive=False)["extra"]

    assert not {"000000", "00 00", "fakeShort"} & set(map(str, extra.values()))
    assert (
        not {"collectionCode", "collectionCodeDisplay", "consumerTrackingShortCode"}
        & uk_fields.EXTRA_FIELDS.keys()
    )


def test_uk_known_fields_match_the_field_list():
    # The UK record is warned about from ``KNOWN_FIELDS``; ``events`` is the
    # separate response the field list checks itself.
    listed = {
        path.replace("[]", "")
        for path in (*uk_fields.EXTRA_FIELDS, *uk_fields.WITHHELD_FIELDS)
        if not path.startswith("events.")
    }
    containers = {p for p in uk_fields.FIELDS.containers if p != "events"}

    assert {p.replace("[]", "") for p in KNOWN_FIELDS} == listed | containers


def test_every_field_of_the_german_record_has_a_place():
    slot = {"slot": "Start", "text": "x", "date": "01.10."}
    row = _de_row()
    row["detail"] = {
        "slots": [slot],
        "status_icon": 2,
        "weight_text": "",
        "flow_type": "0",
        "ucid": "",
    }
    record = normalize_parcel_de(row, today=date(2026, 10, 20))["raw"]
    placed = {
        path.replace("[]", "")
        for path in (*de_fields.EXTRA_FIELDS, *de_fields.WITHHELD_FIELDS)
    }

    assert record.keys() == {path.partition(".")[0] for path in placed}
    assert {f"slots.{key}" for key in slot} == {p for p in placed if "." in p}


@pytest.mark.parametrize(
    ("module", "record"),
    [
        (general_fields, shipment_sample(fmp_hashcode="x", delivery_date="2026-10-01")),
        (general_fields, _general_detail()),
        (general_fields, detail_sample("01999999999999")),
        (at_fields, _at_record()),
        (pl_fields, _pl_record()),
        (uk_fields, _uk_record()),
    ],
)
def test_samples_have_no_unknown_field(module, record, caplog):
    module.FIELDS.warn_unknown_fields(record)

    assert _WARNING not in caplog.text


def test_an_unknown_field_is_logged_once_by_name_only(caplog):
    record = {
        "newThing": "secret-value",
        "statuses": [{"date": "x", "newToo": "secret-value"}],
    }

    pl_fields.FIELDS.warn_unknown_fields(record)
    pl_fields.FIELDS.warn_unknown_fields(record)

    [message] = [r.getMessage() for r in caplog.records if _WARNING in r.getMessage()]
    assert "newThing, statuses.newToo" in message
    assert "secret-value" not in caplog.text


def test_a_list_of_objects_is_looked_into(caplog):
    general_fields.FIELDS.warn_unknown_fields(
        {"availableActions": {"FOLLOW_MY_PARCEL": [{"hashcode": "x", "new": 1}]}}
    )

    assert "availableActions.FOLLOW_MY_PARCEL.new" in caplog.text


def _entry(*, include_history: bool = False) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = "test-entry-id"
    entry.options = {
        CONF_DELIVERED_FILTER_TYPE: "parcels",
        CONF_DELIVERED_FILTER_AMOUNT: 10,
        CONF_INCLUDE_HISTORY: include_history,
    }
    return entry


def _client(listed: list, details: dict) -> MagicMock:
    client = MagicMock()
    client.bu = "DPD-NL"
    client.async_get_parcels = AsyncMock(
        side_effect=lambda: envelope(copy.deepcopy(listed))
    )
    client.async_get_parcel_detail = AsyncMock(
        side_effect=lambda number, **_kwargs: copy.deepcopy(details[number])
    )
    return client


async def test_polling_does_not_report_what_the_integration_adds(hass, caplog):
    listed = [shipment_sample("IN_TRANSIT", parcel_number="01999999999999")]
    detail = {
        **_general_detail(),
        "weight": 2.5,
        "dimensions": {"length": 1, "width": 2, "height": 3},
    }
    client = _client(listed, {"01999999999999": detail})
    coordinator = DpdCoordinator(hass, client, _entry())

    with caplog.at_level(logging.WARNING):
        await coordinator._async_update_data()
        result = await coordinator._async_update_data()

    assert _WARNING not in caplog.text
    assert result["incoming_active"][0]["extra"]["origin_country"] == "DE"


async def test_general_unknown_fields_of_both_responses_are_reported(hass, caplog):
    number = "01999999999999"
    listed = [{**shipment_sample("IN_TRANSIT", parcel_number=number), "newInList": 1}]
    client = _client(listed, {number: {**_general_detail(), "newInDetail": 1}})

    await DpdCoordinator(hass, client, _entry())._async_update_data()

    assert "newInList" in caplog.text
    assert "newInDetail" in caplog.text


async def test_detail_fields_that_can_change_go_once_the_status_moves(hass):
    listed = [shipment_sample("IN_TRANSIT", parcel_number="01999999999999")]
    client = _client(listed, {"01999999999999": _general_detail()})
    coordinator = DpdCoordinator(hass, client, _entry())
    await coordinator._async_update_data()

    listed[0]["status"]["description"] = "PARCEL_OUT_FOR_DELIVERY"
    result = await coordinator._async_update_data()

    extra = result["incoming_active"][0]["extra"]
    assert extra["customer_reference"] == "REF-EXAMPLE"
    assert "pickup_pass_available" not in extra
    assert "is_predictive_date" not in extra


async def test_another_box_has_the_fields_of_its_own_detail(hass):
    master, child = "01999999999991", "01999999999992"
    listed = [shipment_sample("IN_TRANSIT", parcel_number=master)]
    details = {
        number: {
            **detail_sample(number, parcels=[master, child]),
            "customerReference1": f"REF-{number[-1]}",
        }
        for number in (master, child)
    }
    coordinator = DpdCoordinator(hass, _client(listed, details), _entry())

    result = await coordinator._async_update_data()

    assert {
        p["barcode"]: p["extra"]["customer_reference"]
        for p in result["incoming_active"]
    } == {master: "REF-1", child: "REF-2"}
    assert all(
        p["extra"]["shipment_type"] == "SHIPMENT" for p in result["incoming_active"]
    )


def test_extra_is_kept_out_of_the_recorder():
    assert "extra" in DpdParcelSensor._unrecorded_attributes


def test_diagnostics_redacts_only_identifiers_inside_extra():
    parcel = normalize_parcel_uk(_uk_record(), inactive=False)
    parcel["extra"]["customer_reference"] = "REF-EXAMPLE"

    [redacted] = _redact_parcels([parcel])

    for name in (
        "consignment_number",
        "customer_reference",
        "reconsigned_parcel_code",
        "shipping_ref_1",
    ):
        assert redacted["extra"][name] == REDACTED
    assert redacted["extra"]["service_name"] == "Next Day"


def test_uk_diagnostics_allowlists_extra():
    parcel = _uk_parcel(normalize_parcel_uk(_uk_record(), inactive=False))

    assert parcel["extra"] == {
        "parcel_count": 2,
        "parcel_type": "Parcel",
        "service_name": "Next Day",
        "shipment_date": "2026-10-05",
    }


def _rows(text: str) -> list[tuple[str, dict[str, str]]]:
    """Return ``(object name or "", row)`` for every field row of a document."""
    rows = []
    name = ""
    head: list[str] = []
    for line in text.splitlines():
        if line.startswith("#"):
            found = re.fullmatch(r"#+ `([^`]+)`", line)
            name = found.group(1) if found else ""
        elif line.startswith("| Field |"):
            head = [cell.strip() for cell in line.strip("|").split("|")]
        elif line.startswith("| `"):
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            rows.append((name, dict(zip(head, cells, strict=True))))
    return rows


@pytest.mark.parametrize("name", MODULES)
def test_the_document_matches_the_module(name):
    module = MODULES[name]
    rows = _rows((_DOCS / f"{name}.md").read_text("utf-8"))
    paths = [row["Field"].strip("`") for _, row in rows]
    published = {
        row["Field"].strip("`"): row["In `extra` as"].strip("`")
        for _, row in rows
        if row["In `extra` as"] != "no"
    }

    assert len(paths) == len(set(paths))
    assert published == module.EXTRA_FIELDS
    assert set(paths) == set(module.EXTRA_FIELDS) | module.WITHHELD_FIELDS
    assert {
        row["Field"].strip("`")
        for _, row in rows
        if row["In `extra` as"] != "no" and row["Type"] == "not confirmed"
    } == _TYPE_STILL_OPEN[name]
    for heading, row in rows:
        assert row["Field"].strip("`").rpartition(".")[0] == heading

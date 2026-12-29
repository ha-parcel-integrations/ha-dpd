"""Tests for the shared device info."""

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.dpd.const import DOMAIN
from custom_components.dpd.device import build_device_info


def test_account_details_stay_out_of_the_device_name():
    entry = MockConfigEntry(
        domain=DOMAIN, title="user@example.com", data={"email": "user@example.com"}
    )
    assert build_device_info(entry)["name"] == "DPD account"

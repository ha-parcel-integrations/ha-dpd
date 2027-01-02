"""Tests for the DPD config flow."""

from unittest.mock import AsyncMock, patch

import aiohttp
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.dpd.api import DpdApiError, DpdAuthError
from custom_components.dpd.const import (
    CONF_BU,
    CONF_COUNTRY,
    CONF_DE_HARDWARE_ID,
    CONF_DELIVERED_FILTER_AMOUNT,
    CONF_DELIVERED_FILTER_TYPE,
    CONF_INCLUDE_HISTORY,
    CONF_PHONE,
    CONF_REFRESH_TOKEN,
    COUNTRY_AT,
    COUNTRY_DE,
    COUNTRY_PL,
    DEFAULT_BU,
    DOMAIN,
    DpdCaptchaError,
)
from custom_components.dpd.countries.de import session as de_session

_USER_INPUT = {
    CONF_EMAIL: "user@example.com",
    CONF_PASSWORD: "secret",
    CONF_BU: DEFAULT_BU,
}
# The BU selector only accepts lower-case option values (hassfest
# translation-key rule); the stored/internal value stays upper-case.
_USER_FORM_INPUT = {**_USER_INPUT, CONF_BU: DEFAULT_BU.lower()}
_DELIVERED_INPUT = {
    CONF_DELIVERED_FILTER_TYPE: "days",
    CONF_DELIVERED_FILTER_AMOUNT: 14,
}


@pytest.mark.asyncio
async def test_user_flow_creates_entry(hass):
    """Happy path: credentials accepted, then delivered-filter form, then entry."""
    with patch(
        "custom_components.dpd.config_flow.DpdApiClient.async_login",
        new=AsyncMock(return_value=None),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "user"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_USER_FORM_INPUT
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "delivered"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_DELIVERED_INPUT
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == _USER_INPUT[CONF_EMAIL]
    assert result["data"][CONF_EMAIL] == _USER_INPUT[CONF_EMAIL]
    assert result["data"][CONF_BU] == DEFAULT_BU
    assert result["options"][CONF_DELIVERED_FILTER_AMOUNT] == 14
    # Polling cadence is not an option — nothing is stored for it.
    assert "refresh_interval" not in result["options"]


@pytest.mark.asyncio
async def test_user_flow_invalid_auth(hass):
    with patch(
        "custom_components.dpd.config_flow.DpdApiClient.async_login",
        new=AsyncMock(side_effect=DpdAuthError("nope")),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_USER_FORM_INPUT
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [aiohttp.ClientError("boom"), TimeoutError()])
async def test_user_flow_cannot_connect(hass, error):
    with patch(
        "custom_components.dpd.config_flow.DpdApiClient.async_login",
        new=AsyncMock(side_effect=error),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_USER_FORM_INPUT
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.asyncio
async def test_user_flow_aborts_when_already_configured(hass):

    MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"{DEFAULT_BU}:{_USER_INPUT[CONF_EMAIL]}",
        data=_USER_INPUT,
    ).add_to_hass(hass)

    with patch(
        "custom_components.dpd.config_flow.DpdApiClient.async_login",
        new=AsyncMock(return_value=None),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_USER_FORM_INPUT
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.asyncio
async def test_options_flow_updates_filter_and_history(hass):

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"{DEFAULT_BU}:{_USER_INPUT[CONF_EMAIL]}",
        data=_USER_INPUT,
        options={
            CONF_DELIVERED_FILTER_TYPE: "days",
            CONF_DELIVERED_FILTER_AMOUNT: 7,
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            "delivered": {
                CONF_DELIVERED_FILTER_TYPE: "parcels",
                CONF_DELIVERED_FILTER_AMOUNT: 20,
            },
            "history": {
                CONF_INCLUDE_HISTORY: True,
            },
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_DELIVERED_FILTER_TYPE] == "parcels"
    assert result["data"][CONF_DELIVERED_FILTER_AMOUNT] == 20
    assert result["data"][CONF_INCLUDE_HISTORY] is True
    # The polling section is gone; nothing is written for it.
    assert "refresh_interval" not in result["data"]


@pytest.mark.asyncio
async def test_options_flow_ignores_a_legacy_refresh_interval_option(hass):
    """An entry saved while the polling dropdown still existed keeps working.

    The stale ``refresh_interval`` value stays in the stored options until the
    user next saves the form, and is simply never read; submitting the form
    drops it without the flow tripping over it.
    """

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"{DEFAULT_BU}:{_USER_INPUT[CONF_EMAIL]}",
        data=_USER_INPUT,
        options={
            CONF_DELIVERED_FILTER_TYPE: "days",
            CONF_DELIVERED_FILTER_AMOUNT: 7,
            CONF_INCLUDE_HISTORY: False,
            "refresh_interval": 30,
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            "delivered": {
                CONF_DELIVERED_FILTER_TYPE: "days",
                CONF_DELIVERED_FILTER_AMOUNT: 7,
            },
            "history": {CONF_INCLUDE_HISTORY: False},
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "refresh_interval" not in result["data"]


@pytest.mark.asyncio
async def test_reauth_flow_updates_credentials_and_reloads(hass):

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"{DEFAULT_BU}:{_USER_INPUT[CONF_EMAIL]}",
        data=_USER_INPUT,
    )
    entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.dpd.config_flow.DpdApiClient.async_login",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "homeassistant.config_entries.ConfigEntries.async_reload",
            new=AsyncMock(return_value=True),
        ) as mock_reload,
    ):
        result = await entry.start_reauth_flow(hass)
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "reauth_confirm"

        new_creds = {
            CONF_EMAIL: _USER_INPUT[CONF_EMAIL],
            CONF_PASSWORD: "new-secret",
        }
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=new_creds
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new-secret"
    # BU stays the same after reauth
    assert entry.data[CONF_BU] == DEFAULT_BU
    mock_reload.assert_awaited_once_with(entry.entry_id)


@pytest.mark.asyncio
async def test_reauth_flow_surfaces_invalid_auth(hass):

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"{DEFAULT_BU}:{_USER_INPUT[CONF_EMAIL]}",
        data=_USER_INPUT,
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.dpd.config_flow.DpdApiClient.async_login",
        new=AsyncMock(side_effect=DpdAuthError("nope")),
    ):
        result = await entry.start_reauth_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={CONF_EMAIL: _USER_INPUT[CONF_EMAIL], CONF_PASSWORD: "wrong"},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data[CONF_PASSWORD] == _USER_INPUT[CONF_PASSWORD]


@pytest.mark.asyncio
async def test_reauth_flow_aborts_on_different_account(hass):
    """Reauthenticating with another account's credentials aborts the flow."""

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"{DEFAULT_BU}:{_USER_INPUT[CONF_EMAIL]}",
        data=_USER_INPUT,
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.dpd.config_flow.DpdApiClient.async_login",
        new=AsyncMock(return_value=None),
    ):
        result = await entry.start_reauth_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={CONF_EMAIL: "other@example.com", CONF_PASSWORD: "pw"},
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unique_id_mismatch"
    assert entry.data[CONF_EMAIL] == _USER_INPUT[CONF_EMAIL]


@pytest.mark.asyncio
async def test_pl_reauth_updates_existing_entry_instead_of_aborting_as_duplicate(hass):
    """The existing PL number is valid in reauth; it must not be a duplicate."""

    phone = "612345678"
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"PL:{phone}",
        data={
            CONF_COUNTRY: COUNTRY_PL.upper(),
            CONF_PHONE: phone,
            CONF_REFRESH_TOKEN: "expired-token",
        },
    )
    entry.add_to_hass(hass)

    async def _register(session, _phone, _code):
        session.refresh_token = "fresh-token"
        return {}

    with (
        patch(
            "custom_components.dpd.config_flow.DpdPlSession.async_send_sms",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "custom_components.dpd.config_flow.DpdPlSession.async_register",
            new=_register,
        ),
        patch(
            "homeassistant.config_entries.ConfigEntries.async_reload",
            new=AsyncMock(return_value=True),
        ),
    ):
        result = await entry.start_reauth_flow(hass)
        assert result["step_id"] == "phone"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input={CONF_PHONE: "+48 612 345 678"}
        )
        assert result["step_id"] == "sms"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input={"sms_code": "123456"}
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PHONE] == phone
    assert entry.data[CONF_REFRESH_TOKEN] == "fresh-token"


@pytest.mark.asyncio
async def test_user_flow_pl_creates_entry_titled_by_phone_number(hass):
    """The PL flow never collects an email — the entry must not end up with
    a blank title (regression: title used to default to self._email, which
    stays "" for this country)."""
    with (
        patch(
            "custom_components.dpd.config_flow.DpdPlSession.async_send_sms",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "custom_components.dpd.config_flow.DpdPlSession.async_register",
            new=AsyncMock(return_value={}),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input={CONF_BU: "dpd-pl"}
        )
        assert result["step_id"] == "phone"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input={CONF_PHONE: "612345678"}
        )
        assert result["step_id"] == "sms"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input={"sms_code": "123456"}
        )
        assert result["step_id"] == "delivered"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_DELIVERED_INPUT
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "612345678"
    assert result["data"][CONF_COUNTRY] == COUNTRY_PL.upper()
    assert result["data"][CONF_PHONE] == "612345678"
    assert CONF_EMAIL not in result["data"] or result["data"][CONF_EMAIL] == ""


# ---------------------------------------------------------------------------
# DPD Germany — separate web-account stack, branched off the same BU dropdown
# ---------------------------------------------------------------------------

_DE_EMAIL = "user@example.de"
_DE_FORM_INPUT = {
    CONF_EMAIL: _DE_EMAIL,
    CONF_PASSWORD: "secret",
    CONF_BU: "dpd-de",
}


@pytest.mark.asyncio
async def test_user_flow_de_creates_entry_without_a_device_id(hass):
    with patch(
        "custom_components.dpd.config_flow.DpdDeSession.async_login",
        new=AsyncMock(return_value=None),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_DE_FORM_INPUT
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "delivered"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_DELIVERED_INPUT
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_EMAIL] == _DE_EMAIL
    assert result["data"][CONF_COUNTRY] == COUNTRY_DE.upper()
    assert CONF_DE_HARDWARE_ID not in result["data"]
    assert CONF_BU not in result["data"]
    assert result["result"].minor_version == 2


@pytest.mark.asyncio
async def test_user_flow_de_validates_on_its_own_cookie_jar(hass):
    """The validation login must not touch the shared client session."""
    seen = []

    async def _login(self, **kwargs):
        seen.append(self._session)

    with (
        patch(
            "custom_components.dpd.config_flow.DpdDeSession.async_login",
            new=_login,
        ),
        patch("custom_components.dpd.config_flow.async_get_clientsession") as shared,
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_DE_FORM_INPUT
        )

    shared.assert_not_called()
    # Released once the check is done, not kept until Home Assistant stops.
    assert seen and seen[0].closed
    assert isinstance(seen[0].cookie_jar, aiohttp.CookieJar)


@pytest.mark.asyncio
async def test_user_flow_de_invalid_auth(hass):
    with patch(
        "custom_components.dpd.config_flow.DpdDeSession.async_login",
        new=AsyncMock(side_effect=DpdAuthError("nope")),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_DE_FORM_INPUT
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


@pytest.mark.asyncio
async def test_user_flow_de_cannot_connect(hass):
    with patch(
        "custom_components.dpd.config_flow.DpdDeSession.async_login",
        new=AsyncMock(side_effect=aiohttp.ClientError("boom")),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_DE_FORM_INPUT
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "key"),
    [
        (DpdCaptchaError(), "captcha"),
        (DpdApiError(200), "cannot_connect"),
        (DpdAuthError("nope"), "invalid_auth"),
    ],
)
async def test_user_flow_de_maps_each_error(hass, error, key):
    with patch(
        "custom_components.dpd.config_flow.DpdDeSession.async_login",
        new=AsyncMock(side_effect=error),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_DE_FORM_INPUT
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": key}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "key"),
    [
        (DpdCaptchaError(), "captcha"),
        (DpdApiError(200), "cannot_connect"),
    ],
)
async def test_reauth_flow_de_maps_each_error(hass, error, key):

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"DE:{_DE_EMAIL}",
        data={
            CONF_EMAIL: _DE_EMAIL,
            CONF_PASSWORD: "secret",
            CONF_COUNTRY: COUNTRY_DE.upper(),
        },
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.dpd.config_flow.DpdDeSession.async_login",
        new=AsyncMock(side_effect=error),
    ):
        result = await entry.start_reauth_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={CONF_EMAIL: _DE_EMAIL, CONF_PASSWORD: "secret"},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": key}


@pytest.mark.asyncio
async def test_user_flow_de_aborts_when_already_configured(hass):

    MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"DE:{_DE_EMAIL}",
        data={
            CONF_EMAIL: _DE_EMAIL,
            CONF_PASSWORD: "secret",
            CONF_COUNTRY: COUNTRY_DE.upper(),
            CONF_DE_HARDWARE_ID: "existing-hw-id",
        },
    ).add_to_hass(hass)

    with patch(
        "custom_components.dpd.config_flow.DpdDeSession.async_login",
        new=AsyncMock(return_value=None),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_DE_FORM_INPUT
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.asyncio
async def test_reauth_flow_de_updates_credentials_and_reloads(hass):

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"DE:{_DE_EMAIL}",
        data={
            CONF_EMAIL: _DE_EMAIL,
            CONF_PASSWORD: "secret",
            CONF_COUNTRY: COUNTRY_DE.upper(),
            CONF_DE_HARDWARE_ID: "existing-hw-id",
        },
    )
    entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.dpd.config_flow.DpdDeSession.async_login",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "homeassistant.config_entries.ConfigEntries.async_reload",
            new=AsyncMock(return_value=True),
        ),
    ):
        result = await entry.start_reauth_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={CONF_EMAIL: _DE_EMAIL, CONF_PASSWORD: "new-secret"},
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new-secret"


@pytest.mark.asyncio
async def test_reauth_flow_de_surfaces_invalid_auth(hass):

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"DE:{_DE_EMAIL}",
        data={
            CONF_EMAIL: _DE_EMAIL,
            CONF_PASSWORD: "secret",
            CONF_COUNTRY: COUNTRY_DE.upper(),
            CONF_DE_HARDWARE_ID: "existing-hw-id",
        },
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.dpd.config_flow.DpdDeSession.async_login",
        new=AsyncMock(side_effect=DpdAuthError("nope")),
    ):
        result = await entry.start_reauth_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={CONF_EMAIL: _DE_EMAIL, CONF_PASSWORD: "wrong"},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


# ---------------------------------------------------------------------------
# DPD Austria — separate mydpd.at portal, same email/password step as Germany
# ---------------------------------------------------------------------------

_AT_EMAIL = "user@example.at"
_AT_FORM_INPUT = {
    CONF_EMAIL: _AT_EMAIL,
    CONF_PASSWORD: "secret",
    CONF_BU: "dpd-at",
}


@pytest.mark.asyncio
async def test_user_flow_at_creates_entry_with_credentials_only(hass):
    """Austria persists no BU, no device identity and no token."""
    with patch(
        "custom_components.dpd.config_flow.DpdAtSession.async_login",
        new=AsyncMock(return_value=None),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_AT_FORM_INPUT
        )
        assert result["step_id"] == "delivered"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_DELIVERED_INPUT
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == _AT_EMAIL
    assert result["data"][CONF_EMAIL] == _AT_EMAIL
    assert result["data"][CONF_COUNTRY] == COUNTRY_AT.upper()
    assert CONF_BU not in result["data"]
    assert CONF_DE_HARDWARE_ID not in result["data"]


@pytest.mark.asyncio
async def test_user_flow_at_invalid_auth(hass):
    with patch(
        "custom_components.dpd.config_flow.DpdAtSession.async_login",
        new=AsyncMock(side_effect=DpdAuthError("nope")),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_AT_FORM_INPUT
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


@pytest.mark.asyncio
async def test_user_flow_at_cannot_connect(hass):
    with patch(
        "custom_components.dpd.config_flow.DpdAtSession.async_login",
        new=AsyncMock(side_effect=aiohttp.ClientError("boom")),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_AT_FORM_INPUT
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.asyncio
async def test_user_flow_at_is_a_separate_account_from_the_same_address_on_nl(hass):
    """An AT entry must not collide with an NL one for the same email."""

    MockConfigEntry(
        domain=DOMAIN, unique_id=f"DPD-NL:{_AT_EMAIL}", data={}
    ).add_to_hass(hass)

    with patch(
        "custom_components.dpd.config_flow.DpdAtSession.async_login",
        new=AsyncMock(return_value=None),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_AT_FORM_INPUT
        )
        assert result["step_id"] == "delivered"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_DELIVERED_INPUT
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.asyncio
async def test_user_flow_at_aborts_when_already_configured(hass):

    MockConfigEntry(domain=DOMAIN, unique_id=f"AT:{_AT_EMAIL}", data={}).add_to_hass(
        hass
    )

    with patch(
        "custom_components.dpd.config_flow.DpdAtSession.async_login",
        new=AsyncMock(return_value=None),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_AT_FORM_INPUT
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.asyncio
async def test_reauth_at_updates_the_password(hass):

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"AT:{_AT_EMAIL}",
        data={
            CONF_EMAIL: _AT_EMAIL,
            CONF_PASSWORD: "old",
            CONF_COUNTRY: COUNTRY_AT.upper(),
        },
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.dpd.config_flow.DpdAtSession.async_login",
        new=AsyncMock(return_value=None),
    ):
        result = await entry.start_reauth_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={CONF_EMAIL: _AT_EMAIL, CONF_PASSWORD: "new"},
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new"


@pytest.mark.asyncio
async def test_reauth_at_rejects_a_different_account(hass):

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"AT:{_AT_EMAIL}",
        data={
            CONF_EMAIL: _AT_EMAIL,
            CONF_PASSWORD: "old",
            CONF_COUNTRY: COUNTRY_AT.upper(),
        },
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.dpd.config_flow.DpdAtSession.async_login",
        new=AsyncMock(return_value=None),
    ):
        result = await entry.start_reauth_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={CONF_EMAIL: "someone@else.at", CONF_PASSWORD: "new"},
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unique_id_mismatch"


# ---------------------------------------------------------------------------
# The country is asked once, on its own step
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_credential_step_does_not_ask_the_country_again(hass):
    """It used to repeat the dropdown and then discard what was picked."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input={CONF_BU: "dpd-at"}
    )

    assert result["step_id"] == "credentials"
    fields = set(result["data_schema"].schema)
    assert CONF_BU not in fields
    assert {CONF_EMAIL, CONF_PASSWORD} <= fields


@pytest.mark.asyncio
async def test_the_credential_step_names_the_country_that_was_chosen(hass):
    """Shown back as text, so the choice is visible without being re-asked."""
    for value, expected in (
        ("dpd-at", "Austria"),
        ("dpd-de", "Germany"),
        ("brt", "Italy"),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input={CONF_BU: value}
        )
        assert result["description_placeholders"] == {"country": expected}


@pytest.mark.asyncio
async def test_the_country_step_still_routes_poland_past_the_credential_step(hass):
    with patch(
        "custom_components.dpd.config_flow.DpdPlSession.async_send_sms",
        new=AsyncMock(return_value=None),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input={CONF_BU: "dpd-pl"}
        )
    assert result["step_id"] == "phone"


@pytest.mark.asyncio
async def test_user_flow_de_logs_in_during_the_backoff_and_clears_it(hass):

    de_session._CAPTCHA_UNTIL[_DE_EMAIL.lower()] = float("inf")
    de_session._UNOPENED_UNTIL[_DE_EMAIL.lower()] = float("inf")
    attempts = []

    async def _full_login(self, *, respect_backoff):
        attempts.append(respect_backoff)
        return "<portal>"

    async def _hop(self, portal):
        return 'id="modBurgerNavi_btnLogout"'

    with (
        patch.object(de_session.DpdDeSession, "_async_full_login", _full_login),
        patch.object(de_session.DpdDeSession, "_async_hop", _hop),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], user_input=_DE_FORM_INPUT
        )

    assert result["step_id"] == "delivered"
    assert attempts == [False]
    assert not de_session._CAPTCHA_UNTIL and not de_session._UNOPENED_UNTIL


@pytest.mark.asyncio
async def test_options_flow_reloads_with_the_new_options(hass):
    """The reload starts after the options are saved, not before."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"{DEFAULT_BU}:{_USER_INPUT[CONF_EMAIL]}",
        data=_USER_INPUT,
        options={
            CONF_DELIVERED_FILTER_TYPE: "days",
            CONF_DELIVERED_FILTER_AMOUNT: 7,
        },
    )
    entry.add_to_hass(hass)
    seen = []

    result = await hass.config_entries.options.async_init(entry.entry_id)
    with patch.object(
        hass.config_entries,
        "async_schedule_reload",
        side_effect=lambda entry_id: seen.append(dict(entry.options)),
    ):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            user_input={
                "delivered": {
                    CONF_DELIVERED_FILTER_TYPE: "parcels",
                    CONF_DELIVERED_FILTER_AMOUNT: 20,
                },
                "history": {CONF_INCLUDE_HISTORY: True},
            },
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert seen == [result["data"]]

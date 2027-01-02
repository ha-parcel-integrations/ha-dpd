"""Config flow for the DPD integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
import re
from typing import Any
import uuid

import aiohttp
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import (
    async_create_clientsession,
    async_get_clientsession,
)
import voluptuous as vol

from .api import DpdApiClient, DpdApiError, DpdAuthError
from .const import (
    CONF_BU,
    CONF_COUNTRY,
    CONF_DELIVERED_FILTER_AMOUNT,
    CONF_DELIVERED_FILTER_TYPE,
    CONF_DEVICE_ID,
    CONF_INCLUDE_HISTORY,
    CONF_MAGIC_LINK,
    CONF_PHONE,
    CONF_REFRESH_TOKEN,
    CONF_SMS_CODE,
    CONF_UK_LINK_SOURCE,
    COUNTRY_AT,
    COUNTRY_DE,
    COUNTRY_GENERAL,
    COUNTRY_OPTIONS,
    COUNTRY_PL,
    COUNTRY_UK,
    DEFAULT_BU,
    DEFAULT_DELIVERED_FILTER_AMOUNT,
    DEFAULT_DELIVERED_FILTER_TYPE,
    DEFAULT_INCLUDE_HISTORY,
    DOMAIN,
    NEW_COUNTRY_ISSUE_URL,
    DpdCaptchaError,
)
from .countries.at.session import DpdAtSession
from .countries.de.session import DpdDeSession
from .countries.pl.session import DpdPlSession
from .countries.uk.session import (
    DpdUkEmailRequiredError,
    DpdUkLinkError,
    DpdUkNotConsumerError,
    DpdUkSession,
    DpdUkUnrecognisedLinkError,
)

_LOGGER = logging.getLogger(__name__)

# The one selected value that routes to DPD Germany instead of the general
# backend — never added to BUSINESS_UNITS itself (see COUNTRY_OPTIONS).
_DE_BU_VALUE = "DPD-DE"
_PL_BU_VALUE = "DPD-PL"
_AT_BU_VALUE = "DPD-AT"
# The UK consumer-app stack is routed like DE/AT, not a BUSINESS_UNITS entry:
# the existing "DPD-UK" option stays on the shared backend.
_UK_APP_VALUE = "DPD-UK-APP"

# BU value -> English display name, for naming the chosen country back to the
# user on the credential step. The dropdown itself is translated by HA from
# ``selector.bu.options``; this is the fallback those translations key off.
_COUNTRY_LABELS = {option["value"]: option["label"] for option in COUNTRY_OPTIONS}


def _unique_id(country: str, bu: str, email: str) -> str:
    """Build an entry's unique ID for the account it belongs to.

    The separate-stack countries are prefixed by country because the same
    address can hold an account on more than one DPD backend; the shared
    backend stays keyed by business unit, as it always was.
    """
    if country == COUNTRY_DE.upper():
        return f"DE:{email}"
    if country == COUNTRY_AT.upper():
        return f"AT:{email}"
    return f"{bu}:{email}"


_BU_SELECTOR = selector.SelectSelector(
    selector.SelectSelectorConfig(
        # Option values double as translation keys (hassfest requires
        # lower-case, no upper-case BU codes like ``DPD-DE``) — the
        # upper-case value HA stores/sends is recovered via ``.upper()``
        # right after the form submits (see async_step_user).
        options=[bu["value"].lower() for bu in COUNTRY_OPTIONS],
        translation_key=CONF_BU,
        mode=selector.SelectSelectorMode.DROPDOWN,
        sort=True,
    )
)

_FILTER_TYPE_SELECTOR = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=["days", "parcels"],
        translation_key=CONF_DELIVERED_FILTER_TYPE,
        mode=selector.SelectSelectorMode.LIST,
    )
)

_FILTER_AMOUNT_SELECTOR = selector.NumberSelector(
    selector.NumberSelectorConfig(
        min=1,
        max=365,
        step=1,
        mode=selector.NumberSelectorMode.BOX,
    )
)

_COUNTRY_SCHEMA = vol.Schema(
    {vol.Required(CONF_BU): _BU_SELECTOR}, extra=vol.ALLOW_EXTRA
)
_PASSWORD_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)
# The country is chosen on its own step and is not asked again here: the
# credential step names it in its description instead. It used to repeat the
# dropdown, whose value was then discarded in favour of the first answer.
_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): str,
        vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR,
    }
)

_PHONE_SCHEMA = vol.Schema({vol.Required(CONF_PHONE): str})
_SMS_SCHEMA = vol.Schema({vol.Required(CONF_SMS_CODE): str})
_REQUEST_SCHEMA = vol.Schema(
    {vol.Required(CONF_MAGIC_LINK): str, vol.Optional(CONF_EMAIL, default=""): str}
)

_REAUTH_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): str,
        vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR,
    }
)

_DELIVERED_SCHEMA = vol.Schema(
    {
        vol.Required(
            CONF_DELIVERED_FILTER_TYPE, default=DEFAULT_DELIVERED_FILTER_TYPE
        ): _FILTER_TYPE_SELECTOR,
        vol.Required(
            CONF_DELIVERED_FILTER_AMOUNT, default=DEFAULT_DELIVERED_FILTER_AMOUNT
        ): _FILTER_AMOUNT_SELECTOR,
    }
)


class DpdConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the UI-driven configuration flow for the DPD integration."""

    VERSION = 1
    MINOR_VERSION = 2

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._country: str = COUNTRY_GENERAL.upper()
        self._email: str = ""
        self._password: str = ""
        self._bu: str = DEFAULT_BU
        self._phone: str = ""
        self._pl_refresh_token: str = ""
        self._uk_refresh_token: str = ""
        self._uk_device_id: str = ""
        self._uk_source: str = "app"

    def _apply_country_selection(self, selected: str) -> None:
        """Route one BU dropdown value to the country it belongs to.

        Shared by the country step and the credential step, so re-picking on
        the second form genuinely takes effect instead of being discarded in
        favour of the first answer.
        """
        if selected == _DE_BU_VALUE:
            self._country = COUNTRY_DE.upper()
        elif selected == _PL_BU_VALUE:
            self._country = COUNTRY_PL.upper()
        elif selected == _AT_BU_VALUE:
            self._country = COUNTRY_AT.upper()
        elif selected == _UK_APP_VALUE:
            self._country = COUNTRY_UK.upper()
        else:
            self._country, self._bu = COUNTRY_GENERAL.upper(), selected

    def _selected_country_label(self) -> str:
        """Name the chosen country, so the credential step can show it back."""
        for country, value in (
            (COUNTRY_DE, _DE_BU_VALUE),
            (COUNTRY_PL, _PL_BU_VALUE),
            (COUNTRY_AT, _AT_BU_VALUE),
            (COUNTRY_UK, _UK_APP_VALUE),
        ):
            if self._country == country.upper():
                return _COUNTRY_LABELS.get(value, value)
        return _COUNTRY_LABELS.get(self._bu, self._bu)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> DpdOptionsFlowHandler:
        """Return the options flow handler."""
        return DpdOptionsFlowHandler()

    async def _validate_general_credentials(
        self, email: str, password: str, bu: str
    ) -> None:
        """Validate credentials against the live general/NL auth flow."""
        session = async_get_clientsession(self.hass)
        client = DpdApiClient(email, password, session, bu=bu)
        await client.async_login()

    async def _validate_de_credentials(self, email: str, password: str) -> None:
        """Validate credentials against the live DE login.

        The account lives on cookies, so the check gets a jar of its own,
        released as soon as the check is done.
        """
        session = async_create_clientsession(
            self.hass, auto_cleanup=False, cookie_jar=aiohttp.CookieJar()
        )
        try:
            await DpdDeSession(session, email, password).async_login()
        finally:
            session.detach()

    async def _validate_at_credentials(self, email: str, password: str) -> None:
        """Validate credentials against the live mydpd.at portal login."""
        session = async_create_clientsession(
            self.hass, auto_cleanup=False, cookie_jar=aiohttp.CookieJar()
        )
        try:
            await DpdAtSession(session, email, password).async_login()
        finally:
            session.detach()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select the country before asking for country-specific credentials.

        One dropdown for both: DPD Germany's separate account stack sits
        alongside NL and the other business units (``COUNTRY_OPTIONS``) —
        picking it branches this same submit into the DE validation path
        instead of asking "which backend" as a question of its own.
        """
        if user_input is not None:
            self._apply_country_selection(user_input[CONF_BU].upper())
            if self._country == COUNTRY_PL.upper():
                return await self.async_step_phone()
            if self._country == COUNTRY_UK.upper():
                return await self.async_step_request()
            # Kept solely for migration-compatible programmatic callers that
            # supplied the old combined form. The UI schema renders country
            # only, so users always see the country-first flow.
            if CONF_EMAIL in user_input and CONF_PASSWORD in user_input:
                return await self.async_step_credentials(
                    {
                        CONF_EMAIL: user_input[CONF_EMAIL],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    }
                )
            return await self.async_step_credentials()
        return self.async_show_form(
            step_id="user",
            data_schema=_COUNTRY_SCHEMA,
            description_placeholders={"issue_url": NEW_COUNTRY_ISSUE_URL},
        )

    async def async_step_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate the email/password route used by general, German and Austrian DPD."""
        errors: dict[str, str] = {}
        if user_input is not None:
            email, password = user_input[CONF_EMAIL], user_input[CONF_PASSWORD]
            try:
                if self._country == COUNTRY_DE.upper():
                    await self._validate_de_credentials(email, password)
                elif self._country == COUNTRY_AT.upper():
                    await self._validate_at_credentials(email, password)
                else:
                    await self._validate_general_credentials(email, password, self._bu)
            except DpdAuthError:
                errors["base"] = "invalid_auth"
            except DpdCaptchaError:
                errors["base"] = "captcha"
            except (DpdApiError, aiohttp.ClientError, TimeoutError):
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(
                    _unique_id(self._country, self._bu, email)
                )
                self._abort_if_unique_id_configured()
                self._email, self._password = email, password
                return await self.async_step_delivered()
        return self.async_show_form(
            step_id="credentials",
            data_schema=_USER_SCHEMA,
            errors=errors,
            description_placeholders={"country": self._selected_country_label()},
        )

    async def async_step_phone(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Send one SMS to the supplied Polish mobile number."""
        errors: dict[str, str] = {}
        if user_input is not None:
            phone = re.sub(r"\D", "", user_input[CONF_PHONE])
            if phone.startswith("0048"):
                phone = phone[4:]
            elif len(phone) > 9 and phone.startswith("48"):
                phone = phone[2:]
            valid = len(phone) == 9 and phone.isdigit()
            if not valid:
                errors[CONF_PHONE] = "invalid_phone"
            else:
                try:
                    await DpdPlSession(
                        async_get_clientsession(self.hass)
                    ).async_send_sms(phone)
                except DpdAuthError:
                    errors[CONF_PHONE] = "invalid_phone"
                except (DpdApiError, aiohttp.ClientError, TimeoutError):
                    errors["base"] = "cannot_connect"
                else:
                    self._phone = phone
                    return await self.async_step_sms()
        return self.async_show_form(
            step_id="phone", data_schema=_PHONE_SCHEMA, errors=errors
        )

    async def async_step_sms(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Exchange the one-time SMS code for persistable OAuth tokens."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                pl = DpdPlSession(async_get_clientsession(self.hass))
                await pl.async_register(self._phone, user_input[CONF_SMS_CODE])
            except DpdAuthError:
                errors[CONF_SMS_CODE] = "invalid_sms_code"
            except (DpdApiError, aiohttp.ClientError, TimeoutError):
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(f"PL:{self._phone}")
                self._pl_refresh_token = pl.refresh_token or ""
                if self.source == "reauth":
                    reauth_entry = self._get_reauth_entry()
                    # The PL number is deliberately the entry's unique ID.
                    # Do not run ``_abort_if_unique_id_configured`` here:
                    # that would reject the very entry currently being
                    # reauthenticated as "already configured".
                    self._abort_if_unique_id_mismatch()
                    return self.async_update_reload_and_abort(
                        reauth_entry,
                        data_updates={
                            CONF_PHONE: self._phone,
                            CONF_REFRESH_TOKEN: self._pl_refresh_token,
                        },
                    )
                self._abort_if_unique_id_configured()
                return await self.async_step_delivered()
        return self.async_show_form(
            step_id="sms", data_schema=_SMS_SCHEMA, errors=errors
        )

    async def async_step_request(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Exchange a pasted DPD UK magic link for a persistable session."""
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry() if self.source == "reauth" else None
        if user_input is not None:
            email = user_input.get(CONF_EMAIL, "").strip()
            device_id = (
                reauth_entry.data.get(CONF_DEVICE_ID) if reauth_entry else None
            ) or uuid.uuid4().hex
            uk = DpdUkSession(async_get_clientsession(self.hass), None, device_id)
            try:
                consumer_id = await uk.async_sign_in_with_link(
                    email, user_input[CONF_MAGIC_LINK]
                )
            except DpdUkEmailRequiredError:
                errors[CONF_EMAIL] = "email_required"
            except DpdUkUnrecognisedLinkError:
                errors[CONF_MAGIC_LINK] = "unrecognised_link"
            except DpdUkLinkError:
                errors["base"] = "link_expired"
            except DpdUkNotConsumerError:
                errors["base"] = "not_a_consumer"
            except DpdAuthError:
                errors["base"] = "invalid_auth"
            except (DpdApiError, aiohttp.ClientError, TimeoutError):
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(f"UK:{consumer_id}")
                self._email = email
                self._uk_refresh_token = uk.refresh_token or ""
                self._uk_device_id = device_id
                self._uk_source = uk.source
                if reauth_entry is not None:
                    self._abort_if_unique_id_mismatch()
                    return self.async_update_reload_and_abort(
                        reauth_entry,
                        data_updates={
                            CONF_EMAIL: email,
                            CONF_REFRESH_TOKEN: self._uk_refresh_token,
                            CONF_DEVICE_ID: device_id,
                            CONF_UK_LINK_SOURCE: self._uk_source,
                        },
                    )
                self._abort_if_unique_id_configured()
                return await self.async_step_delivered()
        return self.async_show_form(
            step_id="request", data_schema=_REQUEST_SCHEMA, errors=errors
        )

    async def async_step_delivered(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the delivered-parcels filter form."""
        if user_input is not None:
            data: dict[str, Any] = {
                CONF_EMAIL: self._email,
                CONF_PASSWORD: self._password,
                CONF_COUNTRY: self._country,
            }
            if self._country == COUNTRY_UK.upper():
                # Passwordless: the Firebase refresh token and the generated
                # device id are all that is kept.
                data.pop(CONF_PASSWORD)
                data[CONF_REFRESH_TOKEN] = self._uk_refresh_token
                data[CONF_DEVICE_ID] = self._uk_device_id
                data[CONF_UK_LINK_SOURCE] = self._uk_source
            elif self._country == COUNTRY_GENERAL.upper():
                data[CONF_BU] = self._bu
            elif self._country in (COUNTRY_DE.upper(), COUNTRY_AT.upper()):
                # Germany and Austria need nothing beyond the credentials
                # already in ``data``: no BU, no device identity, no persisted
                # token.
                pass
            else:
                data[CONF_PHONE] = self._phone
                data[CONF_REFRESH_TOKEN] = self._pl_refresh_token
            title = self._phone if self._country == COUNTRY_PL.upper() else self._email
            return self.async_create_entry(
                title=title,
                data=data,
                options={
                    CONF_DELIVERED_FILTER_TYPE: user_input[CONF_DELIVERED_FILTER_TYPE],
                    CONF_DELIVERED_FILTER_AMOUNT: int(
                        user_input[CONF_DELIVERED_FILTER_AMOUNT]
                    ),
                },
            )

        return self.async_show_form(
            step_id="delivered",
            data_schema=_DELIVERED_SCHEMA,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Initiate re-authentication for an existing config entry."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the re-auth credential form and update the existing entry on success."""
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()
        country = reauth_entry.data.get(CONF_COUNTRY, COUNTRY_GENERAL.upper())
        if country == COUNTRY_PL.upper():
            self._country = COUNTRY_PL.upper()
            return await self.async_step_phone()
        if country == COUNTRY_UK.upper():
            self._country = COUNTRY_UK.upper()
            return await self.async_step_request()
        bu = reauth_entry.data.get(CONF_BU, DEFAULT_BU)

        if user_input is not None:
            email = user_input[CONF_EMAIL]
            password = user_input[CONF_PASSWORD]

            try:
                if country == COUNTRY_DE.upper():
                    await self._validate_de_credentials(email, password)
                elif country == COUNTRY_AT.upper():
                    await self._validate_at_credentials(email, password)
                else:
                    await self._validate_general_credentials(email, password, bu)
            except DpdAuthError:
                errors["base"] = "invalid_auth"
            except DpdCaptchaError:
                errors["base"] = "captcha"
            except (DpdApiError, aiohttp.ClientError, TimeoutError):
                errors["base"] = "cannot_connect"
            else:
                # Guard against re-authenticating with a *different* DPD
                # account — the entry (and all its entities) belong to the
                # original account's unique_id.
                unique_id = _unique_id(country, bu, email)
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(
                    reauth_entry,
                    data_updates={
                        CONF_EMAIL: email,
                        CONF_PASSWORD: password,
                    },
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=_REAUTH_SCHEMA,
            errors=errors,
        )


class DpdOptionsFlowHandler(OptionsFlowWithReload):
    """Handle DPD options — delivered-parcels filter plus status history.

    The form is rendered with collapsible sections (``delivered`` and
    ``history``) so the unrelated knobs don't compete for attention. HA
    returns the user input nested by section name; we flatten it before
    storing on the config entry so the coordinator can keep reading the
    flat keys directly. Polling cadence is not configurable — the
    coordinator drives it from what the tracked parcels are doing.
    """

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options form."""
        if user_input is not None:
            delivered = user_input.get("delivered", {})
            history = user_input.get("history", {})
            # OptionsFlowWithReload reloads once the new options are saved; a
            # reload scheduled here would start before that, on the old ones.
            return self.async_create_entry(
                title="",
                data={
                    CONF_DELIVERED_FILTER_TYPE: delivered[CONF_DELIVERED_FILTER_TYPE],
                    CONF_DELIVERED_FILTER_AMOUNT: int(
                        delivered[CONF_DELIVERED_FILTER_AMOUNT]
                    ),
                    CONF_INCLUDE_HISTORY: bool(history[CONF_INCLUDE_HISTORY]),
                },
            )

        current = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required("delivered"): section(
                        vol.Schema(
                            {
                                vol.Required(
                                    CONF_DELIVERED_FILTER_TYPE,
                                    default=current.get(
                                        CONF_DELIVERED_FILTER_TYPE,
                                        DEFAULT_DELIVERED_FILTER_TYPE,
                                    ),
                                ): _FILTER_TYPE_SELECTOR,
                                vol.Required(
                                    CONF_DELIVERED_FILTER_AMOUNT,
                                    default=current.get(
                                        CONF_DELIVERED_FILTER_AMOUNT,
                                        DEFAULT_DELIVERED_FILTER_AMOUNT,
                                    ),
                                ): _FILTER_AMOUNT_SELECTOR,
                            }
                        ),
                        {"collapsed": False},
                    ),
                    vol.Required("history"): section(
                        vol.Schema(
                            {
                                vol.Required(
                                    CONF_INCLUDE_HISTORY,
                                    default=current.get(
                                        CONF_INCLUDE_HISTORY,
                                        DEFAULT_INCLUDE_HISTORY,
                                    ),
                                ): selector.BooleanSelector(),
                            }
                        ),
                        {"collapsed": True},
                    ),
                }
            ),
        )

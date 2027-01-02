"""DPD custom component for Home Assistant."""

from __future__ import annotations

from dataclasses import dataclass
import logging

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import (
    async_create_clientsession,
    async_get_clientsession,
)
from homeassistant.helpers.typing import ConfigType

from .api import DpdApiClient, DpdApiError, DpdAuthError
from .const import (
    CONF_BU,
    CONF_COUNTRY,
    CONF_DE_HARDWARE_ID,
    CONF_DEVICE_ID,
    CONF_REFRESH_TOKEN,
    CONF_UK_LINK_SOURCE,
    COUNTRY_AT,
    COUNTRY_DE,
    COUNTRY_GENERAL,
    COUNTRY_PL,
    COUNTRY_UK,
    DEFAULT_BU,
    DOMAIN,
    PLATFORMS,
    UK_SOURCE_APP,
    DpdCaptchaError,
)
from .contents import ContentsStore
from .coordinator import DpdCoordinator
from .countries.at.session import DpdAtSession
from .countries.de.page import DpdPageError
from .countries.de.session import DpdDeSession
from .countries.pl.session import DpdPlSession
from .countries.uk.session import DpdUkSession
from .raw_usage import async_clear_raw_usage, async_watch_raw_usage
from .services import async_setup_services

_LOGGER = logging.getLogger(__name__)


@dataclass
class DpdData:
    """Runtime data attached to a DPD config entry."""

    client: DpdApiClient | None
    coordinator: DpdCoordinator
    de_session: DpdDeSession | None = None
    pl_session: DpdPlSession | None = None
    at_session: DpdAtSession | None = None
    uk_session: DpdUkSession | None = None


type DpdConfigEntry = ConfigEntry[DpdData]


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's actions, once, independent of any entry."""
    async_setup_services(hass)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: DpdConfigEntry) -> bool:
    """Drop the device id older German entries stored; it is no longer used."""
    if entry.version == 1 and entry.minor_version < 2:
        data = dict(entry.data)
        if data.get(CONF_COUNTRY) == COUNTRY_DE.upper():
            data.pop(CONF_DE_HARDWARE_ID, None)
        hass.config_entries.async_update_entry(entry, data=data, minor_version=2)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: DpdConfigEntry) -> bool:
    """Set up DPD from a config entry."""
    session = async_get_clientsession(hass)
    country = entry.data.get(CONF_COUNTRY, COUNTRY_GENERAL.upper())

    client: DpdApiClient | None = None
    de_session: DpdDeSession | None = None
    pl_session: DpdPlSession | None = None
    at_session: DpdAtSession | None = None
    uk_session: DpdUkSession | None = None

    try:
        if country == COUNTRY_DE.upper():
            # The account spans three hosts and lives on cookies, so it gets
            # a jar of its own instead of the shared one.
            de_session = DpdDeSession(
                async_create_clientsession(hass, cookie_jar=aiohttp.CookieJar()),
                entry.data[CONF_EMAIL],
                entry.data[CONF_PASSWORD],
            )
            await de_session.async_login(respect_backoff=True)
        elif country == COUNTRY_PL.upper():

            def _store_refresh_token(token: str) -> None:
                hass.config_entries.async_update_entry(
                    entry, data={**entry.data, CONF_REFRESH_TOKEN: token}
                )

            pl_session = DpdPlSession(
                session, entry.data.get(CONF_REFRESH_TOKEN), _store_refresh_token
            )
            await pl_session.async_login()
        elif country == COUNTRY_AT.upper():
            # The portal keeps its own login cookies, so a second account must
            # not share them.
            at_session = DpdAtSession(
                async_create_clientsession(hass, cookie_jar=aiohttp.CookieJar()),
                entry.data[CONF_EMAIL],
                entry.data[CONF_PASSWORD],
            )
            await at_session.async_login()
        elif country == COUNTRY_UK.upper():

            def _store_uk_refresh_token(token: str) -> None:
                hass.config_entries.async_update_entry(
                    entry, data={**entry.data, CONF_REFRESH_TOKEN: token}
                )

            uk_session = DpdUkSession(
                session,
                entry.data.get(CONF_REFRESH_TOKEN),
                entry.data[CONF_DEVICE_ID],
                _store_uk_refresh_token,
                entry.data.get(CONF_UK_LINK_SOURCE, UK_SOURCE_APP),
            )
            await uk_session.async_login()
        else:
            client = DpdApiClient(
                entry.data[CONF_EMAIL],
                entry.data[CONF_PASSWORD],
                session,
                bu=entry.data.get(CONF_BU, DEFAULT_BU),
            )
            await client.async_login()
    except DpdAuthError as exc:
        # Keep the cause in the integration log (without credentials) so an
        # issue can contain the useful provider-side failure category. HA's
        # ConfigEntryAuthFailed intentionally exposes only a generic message.
        _LOGGER.warning(
            "DPD authentication failed for country %s; reauthentication is "
            "required (%s)",
            country,
            exc,
        )
        raise ConfigEntryAuthFailed("DPD authentication failed") from exc
    except DpdCaptchaError as exc:
        # The password is fine, so this must not start reauth.
        raise ConfigEntryNotReady(
            "DPD Germany is asking for a captcha at login"
        ) from exc
    except DpdPageError as exc:
        raise ConfigEntryNotReady(
            "DPD Germany returned a page in an unexpected layout"
        ) from exc
    except DpdApiError as exc:
        # Non-success HTTP status during the auth flow — almost always a 5xx
        # from DPD's auth tier. Surface it as a transient setup failure so HA
        # retries with backoff instead of pushing the user into reauth.
        raise ConfigEntryNotReady(
            f"DPD authentication service returned HTTP {exc.status_code}"
            if exc.status_code != 200
            else "DPD authentication service sent an unexpected response"
        ) from exc
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise ConfigEntryNotReady("Unable to connect to DPD") from exc

    coordinator = DpdCoordinator(
        hass,
        client,
        entry,
        de_session=de_session,
        pl_session=pl_session,
        at_session=at_session,
        uk_session=uk_session,
    )

    await coordinator.contents_store.async_load()

    # Fetch initial data here, before forwarding to platforms. Raising
    # ConfigEntryNotReady from a forwarded platform is too late for HA to catch
    # cleanly (it logs a warning and half-sets-up the entry); doing the first
    # refresh here lets a transient failure fail the whole entry so HA retries
    # it with backoff.
    await coordinator.async_config_entry_first_refresh()

    # The PL provider can rotate refresh tokens during the first poll.
    if pl_session and pl_session.refresh_token != entry.data.get(CONF_REFRESH_TOKEN):
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_REFRESH_TOKEN: pl_session.refresh_token}
        )
    entry.runtime_data = DpdData(
        client=client,
        coordinator=coordinator,
        de_session=de_session,
        pl_session=pl_session,
        at_session=at_session,
        uk_session=uk_session,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    async_watch_raw_usage(hass, entry, coordinator)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: DpdConfigEntry) -> bool:
    """Unload a DPD config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: DpdConfigEntry) -> None:
    """Delete the contents the user set for the removed entry."""
    await ContentsStore(hass, entry.entry_id).async_remove()
    if not any(
        other.entry_id != entry.entry_id
        for other in hass.config_entries.async_entries(DOMAIN)
    ):
        async_clear_raw_usage(hass)

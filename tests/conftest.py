"""pytest configuration for the DPD test suite."""

import sys

import pytest
from pytest_homeassistant_custom_component.plugins import hass  # noqa: F401

from custom_components.dpd.countries import at, de, general
from custom_components.dpd.countries.at import session as at_session
from custom_components.dpd.countries.de import page as de_page, session as de_session
from custom_components.dpd.countries.uk import (
    normalize as uk_normalize,
    session as uk_session,
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Make ``custom_components.dpd`` loadable in HA tests."""


@pytest.fixture(autouse=True)
def reset_one_shot_warnings():
    """Clear the "already warned this session" flags between tests.

    They are module-level by design -- a user must not be told about the
    same unmapped status or unconfirmed field on every poll -- but that also
    makes them leak across tests, so whether a warning fires would otherwise
    depend on test order.
    """

    de._WARNED.clear()
    de_page._MISSING_LOGGED.clear()
    de_page._PAGER_LOGGED.clear()
    de_page._PANEL_LOGGED.clear()
    de_session._WARNED.clear()
    de_session._CAPTCHA_UNTIL.clear()
    de_session._UNOPENED_UNTIL.clear()
    de_session._REJECTED_UNTIL.clear()
    de_session._REJECTIONS.clear()
    general._unknown_descriptions_logged.clear()
    general._unknown_event_types_logged.clear()
    at._SEEN_STAGES.clear()
    at._SEEN_STATE_NAMES.clear()
    at_session._REFUSALS_LOGGED.clear()
    at._SEEN_INFO_TYPES.clear()
    at._SEEN_REASONS.clear()
    at._BAD_TIMESTAMPS.clear()
    at._UNEXPECTED_SHAPES.clear()
    uk_normalize._SEEN_FIELDS.clear()
    uk_normalize._UNMAPPED_EVENTS.clear()
    uk_normalize._BAD_DATES.clear()
    uk_normalize._UNMAPPED_STATUSES.clear()
    uk_session._REFUSALS_LOGGED.clear()


if sys.platform == "win32":
    # pytest-homeassistant-custom-component blocks socket *creation*
    # (``disable_socket(allow_unix_socket=True)``) in its per-test setup hook.
    # That is fine on Linux, where asyncio's self-pipe is an AF_UNIX
    # socketpair — but Windows event loops build theirs from AF_INET sockets,
    # so every async test dies with ``SocketBlockedError`` while the event
    # loop fixture is being created. Neutralise the creation block on Windows
    # and keep the network guard as the plugin's connect-time allowlist
    # (``socket_allow_hosts(["127.0.0.1"])``, applied right before the
    # ``disable_socket`` call we swallow here).
    import pytest_socket

    pytest_socket.disable_socket = lambda allow_unix_socket=False: None

    # HA's aiohttp helper hardcodes aiohttp's AsyncResolver, whose aiodns
    # backend refuses the Proactor loop the suite runs on under Windows.
    # Swap in the threaded resolver for the tests — no test resolves DNS.
    from aiohttp.resolver import ThreadedResolver
    import homeassistant.helpers.aiohttp_client as _ha_aiohttp_client

    _ha_aiohttp_client.AsyncResolver = ThreadedResolver

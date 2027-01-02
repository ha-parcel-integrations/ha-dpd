"""Coordinator for the DPD integration."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import hashlib
import logging
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import DpdApiClient, DpdApiError, DpdAuthError
from .const import (
    CONF_INCLUDE_HISTORY,
    DEFAULT_INCLUDE_HISTORY,
    DELIVERED_DESCRIPTION,
    DOMAIN,
    DPD_AT_DIR_INCOMING,
    DPD_AT_DIR_RETURNS,
    DPD_AT_DIR_SENT,
    HOT_INTERVAL_MINUTES,
    HOT_LOOKAHEAD_HOURS,
    MID_INTERVAL_MINUTES,
    QUIET_WINDOW_END_HOUR,
    QUIET_WINDOW_START_HOUR,
    RETRY_INTERVAL_MINUTES,
    STAGGER_MINUTES,
    ParcelStatus,
)
from .contents import ContentsStore, normalize_code
from .countries.at import normalize_parcel_at
from .countries.at.extra_fields import FIELDS as AT_FIELDS
from .countries.at.session import DpdAtSession
from .countries.de import async_get_all_parcels_de
from .countries.de.session import DpdDeSession
from .countries.general import (
    has_known_description,
    is_parcel_shop,
    map_parcel_status,
    newest_mapped_event,
    positive_number,
    public_raw,
    reached_pickup_point,
    shipment_zone,
    split_inbox,
)
from .countries.general.extra_fields import FIELDS as GENERAL_FIELDS
from .countries.pl import is_finished, merge_detail, normalize_parcel_pl
from .countries.pl.extra_fields import FIELDS as PL_FIELDS
from .countries.pl.session import DpdPlSession
from .countries.uk import build_history_uk, normalize_parcel_uk
from .countries.uk.extra_fields import FIELDS as UK_FIELDS
from .countries.uk.session import DpdUkSession
from .parcels import (
    _apply_delivered_filter,
    _apply_delivered_filter_canonical,
    _augment_dimensions,
    _description,
    build_history,
    filter_active_shipments,
    filter_delivered_shipments,
    fmp_hashcode,
    log_unknown_descriptions,
    normalize_parcel,
    shipment_from_detail,
    sort_parcels_by_ts,
)

_LOGGER = logging.getLogger(__name__)

# A failed detail call is retried once its parcel's status moves, or after
# this long: a delivered parcel's status never moves, and its detail is the
# only place the other parcels of its shipment are named.
_DETAIL_RETRY = timedelta(hours=1)
_LONG_AGO = datetime.min.replace(tzinfo=UTC)

# Detail-only ``extra`` fields that stay true after the status moves. The detail
# is not read again then, so the other ones would go stale.
_LASTING_DETAIL_EXTRA = frozenset(
    {
        "customer_reference",
        "destination_country",
        "direction",
        "id_check_required",
        "origin_country",
        "shipment_type",
    }
)


def _stagger_minutes(entry_id: str) -> int:
    """Deterministic per-install offset, stable across restarts."""
    digest = hashlib.sha256(entry_id.encode()).hexdigest()
    return int(digest, 16) % STAGGER_MINUTES


def _in_quiet_window(moment: datetime) -> bool:
    """Whether ``moment`` (local time) falls in the no-polling window."""
    return QUIET_WINDOW_START_HOUR <= moment.hour < QUIET_WINDOW_END_HOUR


def _next_anchor(now: datetime) -> datetime:
    """Return the next of the two daily anchors (00:00 / 06:00 local)."""
    six_today = now.replace(
        hour=QUIET_WINDOW_END_HOUR, minute=0, second=0, microsecond=0
    )
    if now < six_today:
        return six_today
    return (now + timedelta(days=1)).replace(
        hour=QUIET_WINDOW_START_HOUR, minute=0, second=0, microsecond=0
    )


def _hottest_tier_minutes(active_parcels: list[dict], now: datetime) -> int:
    """Tier for the account-based model (Section 2.2).

    Unlike a barcode-based coordinator this never returns ``None`` — a single
    account call already returns the full account state, so the mid-tier
    poll is also the only way to discover a new shipment. ``active_parcels``
    is expected to already be incoming + outgoing, not-yet-delivered.
    """
    for parcel in active_parcels:
        if parcel["status"] != ParcelStatus.OUT_FOR_DELIVERY:
            continue
        planned_from = parcel.get("planned_from")
        if not planned_from:
            return HOT_INTERVAL_MINUTES
        planned_dt = dt_util.parse_datetime(planned_from)
        if planned_dt is None:
            return HOT_INTERVAL_MINUTES
        if dt_util.as_utc(now) >= dt_util.as_utc(planned_dt) - timedelta(
            hours=HOT_LOOKAHEAD_HOURS
        ):
            return HOT_INTERVAL_MINUTES

    return MID_INTERVAL_MINUTES


# Home Assistant floors the loop time when it schedules a refresh, so a poll
# aimed exactly at an anchor can fire up to a second early, land just outside
# the quiet window and reschedule itself for the same anchor in a tight loop.
_ANCHOR_SLACK = timedelta(seconds=2)


def _next_update_interval(now: datetime, tier_minutes: int, entry_id: str) -> timedelta:
    """Turn a tier into the coordinator's next ``update_interval``.

    Clamp the naive next-due time forward to the next anchor whenever it
    would land inside the quiet window — including when ``now`` itself is
    already inside it (an anchor poll computing its own follow-up).
    """
    if _in_quiet_window(now):
        return _next_anchor(now) - now + _ANCHOR_SLACK

    stagger = timedelta(minutes=_stagger_minutes(entry_id))
    candidate = now + timedelta(minutes=tier_minutes) + stagger
    if _in_quiet_window(candidate):
        return _next_anchor(now) - now + _ANCHOR_SLACK
    return candidate - now


def _is_transient(err: Exception) -> bool:
    """Whether a failed poll is likely to pass on its own.

    Only server errors, timeouts and lost connections. A captcha, a changed
    page or a refusal does not get better by showing old parcels.
    """
    if isinstance(err, UpdateFailed) and isinstance(err.__cause__, DpdApiError):
        return err.__cause__.status_code >= 500
    if isinstance(err, aiohttp.ClientResponseError):
        return err.status >= 500
    return isinstance(
        err, (TimeoutError, aiohttp.ClientConnectionError, aiohttp.ClientPayloadError)
    )


class DpdCoordinator(DataUpdateCoordinator[dict[str, list[dict]]]):
    """Coordinator that polls the DPD parcels API on a dynamic schedule.

    Dispatches the fetch to the general/NL+BU backend, DPD Germany's web
    account, DPD Poland's OAuth backend, DPD Austria's mydpd.at portal or
    DPD UK's consumer-app backend,
    based on which session was passed
    — everything past that one dispatch point (sorting, filtering,
    event-firing, the polling recompute) is shared.
    """

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        client: DpdApiClient | None,
        entry: ConfigEntry,
        *,
        de_session: DpdDeSession | None = None,
        pl_session: DpdPlSession | None = None,
        at_session: DpdAtSession | None = None,
        uk_session: DpdUkSession | None = None,
    ) -> None:
        """Initialize the coordinator.

        ``client`` is the general/NL+BU transport; ``de_session`` is DPD
        Germany's web-account session. Exactly one of the two is used per hub —
        ``__init__.py`` constructs the right one for the hub's country.
        """
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            # Recomputed at the end of every refresh — start on the hot
            # cadence so the first poll after setup happens promptly,
            # whatever it turns out to find.
            update_interval=timedelta(minutes=HOT_INTERVAL_MINUTES),
        )
        self._client = client
        self._de_session = de_session
        self._pl_session = pl_session
        self._at_session = at_session
        self._uk_session = uk_session
        self.contents_store = ContentsStore(hass, entry.entry_id)
        # Every code the account lists, delivered ones past the retention filter
        # included: update_contents asks which account a code belongs to.
        self.known_codes: frozenset[str] = frozenset()
        # barcode -> last seen ParcelStatus. ``None`` on the first refresh so
        # we can suppress events for parcels that already existed when the
        # integration started (we do not know their previous state).
        self._known_state: dict[str, ParcelStatus] | None = None
        # barcode -> last seen (planned_from, planned_to) tuple. Mirrors
        # ``_known_state`` for delivery-time-change detection.
        self._known_delivery_times: dict[str, tuple[str | None, str | None]] | None = (
            None
        )
        # barcode -> last seen ParcelStatus for *outgoing* parcels (sent +
        # returns), tracked across the active and delivered buckets so a status
        # change or a transition-to-delivered fires an outgoing event. ``None``
        # on the first refresh for the same suppression reason as
        # ``_known_state``.
        self._known_outgoing_state: dict[str, ParcelStatus] | None = None
        # barcode -> per-parcel fields fetched from the detail endpoint
        # (``receiver_name``, ``weight``, ``dimensions``). The list endpoint
        # doesn't carry these; the detail endpoint does, but it costs an
        # extra HTTP call per parcel. None of these fields change for a
        # known parcel, so we fetch the detail once per barcode and reuse
        # the result for the integration's lifetime. A failed detail call is
        # cached as ``{"_failed": True, ...}`` so we don't hammer DPD when
        # their endpoint is flaky — retried once the parcel's status moves,
        # or after ``_DETAIL_RETRY``.
        self._detail_cache: dict[str, dict[str, Any]] = {}
        # barcode -> the other parcel numbers of its shipment, from the same
        # detail call (see _async_get_siblings).
        self._sibling_numbers: dict[str, list[str]] = {}
        # barcode -> a sibling's list-shaped record from its last successful
        # detail call; once it reads delivered, it is not fetched again.
        self._sibling_cache: dict[str, dict[str, Any]] = {}
        # Parcels once seen waiting at a pickup point: with the history option
        # off nothing else remembers it after collection.
        self._seen_at_pickup_point: set[str] = set()
        # barcode -> track.dpd.co.uk parcelCode, or ``None`` on a failed
        # lookup. UK-only (see _enrich_uk_tracking_cache); the code never
        # changes for a given parcel, so — like the detail cache above — one
        # successful (or failed) lookup per barcode is cached for the
        # integration's lifetime, never refetched.
        self._uk_tracking_cache: dict[str, str | None] = {}
        # parcelCode -> (what the status last read, its timeline). UK app only.
        self._uk_history_cache: dict[str, tuple[tuple, list[dict]]] = {}
        # Cached device id for this account, attached to every fired event so
        # device-trigger automations can filter to a specific DPD account.
        # ``None`` until the device exists (i.e. the sensors are set up).
        self._cached_device_id: str | None = None
        # Timestamp of the last successful poll, surfaced by a diagnostic
        # sensor so users can alert on a silently-stale integration (the
        # count sensors only change when a value changes, not every poll).
        self.last_success_time: datetime | None = None
        # Failed polls in a row. ``last_update_success`` stays true through the
        # first transient one, so code that needs a real answer checks this.
        self.consecutive_failures = 0
        # When the current data was kept over a failed poll, else ``None``.
        self.kept_data_since: datetime | None = None
        # Tier last computed by _hottest_tier_minutes — surfaced in
        # diagnostics. None until the first successful refresh.
        self._current_tier_minutes: int | None = None

    @property
    def current_tier_minutes(self) -> int | None:
        """Tier minutes computed on the last refresh (diagnostics only)."""
        return self._current_tier_minutes

    def _general_status(self, shipment: dict) -> ParcelStatus:
        """Map a raw shipment, with its newest known event as the fallback."""
        cached = self._detail_cache.get(shipment.get("parcelNumber") or "") or {}
        event = cached.get("event")
        return map_parcel_status(shipment, event["status"] if event else None)

    def _split_delivered(self, shipments: list[dict]) -> tuple[list[dict], list[dict]]:
        """Split raw shipments into ``(active, delivered)``."""
        active: list[dict] = []
        delivered: list[dict] = []
        for shipment in shipments:
            done = self._general_status(shipment) is ParcelStatus.DELIVERED
            (delivered if done else active).append(shipment)
        return active, delivered

    def _apply_contents(self, parcel: dict) -> None:
        """Put the user's own contents text over the carrier's, when there is one."""
        user_value = self.contents_store.get(parcel.get("barcode") or "")
        if user_value is not None:
            parcel["contents"] = user_value

    @callback
    def async_reapply_contents(self) -> None:
        """Re-read the contents store into the published parcels, without a poll.

        Publishes new dicts: Home Assistant's current states hold the old ones,
        so changing those in place would look like no change at all.
        """

        def reapplied(parcel: dict) -> dict:
            # No DPD transport fills contents, so clearing leaves nothing.
            copy = {**parcel, "contents": None}
            self._apply_contents(copy)
            return copy

        self.data = {
            bucket: [reapplied(parcel) for parcel in parcels]
            for bucket, parcels in (self.data or {}).items()
        }
        self.async_update_listeners()

    def knows_parcel(self, barcode: str) -> bool:
        """Whether the last poll saw this parcel on the account.

        Reads the remembered state, which covers every parcel, so a delivered
        parcel cut from ``data`` by the delivered-parcels option still counts.
        """
        return any(
            barcode in (known or {})
            for known in (self._known_state, self._known_outgoing_state)
        )

    def _device_id(self) -> str | None:
        """Resolve (and cache) this account's device id for event payloads.

        Looked up from the device registry by config entry. Stays ``None``
        until the device has been registered (the sensors create it on first
        setup), which is harmless because events are suppressed on the very
        first refresh anyway.
        """
        if self._cached_device_id is not None:
            return self._cached_device_id
        registry = dr.async_get(self.hass)
        device = next(
            iter(
                dr.async_entries_for_config_entry(registry, self.config_entry.entry_id)
            ),
            None,
        )
        if device is not None:
            self._cached_device_id = device.id
        return self._cached_device_id

    async def _async_update_data(self) -> dict[str, list[dict]]:
        try:
            result = await self._async_poll()
        except Exception as err:
            self.consecutive_failures += 1
            self.kept_data_since = None
            if (
                self.consecutive_failures == 1
                and self.data is not None
                and _is_transient(err)
            ):
                # Not moved out of the quiet window: that would show the old
                # data until 06:00.
                self.kept_data_since = datetime.now(UTC)
                self.update_interval = timedelta(minutes=RETRY_INTERVAL_MINUTES)
                _LOGGER.debug(
                    "DPD poll failed (%r); keeping the last parcels and trying "
                    "again in %s minutes",
                    err,
                    RETRY_INTERVAL_MINUTES,
                )
                return self.data
            # The base class keeps the last interval after a failure, which
            # after an overnight poll is the whole quiet window.
            now = dt_util.now()
            data = self.data or {}
            self.update_interval = _next_update_interval(
                now,
                _hottest_tier_minutes(
                    data.get("incoming_active", []) + data.get("outgoing_active", []),
                    now,
                ),
                self.config_entry.entry_id,
            )
            raise
        self.consecutive_failures = 0
        self.kept_data_since = None
        return result

    async def _async_poll(self) -> dict[str, list[dict]]:
        if self._de_session is not None:
            incoming_all, outgoing_all = await self._async_fetch_de()
        elif self._pl_session is not None:
            incoming_all, outgoing_all = await self._async_fetch_pl()
        elif self._at_session is not None:
            incoming_all, outgoing_all = await self._async_fetch_at()
        elif self._uk_session is not None:
            incoming_all, outgoing_all = await self._async_fetch_uk()
        else:
            incoming_all, outgoing_all = await self._async_fetch_general()

        for parcel in incoming_all + outgoing_all:
            self._apply_contents(parcel)
        self.known_codes = frozenset(
            normalize_code(parcel["barcode"])
            for parcel in incoming_all + outgoing_all
            if parcel.get("barcode")
        )

        # Events and remembered state cover every parcel; the retention option
        # only limits what the delivered sensors show.
        self._fire_change_events(incoming_all)
        self._fire_outgoing_change_events(outgoing_all)

        self._known_state = {
            p["barcode"]: p["status"] for p in incoming_all if p.get("barcode")
        }
        self._known_delivery_times = {
            p["barcode"]: (p.get("planned_from"), p.get("planned_to"))
            for p in incoming_all
            if p.get("barcode")
        }
        self._known_outgoing_state = {
            p["barcode"]: p["status"] for p in outgoing_all if p.get("barcode")
        }

        self.last_success_time = datetime.now(UTC)

        incoming_active = [p for p in incoming_all if not p["delivered"]]
        outgoing_active = [p for p in outgoing_all if not p["delivered"]]

        now = dt_util.now()
        self._current_tier_minutes = _hottest_tier_minutes(
            incoming_active + outgoing_active, now
        )
        self.update_interval = _next_update_interval(
            now, self._current_tier_minutes, self.config_entry.entry_id
        )

        return {
            "incoming_active": incoming_active,
            "incoming_delivered": _apply_delivered_filter_canonical(
                [p for p in incoming_all if p["delivered"]], self.config_entry
            ),
            "outgoing_active": outgoing_active,
            "outgoing_delivered": _apply_delivered_filter_canonical(
                [p for p in outgoing_all if p["delivered"]], self.config_entry
            ),
        }

    async def _async_fetch_general(self) -> tuple[list[dict], list[dict]]:
        """Fetch + normalize the general/NL+BU backend, split active/delivered.

        Returns each bucket already sorted (active ascending on
        ``planned_from``, delivered descending on ``delivered_at``). Delivered
        parcels are not trimmed here: ``_async_poll`` applies the retention
        filter after the events fire. The raw filter below only decides which
        delivered parcels are worth the detail/history enrichment requests.
        """
        assert self._client is not None
        try:
            incoming, outgoing = split_inbox(await self._client.async_get_parcels())
        except DpdAuthError as err:
            _LOGGER.error("DPD authentication failed: %s", err)
            raise ConfigEntryAuthFailed("DPD authentication failed") from err
        except DpdApiError as err:
            _LOGGER.warning("DPD parcels endpoint unreachable: %s", err)
            raise UpdateFailed(f"DPD error: {err}") from err
        # aiohttp.ClientError is wrapped automatically by DataUpdateCoordinator.

        log_unknown_descriptions(incoming + outgoing)
        # Before anything is added to the entries below.
        for shipment in incoming + outgoing:
            GENERAL_FIELDS.warn_unknown_fields(shipment)

        # Load each event zone off the event loop; the parsers then find it
        # already cached.
        for zone_name in {
            zone
            for shipment in incoming + outgoing
            if (zone := (shipment.get("status") or {}).get("eventDateAndTimeZoneId"))
            is not None
        }:
            await dt_util.async_get_time_zone(zone_name)

        incoming_active = filter_active_shipments(incoming)
        all_incoming_delivered = filter_delivered_shipments(incoming)
        incoming_delivered = self._apply_delivered_filter(all_incoming_delivered)
        outgoing_active = filter_active_shipments(outgoing)
        all_outgoing_delivered = filter_delivered_shipments(outgoing)
        outgoing_delivered = self._apply_delivered_filter(all_outgoing_delivered)

        await self._enrich_with_fmp(incoming_active)
        await self._enrich_detail_cache(
            incoming_active + incoming_delivered,
            outgoing_active + outgoing_delivered,
        )

        # The parcels the list leaves out join before anything is normalized,
        # so from here on they are parcels like any other.
        if siblings := await self._async_get_siblings(incoming):
            log_unknown_descriptions(siblings)
            incoming = incoming + siblings

        # Split again: a sibling joined, or the events of a parcel whose own
        # status we do not know say it was delivered.
        incoming_active, all_incoming_delivered = self._split_delivered(incoming)
        incoming_delivered = self._apply_delivered_filter(all_incoming_delivered)
        outgoing_active, all_outgoing_delivered = self._split_delivered(outgoing)
        outgoing_delivered = self._apply_delivered_filter(all_outgoing_delivered)

        bu = self._client.bu
        if bu == "DPD-UK":
            await self._enrich_uk_tracking_cache(
                incoming_active
                + incoming_delivered
                + outgoing_active
                + outgoing_delivered
            )

        _LOGGER.debug(
            "DPD shipments fetched: %d incoming (%d active, %d delivered shown), "
            "%d outgoing (%d active, %d delivered shown)",
            len(incoming),
            len(incoming_active),
            len(incoming_delivered),
            len(outgoing),
            len(outgoing_active),
            len(outgoing_delivered),
        )
        if incoming or outgoing:
            _LOGGER.debug(
                "DPD raw parcels payload: %s",
                {
                    "incomingShipments": [public_raw(s) for s in incoming],
                    "sendingShipments": [public_raw(s) for s in outgoing],
                },
            )

        def _normalize(parcel: dict) -> dict:
            barcode = parcel.get("parcelNumber") or ""
            cached = self._detail_cache.get(barcode) or {}
            if self._general_status(parcel) is ParcelStatus.AT_PICKUP_POINT:
                self._seen_at_pickup_point.add(barcode)
            weight = cached.get("weight")
            dimensions = cached.get("dimensions")
            history = cached.get("history")
            detail_extra = cached.get("extra") or {}
            if cached.get("_status_description") != _description(parcel):
                detail_extra = {
                    name: value
                    for name, value in detail_extra.items()
                    if name in _LASTING_DETAIL_EXTRA
                }
            # Mirror weight + dimensions back onto the raw payload too so
            # ``state_attr(..., 'raw').weight`` / ``.dimensions`` works for
            # users who want the native shape under raw rather than the
            # carrier-agnostic top-level keys. The list endpoint never
            # populates these, so adding them is non-destructive.
            if weight is not None and "weight" not in parcel:
                parcel["weight"] = weight
            if dimensions is not None and "dimensions" not in parcel:
                parcel["dimensions"] = dimensions
            # ``receiver.name`` is a person on a home delivery and the shop on
            # a ParcelShop one, so after a reroute the cached name is unusable
            # until the detail has been read again.
            receiver = (
                cached.get("receiver_name")
                if cached.get("_parcel_shop") == is_parcel_shop(parcel)
                else None
            )
            return normalize_parcel(
                parcel,
                receiver=receiver,
                weight=weight,
                dimensions=dimensions,
                history=history,
                detail_extra=detail_extra,
                bu=bu,
                uk_tracking_code=self._uk_tracking_cache.get(barcode),
                event=cached.get("event"),
                reached_pickup=bool(cached.get("reached_pickup"))
                or barcode in self._seen_at_pickup_point,
            )

        normalized_active = sort_parcels_by_ts(
            [_normalize(p) for p in incoming_active],
            "planned_from",
        )
        normalized_delivered = sort_parcels_by_ts(
            [_normalize(p) for p in all_incoming_delivered],
            "delivered_at",
            descending=True,
        )
        normalized_outgoing = sort_parcels_by_ts(
            [_normalize(p) for p in outgoing_active],
            "planned_from",
        )
        normalized_outgoing_delivered = sort_parcels_by_ts(
            [_normalize(p) for p in all_outgoing_delivered],
            "delivered_at",
            descending=True,
        )

        # Incoming = active + delivered, combined so the transition to
        # delivered is visible in one set (mirrors the outgoing pattern).
        incoming_all = normalized_active + normalized_delivered
        # Outgoing = active + delivered sent shipments, combined so a hop from
        # in-transit to delivered is visible in one set.
        outgoing_all = normalized_outgoing + normalized_outgoing_delivered
        return incoming_all, outgoing_all

    async def _async_fetch_de(self) -> tuple[list[dict], list[dict]]:
        """Fetch + normalize DPD Germany's web account, split active/delivered.

        DE has no BU, no FMP and no UK-style tracking lookup — the whole
        enrichment happens inside ``async_get_all_parcels_de`` before this
        returns, so the buckets it hands back are already fully normalized.
        A captcha at login is a ``DpdApiError``, never an auth failure: the
        password is fine, so it must not start reauth.
        """
        assert self._de_session is not None
        try:
            incoming, outgoing = await async_get_all_parcels_de(
                self._de_session, include_history=self._include_history
            )
        except DpdAuthError as err:
            _LOGGER.error("DPD Germany authentication failed: %s", err)
            raise ConfigEntryAuthFailed("DPD Germany authentication failed") from err
        except DpdApiError as err:
            _LOGGER.warning("DPD Germany endpoint unreachable: %s", err)
            raise UpdateFailed(f"DPD Germany error: {err}") from err

        incoming_active = [p for p in incoming if not p["delivered"]]
        incoming_delivered = [p for p in incoming if p["delivered"]]
        outgoing_active = [p for p in outgoing if not p["delivered"]]
        outgoing_delivered = [p for p in outgoing if p["delivered"]]

        _LOGGER.debug(
            "DPD Germany shipments fetched: %d incoming (%d active, %d delivered), "
            "%d outgoing (%d active, %d delivered)",
            len(incoming),
            len(incoming_active),
            len(incoming_delivered),
            len(outgoing),
            len(outgoing_active),
            len(outgoing_delivered),
        )
        if incoming or outgoing:
            _LOGGER.debug(
                "DPD Germany raw parcels payload: %s",
                [p["raw"] for p in incoming + outgoing],
            )

        normalized_active = sort_parcels_by_ts(incoming_active, "planned_from")
        normalized_delivered = sort_parcels_by_ts(
            incoming_delivered, "delivered_at", descending=True
        )
        normalized_outgoing = sort_parcels_by_ts(outgoing_active, "planned_from")
        normalized_outgoing_delivered = sort_parcels_by_ts(
            outgoing_delivered, "delivered_at", descending=True
        )

        incoming_all = normalized_active + normalized_delivered
        outgoing_all = normalized_outgoing + normalized_outgoing_delivered
        return incoming_all, outgoing_all

    async def _async_fetch_pl(self) -> tuple[list[dict], list[dict]]:
        """Fetch Poland's receiver inbox and enrich active parcels only."""
        assert self._pl_session is not None
        pl_session = self._pl_session
        try:
            parcels = await pl_session.async_get_parcels()
            for parcel in parcels:
                PL_FIELDS.warn_unknown_fields(parcel)
            active = [p for p in parcels if not is_finished(p)]
            semaphore = asyncio.Semaphore(3)

            async def detail(parcel: dict) -> dict:
                waybill = parcel.get("waybill")
                if not waybill:
                    return parcel
                try:
                    async with semaphore:
                        detail_payload = await pl_session.async_get_parcel_detail(
                            str(waybill)
                        )
                        PL_FIELDS.warn_unknown_fields(detail_payload)
                        return merge_detail(parcel, detail_payload)
                except (DpdApiError, aiohttp.ClientError, TimeoutError, ValueError):
                    return parcel

            enriched = await asyncio.gather(*(detail(p) for p in active))
        except DpdAuthError as err:
            _LOGGER.error("DPD Poland authentication failed: %s", err)
            raise ConfigEntryAuthFailed("DPD Poland authentication failed") from err
        except DpdApiError as err:
            raise UpdateFailed(f"DPD Poland error: {err}") from err
        by_waybill = {p.get("waybill"): p for p in enriched}
        normalized = [
            normalize_parcel_pl(
                by_waybill.get(parcel.get("waybill"), parcel),
                include_history=self._include_history,
            )
            for parcel in parcels
        ]
        incoming_active = sort_parcels_by_ts(
            [p for p in normalized if not p["delivered"]], "planned_from"
        )
        incoming_delivered = sort_parcels_by_ts(
            [p for p in normalized if p["delivered"]],
            "delivered_at",
            descending=True,
        )
        return incoming_active + incoming_delivered, []

    async def _async_fetch_uk(self) -> tuple[list[dict], list[dict]]:
        """Fetch DPD UK's consumer-app inbox (received parcels only)."""
        assert self._uk_session is not None
        try:
            active, inactive = await self._uk_session.async_get_parcels()
            normalized = [
                normalize_parcel_uk(
                    parcel,
                    inactive=is_inactive,
                    history=await self._uk_history(parcel),
                )
                for parcels, is_inactive in ((active, False), (inactive, True))
                for parcel in parcels
            ]
        except DpdAuthError as err:
            _LOGGER.error("DPD UK authentication failed: %s", err)
            raise ConfigEntryAuthFailed("DPD UK authentication failed") from err
        except DpdApiError as err:
            raise UpdateFailed(f"DPD UK error: {err}") from err

        incoming_active = sort_parcels_by_ts(
            [p for p in normalized if not p["delivered"]], "planned_from"
        )
        incoming_delivered = sort_parcels_by_ts(
            [p for p in normalized if p["delivered"]],
            "delivered_at",
            descending=True,
        )
        return incoming_active + incoming_delivered, []

    async def _uk_history(self, parcel: dict) -> list[dict] | None:
        """Read a UK parcel's timeline when the history option is on.

        One request per parcel, repeated only once its status has moved, the
        same rule as the general backend's detail cache. A failed read is kept
        as an empty timeline until then.
        """
        assert self._uk_session is not None
        if not self._include_history:
            return None
        code = parcel.get("parcelCode")
        if not isinstance(code, str) or not code:
            return []
        moved = (parcel.get("parcelStatusType"), parcel.get("trackingStatusCurrent"))
        cached = self._uk_history_cache.get(code)
        if cached is not None and cached[0] == moved:
            return cached[1]
        events = await self._uk_session.async_get_parcel_events(code)
        # The record itself is checked by the UK normaliser.
        UK_FIELDS.warn_unknown_fields({"events": events or []})
        history = build_history_uk(events or [])
        self._uk_history_cache[code] = (moved, history)
        return history

    async def _async_fetch_at(self) -> tuple[list[dict], list[dict]]:
        """Fetch + normalize DPD Austria's mydpd.at inbox.

        One ``parcel/loadList`` call carries all three directions with a
        lifecycle already embedded per parcel, so there is no enrichment
        fan-out here. ``inc`` becomes the incoming buckets; ``send`` and
        ``ret`` together become the outgoing ones, matching how the general
        backend treats sent parcels and returns.
        """
        assert self._at_session is not None
        try:
            inbox = await self._at_session.async_get_parcels()
        except DpdAuthError as err:
            _LOGGER.error("DPD Austria authentication failed: %s", err)
            raise ConfigEntryAuthFailed("DPD Austria authentication failed") from err
        except DpdApiError as err:
            _LOGGER.warning("DPD Austria endpoint unreachable: %s", err)
            raise UpdateFailed(f"DPD Austria error: {err}") from err

        for parcels in inbox.values():
            for parcel in parcels:
                AT_FIELDS.warn_unknown_fields(parcel)

        include_history = self._include_history
        incoming = [
            normalize_parcel_at(parcel, include_history=include_history)
            for parcel in inbox.get(DPD_AT_DIR_INCOMING, [])
        ]
        outgoing = [
            normalize_parcel_at(parcel, include_history=include_history)
            for direction in (DPD_AT_DIR_SENT, DPD_AT_DIR_RETURNS)
            for parcel in inbox.get(direction, [])
        ]

        incoming_active = sort_parcels_by_ts(
            [p for p in incoming if not p["delivered"]], "planned_from"
        )
        incoming_delivered = sort_parcels_by_ts(
            [p for p in incoming if p["delivered"]],
            "delivered_at",
            descending=True,
        )
        outgoing_active = sort_parcels_by_ts(
            [p for p in outgoing if not p["delivered"]], "planned_from"
        )
        outgoing_delivered = sort_parcels_by_ts(
            [p for p in outgoing if p["delivered"]],
            "delivered_at",
            descending=True,
        )
        return (
            incoming_active + incoming_delivered,
            outgoing_active + outgoing_delivered,
        )

    def _fire_change_events(self, parcels: list[dict]) -> None:
        """Fire events for newly-registered parcels and parcel transitions.

        Silent on the very first refresh — we cannot reliably know which
        parcels are "new" to the user vs. "already there before HA started".
        From the second refresh onward, every not-yet-delivered parcel that
        was not present before yields one ``dpd_parcel_registered`` event,
        every parcel whose normalised status transitions **to** ``DELIVERED``
        yields one ``dpd_parcel_delivered`` event, every other status change
        yields one ``dpd_parcel_status_changed`` event, and every parcel
        whose ``planned_from`` or ``planned_to`` changed to a non-null value
        yields one ``dpd_parcel_delivery_time_changed`` event. ``delivered``
        takes precedence over ``status_changed`` for the terminal hop, and a
        parcel first seen already-delivered fires nothing — mirroring the
        outgoing events.
        """
        if self._known_state is None:
            return

        known_times = self._known_delivery_times or {}
        device_id = self._device_id()

        for parcel in parcels:
            barcode = parcel.get("barcode")
            if not barcode:
                continue
            new_status = parcel["status"]
            if barcode not in self._known_state:
                if new_status != ParcelStatus.DELIVERED:
                    self.hass.bus.async_fire(
                        f"{DOMAIN}_parcel_registered",
                        {**parcel, "device_id": device_id},
                    )
                continue

            if self._known_state[barcode] != new_status:
                if new_status == ParcelStatus.DELIVERED:
                    self.hass.bus.async_fire(
                        f"{DOMAIN}_parcel_delivered",
                        {**parcel, "device_id": device_id},
                    )
                else:
                    self.hass.bus.async_fire(
                        f"{DOMAIN}_parcel_status_changed",
                        {
                            **parcel,
                            "device_id": device_id,
                            "old_status": self._known_state[barcode],
                            "new_status": new_status,
                        },
                    )

            old_from, old_to = known_times.get(barcode, (None, None))
            new_from = parcel.get("planned_from")
            new_to = parcel.get("planned_to")
            # Fire only when at least one of the two ends up with a real
            # (non-null) value AND that value differs from the last-known
            # one. value -> null transitions are intentionally silent —
            # they mean the carrier dropped the ETA, which is not what
            # users want to be paged about.
            from_changed = new_from is not None and new_from != old_from
            to_changed = new_to is not None and new_to != old_to
            if from_changed or to_changed:
                self.hass.bus.async_fire(
                    f"{DOMAIN}_parcel_delivery_time_changed",
                    {
                        **parcel,
                        "device_id": device_id,
                        "old_planned_from": old_from,
                        "new_planned_from": new_from,
                        "old_planned_to": old_to,
                        "new_planned_to": new_to,
                    },
                )

    def _fire_outgoing_change_events(self, parcels: list[dict]) -> None:
        """Fire status/delivered events for outgoing parcels (sent + returns).

        Silent on the very first refresh (``_known_outgoing_state is None``),
        matching ``_fire_change_events``. From the second refresh onward, every
        outgoing parcel whose normalised status transitions **to**
        ``DELIVERED`` yields one ``dpd_outgoing_parcel_delivered`` event, and
        every other status change yields one
        ``dpd_outgoing_parcel_status_changed`` event. ``delivered`` takes
        precedence over ``status_changed`` for that final transition, so the
        terminal hop fires exactly one (dedicated) event, not both. A parcel
        that is already delivered the first time it is seen never fires (its
        status did not change). There is no outgoing ``registered`` or
        ``delivery_time_changed`` event — those are intentionally out of scope.
        """
        if self._known_outgoing_state is None:
            return

        device_id = self._device_id()

        for parcel in parcels:
            barcode = parcel.get("barcode")
            if not barcode or barcode not in self._known_outgoing_state:
                continue
            old_status = self._known_outgoing_state[barcode]
            new_status = parcel["status"]
            if new_status == old_status:
                continue

            if new_status == ParcelStatus.DELIVERED:
                self.hass.bus.async_fire(
                    f"{DOMAIN}_outgoing_parcel_delivered",
                    {**parcel, "device_id": device_id},
                )
            else:
                self.hass.bus.async_fire(
                    f"{DOMAIN}_outgoing_parcel_status_changed",
                    {
                        **parcel,
                        "device_id": device_id,
                        "old_status": old_status,
                        "new_status": new_status,
                    },
                )

    async def _enrich_with_fmp(self, shipments: list[dict]) -> None:
        """In-place: add ``fmpDeliveryDateAndTime`` to shipments that expose FMP.

        Only shipments with an ``availableActions.FOLLOW_MY_PARCEL`` action
        are queried — typically those out for delivery today. Failures are
        swallowed by the API client (returns ``None``) so a broken FMP
        call never breaks the parcels poll.
        """
        assert self._client is not None
        for shipment in shipments:
            hashcode = fmp_hashcode(shipment)
            if not hashcode:
                continue
            window = await self._client.async_fmp_delivery_window(hashcode)
            if window:
                shipment["fmpDeliveryDateAndTime"] = window

    @property
    def _include_history(self) -> bool:
        """Whether the opt-in per-parcel history option is enabled."""
        return bool(
            self.config_entry.options.get(CONF_INCLUDE_HISTORY, DEFAULT_INCLUDE_HISTORY)
        )

    async def _enrich_detail_cache(
        self,
        incoming: list[dict],
        outgoing: list[dict],
    ) -> None:
        """Populate ``self._detail_cache`` for any barcode we have not seen.

        Calls the per-parcel detail endpoint once per barcode and extracts
        the fields that aren't on the list endpoint: ``receiver.name``,
        ``weight``, ``dimensions`` and — when the history option is on — the
        ``parcelEvents`` timeline. Receiver/weight/dimensions never change
        for a known parcel, so by default one call per parcel ever is enough
        and the cache lives for the integration's lifetime (it resets on HA
        restart, which then backfills active + delivered + outgoing on the
        first refresh).

        History is the exception: it **grows** on every status change, so
        when the option is on we refetch the detail for an already-cached
        barcode whenever its ``status.description`` has moved since the last
        fetch. No extra endpoint is needed — it is the same detail call.
        A parcel rerouted to or from a ParcelShop is refetched too, because
        ``receiver.name`` then means something else.
        Failures are swallowed by the API client (returns ``None``); a
        failure is cached as ``{"_failed": True}`` so we do not retry on
        every refresh, but we do retry once the parcel's status moves.
        """
        assert self._client is not None
        include_history = self._include_history
        for shipment, parcel_type in (
            *((s, "INCOMING") for s in incoming),
            *((s, "OUTGOING") for s in outgoing),
        ):
            barcode = shipment.get("parcelNumber")
            if not barcode:
                continue
            if barcode in self._detail_cache:
                cached = self._detail_cache.get(barcode) or {}
                if cached.get("_failed"):
                    # The last detail fetch failed. Don't hammer DPD on every
                    # poll, but do try again once the parcel's status moves or
                    # the failure is old — otherwise one hiccup means no
                    # receiver/weight/dimensions until an HA restart.
                    if (
                        cached.get("_status_description") == _description(shipment)
                        and dt_util.utcnow()
                        < cached.get("_failed_at", _LONG_AGO) + _DETAIL_RETRY
                    ):
                        continue
                elif cached.get(
                    "_parcel_shop", is_parcel_shop(shipment)
                ) != is_parcel_shop(shipment):
                    pass
                elif not include_history and has_known_description(shipment):
                    # Successfully fetched and history is off: the cached
                    # fields are immutable — never refetch.
                    continue
                elif cached.get("_status_description") == _description(shipment):
                    # Only refetch to refresh the timeline (or the events that
                    # stand in for a status we do not know), and only when the
                    # status has actually moved.
                    continue
            detail = await self._client.async_get_parcel_detail(
                barcode,
                shipment_bu_code=shipment.get("shipmentBUCode"),
                parcel_type=parcel_type,
            )
            if detail is None:
                known = self._detail_cache.get(barcode) or {}
                if "extra" in known:
                    known["extra"] = {
                        name: value
                        for name, value in known["extra"].items()
                        if name in _LASTING_DETAIL_EXTRA
                    }
                self._detail_cache[barcode] = {
                    **known,
                    "_failed": True,
                    "_status_description": _description(shipment),
                    "_failed_at": dt_util.utcnow(),
                }
                continue
            self._remember_detail(barcode, shipment, detail)

    def _remember_detail(self, barcode: str, shipment: dict, detail: dict) -> None:
        """Store a successful detail answer and the other parcels it names."""
        GENERAL_FIELDS.warn_unknown_fields(detail)
        events = detail.get("parcelEvents")
        needs_event = not has_known_description(shipment)
        # Not built otherwise: it reports every event code we do not know.
        history = (
            build_history(events, zone=shipment_zone(shipment))
            if self._include_history or needs_event
            else []
        )
        self._detail_cache[barcode] = {
            "receiver_name": ((detail.get("receiver") or {}).get("name")),
            "weight": positive_number(detail.get("weight")),
            "dimensions": _augment_dimensions(detail.get("dimensions")),
            "extra": GENERAL_FIELDS.build_extra(detail),
            "history": history if self._include_history else None,
            "event": newest_mapped_event(history) if needs_event else None,
            "reached_pickup": reached_pickup_point(events),
            # Remembered so we can detect a status change and refetch the
            # growing history timeline (see _enrich_detail_cache).
            "_status_description": _description(shipment),
            "_parcel_shop": is_parcel_shop(shipment),
        }
        # The detail lists every parcel of the shipment, this one included.
        if others := [
            number
            for number in detail.get("parcels") or ()
            if isinstance(number, str) and number and number != barcode
        ]:
            self._sibling_numbers[barcode] = others

    async def _async_get_siblings(self, listed: list[dict]) -> list[dict]:
        """Return the parcels of listed multi-parcel shipments the list leaves out.

        DPD's parcels list carries one entry per shipment, so each other parcel
        is fetched from the detail endpoint and shaped like a list entry. Only
        shipments whose listed parcel ``_enrich_detail_cache`` has covered are
        expanded. A sibling is refetched every poll until it reads delivered,
        then kept; a failed call keeps the last record, or leaves the sibling
        out until the next poll.
        """
        assert self._client is not None
        listed_numbers = {s.get("parcelNumber") for s in listed}
        found: list[dict] = []
        for shipment in listed:
            for number in self._sibling_numbers.get(
                shipment.get("parcelNumber") or "", []
            ):
                if number in listed_numbers:
                    continue
                listed_numbers.add(number)
                record = self._sibling_cache.get(number)
                if record is None or _description(record) != DELIVERED_DESCRIPTION:
                    detail = await self._client.async_get_parcel_detail(
                        number,
                        shipment_bu_code=shipment.get("shipmentBUCode"),
                        parcel_type="INCOMING",
                    )
                    # An answer about another parcel counts as a failed call.
                    if detail is not None and detail.get("parcelNumber") == number:
                        record = shipment_from_detail(detail)
                        # Loaded off the event loop, before it dates the events.
                        if zone := (record.get("status") or {}).get(
                            "eventDateAndTimeZoneId"
                        ):
                            await dt_util.async_get_time_zone(zone)
                        # One shipment, one sender: the list's name for it,
                        # else the one in the sibling's own detail.
                        if sender := shipment.get("senderName") or (
                            detail.get("sender") or {}
                        ).get("name"):
                            record["senderName"] = sender
                        self._sibling_cache[number] = record
                        self._remember_detail(number, record, detail)
                if record is not None:
                    found.append(dict(record))
        return found

    async def _enrich_uk_tracking_cache(self, shipments: list[dict]) -> None:
        """Populate ``self._uk_tracking_cache`` for any UK barcode not yet seen.

        Only called when the account's ``bu`` is ``DPD-UK``. One keyless call
        per barcode, ever — the resolved ``parcelCode`` (or a failed lookup)
        never changes for a given parcel, unlike the detail cache's history
        option there is nothing here that would need a refetch.
        """
        assert self._client is not None
        for shipment in shipments:
            barcode = shipment.get("parcelNumber")
            if not barcode or barcode in self._uk_tracking_cache:
                continue
            self._uk_tracking_cache[
                barcode
            ] = await self._client.async_get_uk_tracking_code(barcode)

    def _apply_delivered_filter(self, shipments: list[dict]) -> list[dict]:
        """Trim the delivered list according to the configured options."""
        return _apply_delivered_filter(shipments, self.config_entry)

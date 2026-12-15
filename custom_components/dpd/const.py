"""Constants for the DPD integration."""

from enum import StrEnum

from homeassistant.const import Platform

DOMAIN = "dpd"


class DpdAuthError(Exception):
    """Raised when DPD authentication fails.

    Defined here (not in ``api.py``) so a country module can raise it
    without an import cycle back through ``api.py``.
    """


class DpdApiError(Exception):
    """Raised when a DPD API call returns a non-success status."""

    def __init__(self, status_code: int) -> None:
        """Store the status code that triggered the error."""
        super().__init__(f"DPD API request failed with status {status_code}")
        self.status_code = status_code


class DpdParcelNotFoundError(DpdApiError):
    """Raised when DPD does not know a parcel number it was asked to add."""

    def __init__(self) -> None:
        """Report it as the HTTP 400 DPD answers an unknown number with."""
        super().__init__(400)


class DpdCaptchaError(DpdApiError):
    """Raised when DPD Germany asks for a captcha at login.

    Not a credential problem: it must never reach reauth.
    """

    def __init__(self) -> None:
        """Report it as an HTTP 200, the status the captcha page arrives with."""
        super().__init__(200)
        self.args = ("DPD asked for a captcha at login",)


class ParcelStatus(StrEnum):
    """Carrier-agnostic parcel status.

    Maps the carrier-specific raw status strings into a small set of
    canonical values shared across the suite and the parcel
    aggregator. Listed in roughly the order a parcel moves through.
    """

    REGISTERED = (
        "registered"  # Sender announced the parcel; carrier has not handed-over yet
    )
    IN_TRANSIT = "in_transit"  # In the carrier's network, somewhere between sender and delivery point
    OUT_FOR_DELIVERY = "out_for_delivery"  # On a delivery vehicle today
    AT_PICKUP_POINT = "at_pickup_point"  # Arrived at the chosen pickup point
    DELIVERED = "delivered"  # Handed over (mailbox, recipient, neighbour, picked up)
    RETURNING = "returning"  # Failed delivery, going back to sender
    PROBLEM = "problem"  # Carrier reports an exception, intervention, or other issue
    UNKNOWN = "unknown"  # Raw status we have not mapped yet — logged at info level


PLATFORMS: list[Platform] = [Platform.BUTTON, Platform.CALENDAR, Platform.SENSOR]

# Every optional key the parcel contract defines. CAPABILITIES below must be a
# subset of this — it exists so a typo in CAPABILITIES fails a test instead of
# silently dropping this carrier off a table on the docs site.
KNOWN_CAPABILITIES = frozenset(
    {
        "weight",
        "dimensions",
        "delivery_window",
        "pickup_point",
        "url",
        "history",
        "contents",
    }
)

# Which optional contract fields each of this carrier's backends actually
# populates — feeds the comparison table on the docs site, one row per
# backend. Keyed the same as COUNTRY_OPTIONS' labels; order here is display
# order. Keep each value in lockstep with its own normalize function:
#   Other   — the shared myDPD backend (countries/general/__init__.py's
#             normalize_parcel). Its per-parcel detail call fills weight,
#             dimensions, the FMP delivery window, opt-in history and a
#             ParcelShop pickup point name, plus a real tracking-page url.
#   Germany — countries/de/__init__.py's normalize_parcel_de. The account's
#             parcel list carries weight, a tracking-page url and the five
#             daily milestones (history). No dimensions. delivery_window (the
#             day of the out-for-delivery milestone) and pickup_point are
#             implemented but unseen, so both sit in
#             PENDING_CAPABILITIES_BY_VARIANT below.
#   Austria — countries/at/__init__.py's normalize_parcel_at. The mydpd.at
#             inbox carries no weight or dimensions at all, and like DE has
#             no per-parcel tracking page, so no url either. Opt-in history
#             is confirmed on a real parcel; delivery_window (from
#             lifecycle.predict) and pickup_point (from a "shop" history
#             entry) are implemented but unseen, so they sit in
#             PENDING_CAPABILITIES_BY_VARIANT below.
CAPABILITIES_BY_VARIANT = {
    "Germany": frozenset({"weight", "url", "history"}),
    "Poland": frozenset({"delivery_window", "history"}),
    "Austria": frozenset({"history"}),
    "United Kingdom (app)": frozenset({"url", "weight"}),
    "Other": frozenset(
        {"weight", "dimensions", "delivery_window", "pickup_point", "url", "history"}
    ),
}

# Fields not confirmed yet — the docs site shows them as "awaiting data".
# Move a field into the declaration above once a real parcel shows it.
PENDING_CAPABILITIES_BY_VARIANT = {
    "Germany": frozenset({"delivery_window", "pickup_point"}),
    "Poland": frozenset({"pickup_point"}),
    # Implemented but unseen on a real Austrian parcel: the window is only
    # populated at the out-for-delivery stage, and the pickup point comes
    # from a ParcelShop scan. Move them above once a parcel shows either.
    "Austria": frozenset({"delivery_window", "pickup_point"}),
    # Delivered parcels confirm the status, delivery time, weight and url. The
    # timeline has not been read yet, an active parcel has not been seen, and no
    # name for a pickup point is known.
    "United Kingdom (app)": frozenset({"history", "delivery_window", "pickup_point"}),
}

KEYCLOAK_TOKEN_URL = (
    "https://login.dpdgroup.com/auth/realms/login/protocol/openid-connect/token"
)
KEYCLOAK_CLIENT_ID = "MOBILE-APP-PROD"

DPD_BASE_URL = "https://www.dpdgroup.com/concept/webservice"
DPD_GUEST_TOKEN_URL = f"{DPD_BASE_URL}/oauth/token"
DPD_CONSIGNEE_SSO_URL = f"{DPD_BASE_URL}/users/login/consignee-sso"
DPD_PARCELS_URL = f"{DPD_BASE_URL}/v7/parcels"
# Per-parcel detail endpoint. Carries the recipient block (`receiver.name`)
# plus weight/dimensions/currentPosition/parcelHistory, none of which appear
# in the list endpoint. Used to populate the canonical `receiver` field on
# the parcel shape — cached per barcode so we only call it once per parcel.
DPD_PARCEL_DETAIL_URL = f"{DPD_BASE_URL}/v10/parcels/details"

# Follow My Parcel — DPD's same-day delivery-window sub-API. Per-parcel
# auth flow: take the hashcode from
# ``availableActions.FOLLOW_MY_PARCEL[0].hashcode`` on the shipment,
# exchange it for an FMP access token at the authenticate endpoint, then
# fetch the shipment detail to read ``deliveryDateAndTime.timeRange``
# (``from`` / ``to``).
DPD_FMP_AUTHENTICATE_URL = f"{DPD_BASE_URL}/fmp/authenticate"
DPD_FMP_SHIPMENT_URL = f"{DPD_BASE_URL}/v3/fmp/shipment"

# DPD UK's own public web tracker (track.dpd.co.uk) — an entirely separate,
# keyless host from the myDPD backend above. Confirmed live (2026-08-17,
# static read of the tracker's own React bundle + a live capture): GET
# /v1/reference with a bare parcelNumber (no auth, and the postcode param is
# not actually checked at this step) returns a ``data[0].parcelCode`` in the
# shape ``<14-digit-number>*<sequence>`` — the sequence is DPD-assigned, not
# a postcode transform. That code is what ``track.dpd.co.uk/parcels/<code>``
# expects. See DpdApiClient.async_get_uk_tracking_code.
DPD_UK_REFERENCE_URL = "https://apis.track.dpd.co.uk/v1/reference"
DPD_UK_TRACKING_URL = "https://track.dpd.co.uk/parcels"

# myDPD Mobile App client credentials (base64 of "<client_id>:<client_secret>"),
# fetched from DPD's Firebase Remote Config and hardcoded in the mobile app.
DPD_BASIC_TOKEN = "bXlEUEQgTW9iaWxlIEFwcDpaMVdzeTQ4RGpseWcweDdVWjhvWTlYdmZIT2xIbW4yTmpJdnYycmpVVjY3N1hDOGhiTGlkNHY2OWpCQzlvZnpU"

USER_AGENT = "okhttp/4.12.0"

CONF_BU = "bu"
CONF_CONTENTS = "contents"

BUSINESS_UNITS = [
    {"value": "DPD-NL", "label": "Netherlands"},
    {"value": "DPD-AR", "label": "Argentina"},
    {"value": "DPD-BE", "label": "Belgium"},
    {"value": "DPD-HR", "label": "Croatia"},
    {"value": "DPD-CZ", "label": "Czech Republic"},
    {"value": "DPD-EE", "label": "Estonia"},
    {"value": "DPD-FR", "label": "France"},
    {"value": "DPD-HU", "label": "Hungary"},
    {"value": "BRT", "label": "Italy"},
    {"value": "DPD-LV", "label": "Latvia"},
    {"value": "DPD-LT", "label": "Lithuania"},
    {"value": "DPD-LU", "label": "Luxembourg"},
    {"value": "CHR-PT", "label": "Portugal"},
    {"value": "DPD-SK", "label": "Slovakia"},
    {"value": "DPD-SI", "label": "Slovenia"},
    {"value": "DPD-CH", "label": "Switzerland"},
    {"value": "DPD-UK", "label": "United Kingdom (Business)"},
]

DEFAULT_BU = "DPD-NL"

# The config-flow's single country/BU dropdown — BUSINESS_UNITS plus DPD
# Germany's separate account stack, so the user picks a destination country
# once and never has to answer "which backend" as its own question. Kept
# apart from BUSINESS_UNITS itself: that constant is also used to build
# general-backend requests (bu query values sent to myDPD/Keycloak), and
# "DPD-DE" must never flow into that path.
COUNTRY_OPTIONS = [
    *BUSINESS_UNITS,
    {"value": "DPD-DE", "label": "Germany"},
    {"value": "DPD-PL", "label": "Poland"},
    {"value": "DPD-AT", "label": "Austria"},
    {"value": "DPD-UK-APP", "label": "United Kingdom (MyDPD)"},
]

# Poland uses a separate public OAuth client and receiver-inbox API. It is
# deliberately not a business unit: no DPD-PL value may reach the shared
# myDPD backend.
DPD_PL_SSO_URL = "https://dpdsso.dpd.com.pl"
DPD_PL_API_URL = "https://mobapp.dpd.com.pl"
DPD_PL_CLIENT_ID = "DPDClientMDU"
DPD_PL_REDIRECT_URI = "https://dpdsso.dpd.com.pl/landing-page?messageType=activeAccount"
# DPD Austria — a separate stack from both the shared myDPD backend and
# Germany's. countries/at/session.py is the only module that sends these.
DPD_AT_BASE_URL = "https://www.mydpd.at"
DPD_AT_API_URL = f"{DPD_AT_BASE_URL}/jws.php"
# Austria's own app is a WebView around this same site, so this is what the
# portal is reached with.
# suite: allow browser user-agent (the Austrian portal is a WebView around the website)
DPD_AT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
# DPD UK's consumer-app account backend — a Firebase magic-link sign-in in
# front of DPD's own REST host. Separate from the shared myDPD backend the
# "DPD-UK" business unit rides on. countries/uk/session.py is the only module
# that sends these. The Firebase Web API key is a public client identifier.
CONF_DEVICE_ID = "device_id"
CONF_MAGIC_LINK = "magic_link"
DPD_UK_API_HOST = "https://apis.consumers.dpdgroup.co.uk"
DPD_UK_AUTH_PREFIX = "/v1"
DPD_UK_DATA_PREFIX = "/v1.5"
# App sign-in key (the e-mailed link from the DPD UK app).
DPD_UK_FIREBASE_API_KEY = "AIzaSyBFukCDTDWvqk2Sy8d6A9Bj1y64TELNoYg"
# Website sign-in key (login.dpd.co.uk links). The entry remembers which door
# it came through because only the app's route needs the claims upgrade.
DPD_UK_WEB_FIREBASE_API_KEY = "AIzaSyBQ9Rp5RD4mlG3tsCMyxz3xtoGsQIE1kO0"
DPD_UK_LOGIN_HOST = "https://apis.login.dpd.co.uk"
CONF_UK_LINK_SOURCE = "uk_link_source"
UK_SOURCE_APP = "app"
UK_SOURCE_WEB = "web"
DPD_UK_FIREBASE_SIGN_IN_URL = (
    "https://identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken"
)
DPD_UK_FIREBASE_TOKEN_URL = "https://securetoken.googleapis.com/v1/token"
DPD_UK_ANDROID_PACKAGE = "com.dpd.yourdpd"

DPD_AT_DIR_INCOMING = "inc"
DPD_AT_DIR_SENT = "send"
DPD_AT_DIR_RETURNS = "ret"

CONF_PHONE = "phone"
CONF_SMS_CODE = "sms_code"
CONF_REFRESH_TOKEN = "refresh_token"

# ``DPD-UK`` has no real business-unit code of its own on the shared myDPD
# backend (confirmed absent from the myDPD app's own BU list) — but a UK
# account was confirmed (2026-08-17, github.com/ha-parcel-integrations/.github/
# discussions/14) to log in and list its own parcels through the plain
# DPD-NL flow. `bu` sent to Keycloak/consignee-sso/parcels/detail is
# remapped through this table before use; `DpdApiClient.bu` (config,
# unique_id, tracking-url derivation) keeps the configured value.
BU_API_OVERRIDES = {
    "DPD-UK": "DPD-NL",
}

# Country segment of the tracking URL is normally derived from the BU
# (``DPD-DE`` -> ``de``, see `_tracking_url`), but a few acquired brands
# on the shared myDPD backend don't follow the `DPD-<CC>` shape.
# ``DPD-UK`` -> ``nl`` is the deliberate fallback used only when the live
# UK tracking-code lookup (DPD_UK_REFERENCE_URL, see parcels.py/coordinator.py)
# fails or hasn't resolved yet for a barcode — not a placeholder. Confirmed
# (2026-08-17) reachable and shows the account's own parcels even though it's
# the NL-branded page.
BU_COUNTRY_OVERRIDES = {
    "CHR-PT": "pt",
    "DPD-UK": "nl",
}

# BUs whose tracking page isn't dpdgroup.com/<country>/mydpd/my-parcels/search
# at all — confirmed for Italy: BRT keeps its own domain and path entirely
# (mybrt.it/it/mybrt/my-parcels/incoming), not just a different brand segment
# under dpdgroup.com (that guess 404s).
BU_TRACKING_URL_OVERRIDES = {
    "BRT": "https://www.mybrt.it/it/mybrt/my-parcels/incoming?parcelNumber={parcel_number}",
}

# Pre-filled "add my country" GitHub issue, linked from the setup form so
# users can request another DPD business unit. Passed as a description
# placeholder (translation strings may not contain raw URLs).
NEW_COUNTRY_ISSUE_URL = (
    "https://github.com/ha-parcel-integrations/ha-dpd/issues/new"
    "?title=Add%20country%3A%20%3Cyour%20country%3E&labels=enhancement"
)

# Known DPD `status.description` strings, in roughly the order a parcel
# moves through. The numeric `status.status` follows the same 0 → 5
# progression in samples we have seen.
#
# These constants are descriptive — the only filter we apply today is
# "delivered vs everything-else" (using `DELIVERED_DESCRIPTION`). The
# 2.0.0 normalization layer will map each value onto the canonical
# `ParcelStatus` enum used by the other carriers.
STATUS_ORDER_CREATED = "ORDER_CREATED"  # 0 — label printed; not yet collected
STATUS_PARCEL_HANDED = "PARCEL_HANDED"  # 1 — handed to DPD by the sender
STATUS_IN_TRANSIT = "IN_TRANSIT"  # 2 — in DPD's network
STATUS_AT_DELIVERY_CENTER = (
    "AT_DELIVERY_CENTER"  # 3 — at the regional sorting hub the morning of delivery
)
STATUS_PARCEL_OUT_FOR_DELIVERY = (
    "PARCEL_OUT_FOR_DELIVERY"  # 4 — on the delivery vehicle today
)
STATUS_DELIVERED = "DELIVERED"  # 5 — terminal

# Additional status.description values used by the myDPD consumer app's own
# `parcel_status` taxonomy (confirmed from the myDPD Android app, 3.78.26).
# We never saw these in sample data (no parcelshop / return / failed-attempt
# parcel was on the account), but they are first-class consumer statuses.
STATUS_AVAILABLE_FOR_COLLECTION = (
    "AVAILABLE_FOR_COLLECTION"  # ready to collect at a ParcelShop
)
STATUS_RETURN_TO_SENDER = "RETURN_TO_SENDER"  # going back to the sender
STATUS_UNSUCCESSFUL_DELIVERY = (
    "UNSUCCESSFUL_DELIVERY_ATTEMPT"  # missed attempt; will be retried
)

# Terminal status — every other status.description is treated as "active".
DELIVERED_DESCRIPTION = STATUS_DELIVERED

# All description values the integration recognises. Anything outside this
# set is still treated as "active" (so we never accidentally swallow a
# parcel) and surfaced via a one-shot warning so we can grow the list.
KNOWN_DESCRIPTIONS: frozenset[str] = frozenset(
    {
        STATUS_ORDER_CREATED,
        STATUS_PARCEL_HANDED,
        STATUS_IN_TRANSIT,
        STATUS_AT_DELIVERY_CENTER,
        STATUS_PARCEL_OUT_FOR_DELIVERY,
        STATUS_DELIVERED,
        STATUS_AVAILABLE_FOR_COLLECTION,
        STATUS_RETURN_TO_SENDER,
        STATUS_UNSUCCESSFUL_DELIVERY,
    }
)

CONF_DELIVERED_FILTER_TYPE = "delivered_filter_type"
CONF_DELIVERED_FILTER_AMOUNT = "delivered_filter_amount"
DEFAULT_DELIVERED_FILTER_TYPE = "days"
DEFAULT_DELIVERED_FILTER_AMOUNT = 7

# Dynamic, status-driven polling — unconditional, no user-facing interval
# option. Account-based model: applies to all three transports (general/BU,
# DPD Germany's web account and DPD Poland's OAuth backend), which share the
# single recompute point past the coordinator's dispatch branch.
#
# Quiet window: no polling between these local hours except the two anchors
# below, for overnight / end-of-day catch-up.
QUIET_WINDOW_START_HOUR = 0
QUIET_WINDOW_END_HOUR = 6

# Cadence while polling is active (minutes). Hot = at least one active
# incoming or outgoing parcel is out_for_delivery within HOT_LOOKAHEAD_HOURS
# of its planned_from (or has no planned_from at all); mid = anything else
# still in flight, or nothing tracked at all. This is an account-based
# coordinator (Section 2.2), so it never fully stops —
# the mid-tier poll is also how a new shipment gets discovered, since a
# single account call is the only way to see one that appeared without going
# through this integration.
HOT_INTERVAL_MINUTES = 15
MID_INTERVAL_MINUTES = 45
# After one transient failure: how soon to try again while the last data stays.
RETRY_INTERVAL_MINUTES = 5
HOT_LOOKAHEAD_HOURS = 1

# Small, stable per-install offset added to every computed interval so
# different installs don't all hit an anchor or tier boundary at the same
# second. Deterministic (hash of the config entry id), not random.
STAGGER_MINUTES = 7

CONF_INCLUDE_HISTORY = "include_history"
DEFAULT_INCLUDE_HISTORY = False
# Cap each parcel's history to the most recent N events so the attribute
# stays well under HA's ~16 KB state-attribute limit.
HISTORY_MAX_EVENTS = 20

# Country selection — DPD Germany is a separate backend from the
# myDPD/dpdgroup.com one BUSINESS_UNITS configures. "general" is the shared
# backend serving NL plus the 14 other business units; DE has none.
CONF_COUNTRY = "country"
COUNTRY_GENERAL = "general"
COUNTRY_DE = "de"
COUNTRY_PL = "pl"
COUNTRY_AT = "at"
COUNTRY_UK = "uk"
DEFAULT_COUNTRY = COUNTRY_GENERAL

# Older German entries stored a device id here. It is no longer read; the
# entry migration drops it, and diagnostics still redact it until then.
CONF_DE_HARDWARE_ID = "de_hardware_id"

# DPD Germany — the myDPD web account. countries/de/session.py is the only
# module that sends these on the wire.
DPD_DE_LOGIN_URL = "https://www.dpd.com/de/de/mydpd-anmelden-und-registrieren/?lng=DEU"
DPD_DE_PORTAL_HOME_URL = "https://portal.dpd.de/home_pn.aspx"
DPD_DE_INBOX_URL = "https://my.dpd.de/myParcel.aspx"
DPD_DE_TRACKING_URL = "https://my.dpd.de/redirect.aspx?action=12&parcelno={barcode}"
# suite: allow browser user-agent (my.dpd.de resets connections from a non-browser user-agent)
DPD_DE_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
)

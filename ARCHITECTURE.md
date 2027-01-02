# Architecture

How `ha-dpd` is built and why it is built that way. `AGENTS.md` is the short
list of things not to get wrong; this file is the reasoning and the evidence
trail behind it. API mechanics — endpoints, parameters, status vocabularies —
live in the private `carrier-research/dpd/` and are never copied here.

DPD is the largest integration in the suite because it is not one backend but
four: a shared myDPD/Keycloak stack serving the Netherlands and 15 more
business units, the myDPD web account for Germany, a separate OAuth
stack for Poland, and the `mydpd.at` portal API for Austria.

## Project layout

```
custom_components/dpd/
├── __init__.py          setup, transport construction, first refresh
├── api.py               general transport: myDPD/Keycloak HTTP client
├── const.py             domain, BUSINESS_UNITS, overrides, ParcelStatus, CAPABILITIES_BY_VARIANT
├── coordinator.py       fetch dispatch, caches, filtering, event firing
├── parcels.py           shared pure helpers (filters, sort) — no I/O, no HA objects
├── raw_usage.py         temporary repair issue for automations that read raw
├── config_flow.py       user/reauth/options flows, BU + country routing
├── sensor.py            summary, per-parcel, ParcelShop and diagnostic sensors
├── button.py            refresh button
├── calendar.py          read-only deliveries calendar over incoming_active
├── device.py            device registry helpers
├── device_trigger.py    device automation triggers
├── diagnostics.py       redacted diagnostics incl. the "polling" block
└── countries/
    ├── extra_common.py  the shared half of the extra field lists (each package has its extra_fields.py)
    ├── general/         status map + normalize_parcel for the myDPD path
    ├── de/              Germany: web-account session + page reader + status derivation + normalize
    ├── pl/              Poland: OAuth session + status derivation + normalize
    ├── at/              Austria: portal JWT session + stage derivation + normalize
    └── uk/              UK MyDPD app: Firebase magic-link session + normalize
```

Each `countries/` package owns a `normalize_parcel*` and a status mapper.
`parcels.py` keeps only what they all share, and stays free of I/O and HA
objects so it is unit-testable without Home Assistant.

## Transports and dispatch

There is **one dispatch point**, in `DpdCoordinator._async_update_data`:

```
if self._de_session is not None:     ->  _async_fetch_de()
elif self._pl_session is not None:   ->  _async_fetch_pl()
elif self._at_session is not None:   ->  _async_fetch_at()
elif self._uk_session is not None:   ->  _async_fetch_uk()
else:                                ->  the general/BU path via DpdApiClient
```

`__init__.py` decides which of the four to construct from `CONF_COUNTRY`
(`COUNTRY_DE`, `COUNTRY_PL`, else the general path) and
passes exactly one. Everything past that dispatch — sorting, delivered
filtering, event firing, the dynamic-polling recompute, entity population — is
shared. A country transport therefore never touches `api.py` or the general
fetch path, and adding one does not change the shared code.

| Transport | Session/client | Protocol | Status mapper | Normalizer |
|---|---|---|---|---|
| General (NL + BUs, UK) | `DpdApiClient` (`api.py`) | Keycloak + JSON REST | `_DESCRIPTION_MAP` | `normalize_parcel` |
| Germany | `DpdDeSession` (`countries/de/session.py`) | myDPD web account, cookie session | `map_parcel_status_de` | `normalize_parcel_de` |
| Poland | `DpdPlSession` (`countries/pl/session.py`) | public-client OAuth + JSON | `map_parcel_status_pl` | `normalize_parcel_pl` |
| Austria | `DpdAtSession` (`countries/at/session.py`) | portal JSON-RPC + Bearer JWT | `map_parcel_status_at` | `normalize_parcel_at` |
| UK MyDPD app | `DpdUkSession` (`countries/uk/session.py`) | Firebase magic link + Bearer id token + `dpdSession` header | `parcelStatusType` + flags, sentence and bucket as fallback | `normalize_parcel_uk` |

## Key design decisions

### Business units share one backend — with three exceptions

`BUSINESS_UNITS` in `const.py` holds 17 entries. NL plus 14 more (`DPD-AR`,
`DPD-BE`, `DPD-HR`, `DPD-CZ`, `DPD-EE`, `DPD-FR`, `DPD-HU`, `BRT`, `DPD-LV`,
`DPD-LT`, `DPD-LU`, `CHR-PT`, `DPD-SK`, `DPD-SI`) were confirmed (2026-08-13)
to share NL's account backend and auth by **two independent lines of
evidence** — the myDPD web preferences dropdown *and* the shared myDPD Android
app's own embedded BU list. A non-NL `v7/parcels` list/detail payload shape is still
**unconfirmed by a live capture**; treat any field mismatch as expected until
one arrives. `KNOWN_DESCRIPTIONS`' one-shot `UNKNOWN` + `WARNING` fallback is
the safety net for that, not new code to write.

`DPD-CH` (16th) was confirmed 2026-08-17 against the maintainer's own real,
separately-registered mydpd.ch account: it logs in and lists parcels through
the same shared backend as NL/UK, not the possibly-separate dedicated Swiss app
that earlier left it deliberately out. **Switzerland shares NL's infra;
Germany runs its own stack — do not conflate the two when reasoning about a
future country.** `DPD-CH` is a plain `DPD-<CC>` code, so it needs no override
entry (`ch` falls out of the default derivation, matching the mobileSlider
asset URL under `dpdgroup.com/ch/mydpd/`). Same live-capture caveat as the 14.

**`DPD-DE` is not in `BUSINESS_UNITS` — it runs its own build.** DE briefly
shipped in 2.8.0 as a blind pre-release, then was confirmed (2026-08-11, live
probe) to run on a wholly separate stack with no shared Keycloak realm — so it
cannot work through `api.py` at any BU value. Today it is the user's own
myDPD web account (`dpd.com` login, `portal.dpd.de`, `my.dpd.de`). The BU dropdown still carries a `DPD-DE` *option value*
(`_DE_BU_VALUE` in `config_flow.py`) purely to route the same form into the
separate path; it is never added to `BUSINESS_UNITS` or sent to `api.py`.

### DPD-UK rides on DPD-NL under the hood

`DPD-UK` is the 17th entry but is **not a real business-unit code**.
The UK *mobile app* is its own Firebase stack, separate from myDPD/Keycloak.
But [`.github` discussion #14](https://github.com/ha-parcel-integrations/.github/discussions/14)
(2026-08-16/17) confirmed live that a UK account
logs in and lists its own parcels through the plain NL *web* myDPD flow (it
needed a password reset first, the account being SSO-only with no password).
The UK-GB/DPD-UK business unit itself exists nowhere on the shared backend —
absent from both the preferences dropdown and the myDPD app's own BU list.

So **`BU_API_OVERRIDES` remaps `DPD-UK` → `DPD-NL` for every wire call**
(Keycloak, consignee-sso, parcels, detail) in `api.py`, via a `self._request_bu`
distinct from `self._bu`. `client.bu` keeps the configured `DPD-UK` for
`unique_id` and the tracking-URL fallback.

### DPD-UK's tracking URL is resolved live, not derived

DPD UK's real self-service tracker, `track.dpd.co.uk`, lives on a *third*
separate host again (`apis.track.dpd.co.uk`) from both myDPD and the app — but
its `GET /v1/reference?referenceNumber=<parcelNumber>&postcode=&origin=PRTK`
is **keyless**: confirmed live (2026-08-17) with no session cookie and an
empty/wrong postcode, all returning the same result — the postcode is not
checked at that step at all. It returns a DPD-assigned `data[0].parcelCode`
(`<14-digit-number>*<sequence>`, the sequence *not* a postcode formula) that
`track.dpd.co.uk/parcels/<parcelCode>` expects. Only the *next* step, `/login`,
needs reCAPTCHA — `ha-dpd` never calls it.

`DpdApiClient.async_get_uk_tracking_code` makes that one call;
`DpdCoordinator._enrich_uk_tracking_cache` caches the result per barcode for
the integration's lifetime (mirrors `_detail_cache`: never refetched, and a
failure is not retried either — the code cannot change once assigned).
`normalize_parcel(..., uk_tracking_code=...)` uses it when present.
`BU_COUNTRY_OVERRIDES["DPD-UK"] = "nl"` is the fallback for a barcode that
has not resolved yet or failed, not the primary link.

### Country and tracking-URL overrides

`_tracking_url` derives its country segment from the account's `bu` (`DPD-DE`
→ `/de/`) rather than hardcoding `/nl/`. **`BU_COUNTRY_OVERRIDES`** handles the
BU whose code does not map to its country the obvious way (`CHR-PT` → `pt`).
The same applies to `api.py`'s parcel-detail `businessUnit` param, which was
previously double chevron-prefixed as `DPD-DPD-NL` — unnoticed because
detail-call failures are swallowed.

**`BU_TRACKING_URL_OVERRIDES`** handles BUs whose tracking page is not
`dpdgroup.com/<country>/mydpd/...` at all — confirmed 2026-08-13 by a live link
check for `BRT` (Italy): the acquired BRT brand lives entirely on `mybrt.it`,
and `dpdgroup.com/it/mybrt/...` 404s, so this needed a full URL override, not a
brand-segment tweak. Check any newly-added acquired-brand BU (anything that is
not a plain `DPD-<CC>` code) against a real tracking link before assuming the
default template works.

### BU selector values are lower-case on purpose

The selector's option values are lower-case (`dpd-nl`, not `DPD-NL`) because
they double as translation keys and hassfest requires `[a-z0-9-_]+` with no
upper-case.
`async_step_user` immediately `.upper()`s the submitted value before use or
storage; the stored and internal `bu` value everywhere else (API calls,
`unique_id`, `entry.data`) stays upper-case. **Do not "simplify" this to a
single shared case** — the upper-case form is what DPD's API expects.

Every supported country's language has its own `translations/<lang>.json`,
including a translated `selector.bu.options` block for the dropdown itself —
not an English/Dutch/German UI with translated labels tacked onto foreign BUs.
The user step's `description` links a pre-filled "Add country" issue for
anything beyond the supported list.

### Germany: the myDPD web account

`countries/de/session.py` owns the session, `countries/de/page.py` reads the
pages, `countries/de/__init__.py` owns status derivation and
`normalize_parcel_de`.

The account spans three hosts and lives on cookies, so each entry gets a
`ClientSession` with its own `CookieJar` (`async_create_clientsession`, closed
with the entry); the shared HA session is never used. The jar is in memory, so
a restart costs one login.

**A silent failure to know about:** reaching the parcel host without the hop
from the portal dashboard renders an empty inbox, not a login page. Signed in
is therefore decided by one marker control (a constant in `page.py`), never by
the row count. On the portal, signed in means the portal host *and* the hop
control; a signed-out portal lands on the public login page, which is a clean
signed-out answer, not an error.

**Log in as rarely as possible.** Each poll repeats the hop with the existing
cookies, and logs in (at most once, under a lock) only after a *clean*
signed-out answer. It never reopens the parcel list on its own, and each hop
first drops the parcel host's cookies (the portal's stay, so it costs no login):
with those cookies kept, a parcel's status still froze until the entry was
reloaded, even though every poll hopped (#44, #51). An HTTP error, an error page or a changed layout
in the hop fails the poll with no login, since a login cannot fix them and repeated
logins may be what switches the captcha on. A login after which the list still
does not open fails the poll and blocks further logins for an hour.

**The captcha is server-toggled.** It raises `DpdCaptchaError` (a
`DpdApiError`): not-ready at setup, a failed update on a poll, the `captcha`
error in the config flow, never reauth. Polls back off full logins six hours
while the hop keeps running; the back-offs are module-level, keyed by
e-mail, because a reload builds a new session object. Setup honours them too,
so Home Assistant's automatic retries never log in; only the config flow (add
or reauthenticate) makes a real attempt, and a successful login clears them.

**Only a confirmed credential rejection reaches reauth.** DPD renders the
rejection in the login form's own username field rather than a message
element, so `login_rejected()` reads that field's value and treats anything
other than the echoed address as the message; a re-rendered form without one
stays "cannot connect".

DPD can reject correct credentials for a while (#56), so one rejection of the
stored login proves nothing. Setup and polls raise `DpdApiError` instead (not
ready, or a failed update) and wait ten minutes before the next login. Only
after three rejections, the first at least two hours ago, does it become a
`DpdAuthError` and so reauth. The count is module-level like the back-offs,
starts over when Home Assistant restarts, and any accepted login clears it. The
config flow is exempt: credentials the user just typed are rejected at once.

**Postbacks chain on the previous response's form state** and never run
concurrently. A poll reads the Empfang tab, then Versand and Retoure only when
their counters are non-zero; per row it fetches the milestone panel unless the
row is unchanged since the last poll (cached per tab and barcode). A failed or
mismatched panel gives a row-only parcel, never a failed poll. A panel that
carries none of the five milestones is a different panel, not a page DPD broke:
the parcel keeps the status its row sentence and icon give it. The Versand
panel never carries them, so only another tab's is reported, once per tab.

**The recipient-postcode check is never submitted and no address data is
read**; sender and recipient stay `None`. `async_add_parcel` uses the same
signed-in parcel list under `self._lock` to look up a parcel by number and
skips the postcode check by continuing without a postcode, raising
`DpdParcelNotFoundError` when DPD reports the number is unknown.

**Status** (`map_parcel_status_de`), first match wins: return wording →
`returning` (a return delivered back to the sender must not read as a
delivery); pickup wording while not delivered; the furthest dated milestone;
problem wording; an observed-values icon table; the newest mappable history
entry; `unknown` plus a one-shot WARNING. Milestone days carry no year: they
are past events, placed in the current Europe/Berlin year or the previous one
if that would be more than a week ahead. A day earlier than the milestone before
moves to the next year only when that is not in the future; otherwise it is a
milestone DPD dated out of order (a second attempt), and keeps its year. There is no time of day on this surface, so the out-for-delivery window
is the whole day: the CarLoad milestone's day, or, when that milestone carries
no day, the day the list sentence names (`In Zustellung - 07.12.2026`).

**History** is the dated milestones, sorted by date, gated by the history option;
on a return every entry reads `returning`.

**No BU, no FMP, no UK-style tracking lookup.** `async_get_all_parcels_de` does
all enrichment before `_async_fetch_de` sees the parcels, so DE's coordinator
path filters an already-normalized list (`_apply_delivered_filter_canonical`).
Older entries stored a device id; `async_migrate_entry` drops it (minor
version 2) and the e-mail, password and `unique_id` are untouched, so no one is
asked to sign in again.

### Poland: a separate OAuth transport

`countries/pl/session.py` owns a public-client OAuth session against
`dpdsso.dpd.com.pl`: phone plus SMS enrolment via `async_send_sms` /
`async_register`, no client secret (a bogus code returns `invalid_grant`). The
returned refresh token is persisted on the config entry and rotated via
`token_updater` whenever a refresh response includes a new one.
`countries/pl/__init__.py` owns `map_parcel_status_pl` (derivation-first, no
closed vocabulary confirmed) and `normalize_parcel_pl`.

`_async_fetch_pl` fetches the receiver inbox in one call, then enriches only
the *active* parcels with a per-parcel detail call, bounded to 3 concurrent; a
failed detail fetch falls back to the list-only record rather than dropping the
parcel. Delivered and returned parcels are never detail-fetched.

**Unlike DE and general, PL has no outgoing shipments** — the surface is a
read-only receiver inbox, so `_async_fetch_pl` always returns an empty outgoing
list.

**An unmapped status falls back to the newest dated event that maps**, whether or
not the history option is on. A detail answer never empties a field the list
filled (`merge_detail`). An inbox answer without a parcel list is a failed poll,
not an empty inbox; only an empty answer or a `null` list counts as empty.

**PL is not capture-confirmed.** The status vocabulary and payload shapes have
not been checked against a parcel of our own. Treat them as provisional until
then. The pickup-point, substitute-point and
locker statuses are mapped from their names in DPD's own app and have not been
seen on a parcel. `HARD_RESERVED` and `COMPARTMENT_*` are the sender's locker
booking, so they are `registered` and never count as a pickup;
`REDIRECTED_PACKAGE_INVALID` is left unmapped on purpose, its meaning is unclear.

### Austria: a separate portal transport, and the only derived status scale

`countries/at/session.py` owns a session against Austria's consumer portal,
authenticated by a bearer token from the user's own email/password login. It is
unlike the other transports in several ways:

- **No credential of any kind ships with the integration.** Austria's Android
  app is a WebView wrapper around the same website and contains no API, so
  there is no shared secret and no request signing.
- **There is no token-refresh route.** An expired JWT is recovered by logging
  in again, exactly once per call; a second rejection is a real credential
  problem and goes to reauth. The entry persists the credentials, never the
  JWT.
- **A rejection can arrive with a success status code**, so the body decides
  the outcome. Only a real credential rejection may reach reauth: the host's
  bot protection answers with its own status code, and treating that as an
  auth failure would send a user with working credentials into reauth.
- **The success flag does not sit at a fixed depth**, so `_unwrap` descends
  when it has to. Reading it at one depth makes login succeed while every poll
  fails — the live bug of 2026-10-10.
- **The session token rotates per response**, so `_unwrap` owns it rather than
  the login path. Holding the login token would expire the session. It stays in
  memory; the entry persists credentials.

- **The portal keeps a session cookie too**, so each entry gets its own
  `CookieJar`: in the shared HA session, two accounts would share one cookie.
  The config flow validates on a jar of its own for the same reason.

**An inbox DPD did not really send is a failed poll, never an empty account.**
Only an empty answer counts as empty. An answer with none of the known
directions, or an error page, raises `DpdApiError`; a single missing direction
is only logged, once.

**One call fills all four buckets.** The inbox call returns parcels keyed by
direction, with a lifecycle already embedded per parcel: incoming fills the
incoming buckets, sent and returns the outgoing ones. So unlike Poland there
is no empty outgoing list, and no per-parcel enrichment fan-out.

**Status comes from two vocabularies, and the stable one wins.** Each history
entry carries a language-independent status identifier beside the numeric
stage, so `map_parcel_status_at` prefers it. A history entry whose identifier
does not map has status `None`; for the parcel itself the stage then speaks, and
only when that is unknown too, the newest entry that does map.
The stage is monotonic over a small closed range: the portal renders it as a
five-dot progress bar at `assets/icons/status_<state>.svg`, and that asset
exists for 0-5 only. A lookup table keyed on six integers would discard the
two facts a stage cannot express, so `map_parcel_status_at` resolves in a
deliberate order — terminal first, so a first-attempt failure left in history
can never drag a delivered parcel back to `problem`; then the failure reason
and the carrier's own return flags, which are trusted over the inbox tab a
parcel sits in; then a pickup point, which outranks the stage because a parcel
waiting at a ParcelShop is `at_pickup_point` whatever its stage reads; and only
then the stage itself. One stage value has never been seen on a real parcel; it
falls to `in_transit` and logs once, as does an unmapped status name. That pair
is what extends the mapping.

**`delivered_at` is the scan that says delivered**, then the carrier's own
`deliver_date`; never simply the last scan, which can come after the delivery.

The portal's status *text* arrives already translated for the account's
language. It is `raw_status` only and never a mapping key — the same rule
Germany's `StatusText` follows.

**As of 2026-10-10 the transport and the payload are both wire-confirmed**, by
an empty-inbox poll and then one real delivered parcel. That parcel corrected
two silent failures — a misread scan-stamp format, and a per-entry status
identifier the research had concluded did not exist. What is still unseen is a
set of *cases* rather than a shape (stage 1, an active parcel, a pickup point,
a failure, a return).

### UK MyDPD app: a Firebase account stack, field names confirmed

`countries/uk/` is routed like Germany and Austria (`_UK_APP_VALUE` in
`config_flow.py`), not a `BUSINESS_UNITS` entry; the shared-backend `DPD-UK`
option is untouched. The user pastes a sign-in link; its shape picks one of two verify front doors
(`classify_link`): a website `verificationId` link needs no email and its token
already carries the consumer claim, the app's `oobCode` link needs the email and
the claims upgrade. The entry stores which route it came through
(`uk_link_source`) because only the app route needs that upgrade; the two use
different Firebase keys, but a refresh token works with either. From `device/login` on the routes are identical. The session
exchanges it, upgrades the claims, and mints a device session. Only the
Firebase refresh token and a generated device id are stored; the id token and
`dpdSession` live in memory. Tripwires:

- **The claims upgrade is mandatory.** Without the `consumerId` claim every data
  call is refused, so a missing claim ends in reauth with its own message.
- **A refresh failure is reauth only when Firebase confirms a rejected token.**
  Anything else is a plain API error, never a push into reauth.
- **Delivered and pickup come before the status type.** `map_parcel_status_uk`
  resolves collected from the shop → pickup pass → `deliveredToConsumer` without
  `undelivered` → status type → sentence → newest mappable event → bucket. A
  pickup pass is checked before the delivered flag because the app excludes it
  from finished parcels: the flag can mean handed to the shop. The type table
  comes from the app; real parcels have only confirmed `2`, delivered.
- **The bucket no longer files a parcel.** `active`/`inactive` only settles a
  type that says nothing. The coordinator splits on `delivered`, so a finished
  parcel with `undelivered` stays out of the delivered list.
- **Timeline per parcel, on the history option.** The app's events route, read
  once per `parcelCode` until the status moves, and best-effort: a failed read
  is an empty timeline, only a credential rejection surfaces. The sentence sets
  the event's `status`; `raw_status` is the event code, because the sentence
  can name a person or a place.
- **Diagnostics keep an allowlist of the record** (`_UK_RAW_ALLOWED`), not a
  redaction list, because many fields have only ever been null and cannot be
  judged by name. The barcode, url, sender and status sentence stay out too.
- **The barcode is the 14-digit parcel number.** This backend's `parcelNumber` is
  spaced out with a check character; `_barcode` takes the digits before the `*`
  of `parcelCode` instead, so a parcel matches the shared `DPD-UK` route's
  barcode and the aggregator, which deduplicates on it, sees one parcel.
- **The pickup-pass codes and the tracking short code never enter `raw`**
  (`_PASS_FIELDS`): the short code is assumed to open the parcel's tracking
  without a sign-in. Both fall under the contract's
  exception for a code that opens something.
- **Reports stay short.** `countries/uk/fields.py` holds every confirmed field
  path; only a path outside it is logged, once, with its type. A null field
  filling in is what this surfaces, and a null or an int that turns into a float
  no longer counts as a new shape.

Three delivered parcels confirmed the delivered path on 2026-11-01: the status
type, the delivery time and the weight. Dates come both ISO and as day/month/year,
so the estimated day accepts either. No active parcel has been seen yet.

### Capabilities are per variant, not flat

`const.py` carries `CAPABILITIES_BY_VARIANT` with five keys — `Germany`,
`Poland`, `Austria`, `United Kingdom (app)`, `Other` — rather than a single flat `CAPABILITIES`,
because the transports genuinely populate different fields:

| Variant | Never populated | Notes |
|---|---|---|
| `Other` | — | the full set |
| `Germany` | `dimensions` | weight, url and history; `delivery_window` (the out-for-delivery day) is implemented but pending a real parcel; `pickup` is derived, no point name is read, so `pickup_point` stays pending |
| `Poland` | `url`, `weight`, `dimensions` | inbox payload carries none; does populate delivery_window via `planned_from`; `pickup` is derived but no point name exists yet, so `pickup_point` stays pending |
| `Austria` | `weight`, `dimensions` | inbox carries neither; `delivery_window` and `pickup_point` are implemented but pending a real parcel |
| `United Kingdom (app)` | `dimensions` | `weight` and `url`; `history` and `delivery_window` are implemented but pending a real value; `pickup_point` is the pickup location code when there is one, pending a real parcel |

This replaced the single flat `CAPABILITIES` on 2026-08-23, which used to
overclaim `url` for DE. It feeds the comparison table on the docs site, so
**keep it in lockstep with any change to any of the normalize
functions** — a wrong entry here is a wrong claim on the website.

### Status and pickup point

The raw description lives on `raw_status`, never `status`; an unmapped one takes
the newest event in the detail that does map (read whether or not the history
option is on), and only then falls to `ParcelStatus.UNKNOWN`. Either way there is
a one-shot WARNING (`_unknown_descriptions_logged`
/ `_unknown_event_types_logged`). `KNOWN_DESCRIPTIONS` and `_DESCRIPTION_MAP`
both need updating on a new DPD lifecycle stage.

**Pickup-point sensors**: `DpdEnRouteToPickupPointSensor` counts `pickup` parcels
with `status` neither `at_pickup_point` nor `returning`; `DpdAwaitingPickupSensor` counts
`status == at_pickup_point`. Confirmed against a real DPD-CZ AlzaBox parcel
(2026-08-20, maintainer-supplied diagnostics) — both counted and transitioned
correctly end to end (`in_transit` → `at_pickup_point` → `delivered`).

**`pickup_point` is populated by repurposing the detail call's
`receiver.name`.** Confirmed live in that same AlzaBox capture: for a
`PARCELSHOP` delivery, DPD's per-parcel detail endpoint puts the ParcelShop's
own name (branch plus town) in `receiver.name` instead of a person — there is
no separate field carrying the actual recipient in that case. `normalize_parcel`
in `countries/general/__init__.py` reads that as `pickup_point` when `is_pickup`
and leaves `receiver` as `None` rather than mislabel a shop name as the
recipient; for a non-pickup delivery `receiver` is unaffected.

### Detail cache and FMP (cost control)

`_detail_cache` (barcode-keyed, integration-lifetime) lazily fills `receiver`,
`weight` and `dimensions` — at most one detail call per listed parcel (a
sibling of a multi-parcel shipment costs more, see below). A **failed** call is
cached rather than retried every poll, and is retried once the parcel's status
moves or after an hour (`_DETAIL_RETRY`; a delivered parcel's status never
moves): one hiccup must not mean missing data until restart. A parcel rerouted
to or from a ParcelShop is read again, because `receiver.name` is then the shop
instead of a person; until that succeeds neither field is filled.

The detail, FMP delivery-window and UK tracking-code calls are best-effort —
any failure, a timeout or a non-JSON page included, yields `None` and the poll
continues. The FMP hashcode and url sign in to live tracking, so `public_raw`
keeps them out of `raw` and the debug log. `planned_from` / `planned_to` reflect the FMP hour window
when present, else the calendar-day window in the parcel's local timezone.

### Multi-parcel shipments (general path, incoming)

The parcels list carries **one entry per shipment**, so the other parcels of
a multi-parcel shipment never appear in it, and once the listed parcel is
delivered a sibling still on its way is invisible (seen on a real two-parcel
NL shipment, 2026-11-06). The listed parcel's detail names every parcel of
the shipment, and each of them answers on the account's own login.

So `_remember_detail` keeps those numbers in `_sibling_numbers`, and
`_async_get_siblings` fetches each one the list leaves out and shapes it like
a list entry (`shipment_from_detail`), **before** normalization: from there on
a sibling is a parcel like any other (own sensor, events, retention).
`shipment_from_detail` copies only list keys; the detail's address blocks,
phone numbers and coordinates never reach `raw`. The detail carries no Follow
My Parcel action, so a sibling has no FMP hour window, only DPD's date once
there is one.

Cost: one detail call per undelivered sibling per poll, since its status is
only visible there; a delivered sibling is kept (`_sibling_cache`) and not
fetched again. A failed call keeps the last record, or leaves a sibling not
yet seen out until the next poll. A shipment is expanded only while DPD's list
still carries its listed parcel: once DPD drops that entry, its siblings go
too, even one still on its way. And only once that parcel's detail has been
fetched (active, or delivered within the retention option); both maps live in
memory, so after a restart a sibling whose listed parcel has already left the
delivered retention is not found again either. On DPD-UK with the
"N most recent" retention, the track.dpd.co.uk lookup covers the N
delivered parcels with the newest delivery date, the same ones that are shown.

Outgoing shipments are not expanded: no outgoing multi-parcel shipment has
been seen. Germany, Poland, Austria and the UK app have their own transports
and are untouched.

### Next expected update diagnostic

The per-config-entry timestamp sensor `next_update` has diagnostic entity
category and estimates the next automatic update as the last successful
retrieval plus the current coordinator interval; while data is kept over a
failed poll it counts from that poll instead. The existing `last_update`
entity remains unchanged. An unknown estimate is distinct from a failed
coordinator update (unavailable). `poll_paused` is true only when automatic
polling is disabled or the coordinator has no update interval; the overnight
quiet window is not a pause. The timestamp is an estimate, not the exact
scheduler deadline, and consumers should allow for scheduling delays and
backoff. Do not treat a forecast alone as proof of successful retrieval.

### Dynamic polling is unconditional

There is no user-facing polling interval — a deliberate suite-wide choice, not
a gap. It shipped as an opt-in `"auto"` dropdown value in 2.12.0, then
converged to unconditional: the `refresh_interval` option is gone entirely,
and an entry that still carries a stale value in its stored options is simply
never read for one.

The coordinator's initial interval is merely a starting point — the hot
cadence, so the first poll after setup happens promptly — and
`_async_update_data` recomputes it every refresh via `_next_update_interval`,
at the one shared point past the transport dispatch, so all four transports
get the same cadence logic:

- **Quiet window** (`QUIET_WINDOW_START_HOUR` 0 → `QUIET_WINDOW_END_HOUR` 6):
  no polling between those local hours except two daily anchors (00:00 and
  06:00). A computed next-due time that would land inside the window is
  clamped forward to the next anchor.
- **Hot tier** (`HOT_INTERVAL_MINUTES` 15) whenever any active incoming *or*
  outgoing parcel is `out_for_delivery`, from `HOT_LOOKAHEAD_HOURS` (1h)
  before its `planned_from` — or immediately when `planned_from` is missing or
  unparseable.
- **Mid tier** (`MID_INTERVAL_MINUTES` 45) otherwise. `problem` / `returning`
  deliberately stay here, not hot.
- **It never stops.** This is the account-based model: the mid-tier poll is
  also the only way to discover a shipment that appeared on the account
  without going through Home Assistant, so `update_interval` is never set to
  `None` even with nothing in flight.
- A deterministic per-`entry_id` stagger (`STAGGER_MINUTES` 7, hashed) is
  added to every computed interval so installs don't all hit a tier boundary
  or an anchor in the same second.

**One failed poll does not empty the sensors (#53).** `_async_update_data`
returns the last data once when a poll fails on a server error (5xx), a timeout
or a lost connection, and retries after `RETRY_INTERVAL_MINUTES` (5). A second
failure in a row raises as usual. Everything else raises at once: a credential
rejection, a captcha, a changed page, a 4xx, and any failure before there is
data. The retry may land inside the quiet window; moved to the next anchor, the
old data would stand until 06:00. A kept poll leaves `last_update_success` true,
so code that needs proof of an answer (`dpd.track_parcel`) also checks
`consecutive_failures`, and `last_success_time` does not move.

Diagnostics surfaces the result under `"polling"` (`current_tier_minutes`,
`update_interval_seconds`, `consecutive_failures`); `current_tier_minutes` is `None` until the first
successful refresh.

### History is opt-in, default OFF

`CONF_INCLUDE_HISTORY` adds **no new endpoint** — it reuses the detail call.
With the option on, the cache stores the status and refetches detail when a
barcode's status moves, so history grows on a status change; with it off the
cache is refetched only for a status we cannot map (its events then supply one)
or a ParcelShop reroute. **Do not collapse this back into "fetch once,
forever".** Only the consumer-realistic subset
of DPD's event codes is mapped; an entry with any other code has status `None`,
in every country.

### A changed description needs no poll

`dpd.update_contents`, and `dpd.track_parcel` for a parcel already listed, call
`async_reapply_contents`: it overlays the stored text on the data already there.
A poll would cost a request and could fail for something DPD has no part in.

### Outgoing shipments and events

DPD splits server-side into `incomingShipments` / `sendingShipments`, so a
return the account ships back lands in `sendingShipments` and flows into the
outgoing sensors automatically — **no `isReturn` filtering needed here**.
`_async_update_data` splits `sendingShipments` into active plus
delivered via the shared `_apply_delivered_filter`, feeding
`DpdOutgoingDeliveredParcelsSensor`.

Incoming events run over active plus delivered combined: the terminal hop fires
only `_delivered`, and `delivery_time_changed` only on a non-null `planned_*`
that differs. Outgoing events run over `outgoing_active` plus
`outgoing_delivered`; `delivered` wins the terminal hop; there is **no**
outgoing `registered` or `delivery_time_changed`. State lives in
`_known_state` / `_known_delivery_times` / `_known_outgoing_state`, and
`device_id` (from `_cached_device_id`) is on every payload.

### Entities and surfaces

`has_entity_name = True` plus `translation_key`, `icons.json`, translated
units — every summary sensor uses the single `parcels` unit. Device name is
`DPD account`; `_attr_attribution` is set; `_unrecorded_attributes` keeps
parcel lists and `history` out of the recorder.

**Per-parcel sensors are removed by the summary sensor** — the old self-remove
raced with listener cleanup and left ghosts. **Setup cleanup is sensor-scoped**
(filter `domain == "sensor"`, else it deletes the button); every non-parcel
`{entry_id}_*` sensor **must** stay in `non_parcel_unique_ids`.

Also shipped: a refresh `button`, a diagnostic `last_update` sensor
(`coordinator.last_success_time`), and a deliveries `calendar` — read-only over
`incoming_active`, no extra API calls, enabled by default.

## Adding a business unit

1. Add the entry to `BUSINESS_UNITS` in `const.py` (upper-case `value`).
2. Add its lower-case option to **every** `translations/<lang>.json`'s
   `selector.bu.options` — not just `en.json`. Verify with a structural
   key-parity check (compare each file's flattened key set against `en.json`)
   before committing; a bad interleave has slipped through once already.
3. If the code is not a plain `DPD-<CC>`, check its real tracking link and add
   `BU_COUNTRY_OVERRIDES` / `BU_TRACKING_URL_OVERRIDES` entries as needed.
4. Leave `CAPABILITIES_BY_VARIANT["Other"]` alone unless the BU genuinely
   populates a different field set.

## Adding a country transport

1. Create `countries/<cc>/` with a `session.py` (transport) and an
   `__init__.py` (status mapper + `normalize_parcel_<cc>`).
2. Construct the session in `__init__.py` based on `CONF_COUNTRY` and pass it
   to `DpdCoordinator`.
3. Add one branch at the single dispatch point in `_async_update_data` and a
   matching `_async_fetch_<cc>`. Change nothing downstream of it.
4. Add a `CAPABILITIES_BY_VARIANT` key describing exactly which canonical
   fields the new normalizer populates.
5. Add its language to `translations/`, and route the config flow to it.

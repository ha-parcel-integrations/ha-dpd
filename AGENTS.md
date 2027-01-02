# Working in this repository

Home Assistant custom integration for DPD parcel tracking. Distributed via the Marketplace;
not part of HA core. **Silver** quality tier, minimum HA `2025.12.0`. No DTO layer.

Three places hold the knowledge, and they do not overlap:

| What | Where |
|---|---|
| How this integration is built, and why it is built that way | [`ARCHITECTURE.md`](ARCHITECTURE.md) — read it before touching the coordinator's dispatch, a `countries/` package, or the business-unit tables |
| Endpoint mechanics, auth flows, status vocabularies | `carrier-research/dpd/api/` (private repo). **Never** duplicated into this repo |
| Suite-wide conventions | [`.github/CONVENTIONS.md`](https://github.com/ha-parcel-integrations/.github/blob/main/CONVENTIONS.md) |

This file is the short list of things an agent must not get wrong.

## Shared conventions — fetch when relevant

Don't fetch `CONVENTIONS.md` every session — fetch it **before** you act in one
of these areas:

| Before you … | Fetch `CONVENTIONS.md` § |
|---|---|
| touch entities, sensors, config/options flow, coordinator, diagnostics, translations | *Home Assistant developer docs* (its table points on to the canonical HA page — don't rely on memory) |
| add/rename a parcel field, a `ParcelStatus`, or a bus event; change first-refresh or unmapped-status logging | *Parcel contract* (this repo implements it; below is only where DPD deviates) |
| consider "fixing" a lint/pattern the skill flags (inline client) | *Deliberate skill divergences* — likely intentional, don't re-flag |
| commit, bump, tag, release, or write release notes; add a feature without a test | *Workflow / Commits / Versioning / Testing* |

**Suite-wide tripwire, kept inline on purpose:** the first refresh runs in
`__init__.py` *before* `async_forward_entry_setups`, never in a platform — from a
forwarded platform HA can't catch `ConfigEntryNotReady` and half-sets-up the
entry. Runtime-only; the tests don't catch a regression here.

## Load-bearing DPD decisions — do not refactor away

**Auth & setup**
- **Auth-tier 5xx → `ConfigEntryNotReady`**: when Keycloak returns a non-JSON 5xx
  page, `api.py` raises `DpdApiError(status_code)` before parsing; `__init__.py`
  maps it to `ConfigEntryNotReady` (retry with backoff) instead of crashing on a
  `JSONDecodeError` or forcing reauth.
- **Only `invalid_grant` reaches reauth** on the shared backend (from the account
  step) and in Poland. Any other answer without a token, a refused guest token
  included, is a `DpdApiError`: a new password or SMS would not help. The same
  goes for a 401/403 right after DPD accepted the login.
- **Reauth** uses `async_update_reload_and_abort`; the confirm step guards with
  `async_set_unique_id` + `_abort_if_unique_id_mismatch` so a *different* account's
  credentials abort instead of rebinding.
- **Options flow** is an `OptionsFlowWithReload` and has no
  `entry.add_update_listener` (the two may not be combined); never call
  `async_schedule_reload` from the submit, it starts before the new options
  are saved. Two sections left, `delivered` and `history`; polling is not among
  them (see below).
- `aiohttp.ClientError` is not caught in the coordinator (wrapped automatically).
  Config: `ConfigEntry.runtime_data` (`DpdData`), `PARALLEL_UPDATES = 0`,
  coordinator takes `config_entry=entry`.

**Polling cadence is not configurable — don't add the option back.** The
account-based dynamic-polling algorithm always runs: the coordinator
recomputes `update_interval` at the end of every
`_async_update_data`, at the single shared point past the transport dispatch,
so all four transports get the same cadence. A 15 min hot tier the moment any
active incoming *or* outgoing parcel is `out_for_delivery` (starting 1h before
`planned_from`, or immediately if missing), a 45 min mid tier otherwise — which
never stops, since the account call is the only way to discover a new shipment
that appears without going through this integration — and a 00:00–06:00
local-time quiet window with anchor polls at each end, plus a small
deterministic per-`entry_id` stagger. `problem`/`returning` stay in the mid
tier, not hot. Surfaced in diagnostics under `"polling"`
(`current_tier_minutes`, `update_interval_seconds`). The `refresh_interval`
dropdown (Phase 1, shipped 2.12.0) is gone; a stale stored value is never read.
Full model: [`ARCHITECTURE.md`](ARCHITECTURE.md).

**One transient failure keeps the last data** (#53): 5xx, timeout or lost
connection only, one poll only, retried after 5 minutes, also in the quiet
window. Never extend it to auth, captcha or changed-page errors, or to more
polls. `last_update_success` stays true through it, so anything that needs a
real answer also checks `consecutive_failures`.

**Four transports, one dispatch point** — `DpdCoordinator._async_update_data`
branches on which session `__init__.py` constructed (`_de_session` →
`_async_fetch_de`, `_pl_session` → `_async_fetch_pl`, `_at_session` →
`_async_fetch_at`, else the general/BU path through `api.py`). Everything past
that branch — sorting, filtering, event firing, the polling recompute — is
shared. **Never add a branch downstream of it.** Full model, per-transport detail and the evidence trail:
[`ARCHITECTURE.md`](ARCHITECTURE.md).

**`dpd.track_parcel`** (`services.py`) — registered in `async_setup`, never per
entry, so unloading one account leaves it for the others. It adds a parcel by
looking it up on the account (`GeneralApiClient.async_add_parcel` with
`continueWithoutVerification=true`, or `DpdDeSession.async_add_parcel`), then
refreshes and **checks the parcel is on the account** before it reports
success: DPD answering 200 is not proof. General and Germany transports only;
every other transport has `client is None and de_session is None` and is
refused. Confirmed on live DPD-NL and DPD-DE parcels.

**`contents`** — the carrier fills it nowhere (every normaliser emits `None`); the
user sets it with `dpd.update_contents` (every account) or the `contents` field of
`dpd.track_parcel`, and `DpdCoordinator._async_poll` overlays the stored value past
the transport dispatch; the actions call `async_reapply_contents`, never a poll. The action goes to every account whose `known_codes` holds
the code, else needs `config_entry_id`. The calendar event title is `contents`,
else `sender`, else the barcode fallback.

**Business unit** — `DPD-DE` and `DPD-AT` are deliberately **not** in
`BUSINESS_UNITS`; each runs its own stack, routed via `_DE_BU_VALUE` /
`_AT_BU_VALUE` in `config_flow.py`.
`DPD-UK` is in the list but rides on `DPD-NL` for every wire call via
`BU_API_OVERRIDES`. Two tripwires: BU selector option values are **lower-case**
(hassfest) and `.upper()`'d immediately in `config_flow.py` — don't "simplify"
that to one case, DPD's API expects upper — and a new BU needs an entry in
`const.py` **and** in *every* `translations/<lang>.json`'s
`selector.bu.options`, not just `en.json`.

**Germany (`countries/de/`)** — the user's own myDPD web account, read from its
signed-in parcel list. The tripwires:

- **The hop from the portal dashboard to the parcel host is mandatory.** Skipped,
  the list renders an *empty inbox* instead of asking for a login — a silent
  failure.
- **Signed in is decided by one marker control, never by the row count.** An
  anonymous page and an empty account look the same. The marker is a constant
  in `countries/de/page.py`. The portal side needs its host *and* its hop control: the sign-out wording also sits on the public login page.
- **Postbacks chain on the previous response's form state and never run
  concurrently.** A stale state is an error page, which is a `DpdApiError`.
- **Own cookie jar per entry**, never the shared HA session. **Log in as rarely
  as possible**: hop with the existing cookies, and log in only after a
  *clean* signed-out answer. Every poll hops, and the hop drops the parcel
  host's cookies first, never the portal's: hopping on the old ones still served
  a stale list (#44, #51). Any error in the hop fails the
  poll without a login, and a login that opens nothing backs off an hour.
- **The captcha is server-toggled.** It is a `DpdApiError` (setup: not ready,
  poll: failed update), never reauth. Setup and polls back off full logins six
  hours (a login that opens nothing: one hour), so HA's automatic retries never
  log in; only the config flow (add, reauth) makes a real attempt, and a
  successful login clears the back-offs. Never try to solve or get around it.
- **Only a confirmed credential rejection reaches reauth.** Everything
  uncertain is `DpdApiError`; a user with a working password must never be
  pushed into reauth. A rejection arrives **in the login form's username
  field**, not in a message element (`#24`): `login_rejected()` reads that
  field's `value` and anything but the echoed address is the message. Its
  `placeholder` is deliberately not read — a pristine form carries a hint
  there, which would reauth every unexplained re-render. DPD can also reject
  correct credentials for a while (#56), so a *stored* login only reaches
  reauth after three rejections over at least two hours, ten minutes apart or
  more; until then it is a `DpdApiError`. The config flow rejects at once.
- **Dated milestones decide the status, the icon number is a DPD code and never
  overrides them, and `retour` beats delivered.** Five whole list sentences are
  matched exactly (a trailing " - dd.mm.yyyy" is ignored): "Auftragsdaten
  übermittelt", "Unterwegs", "Paket unterwegs", "Im Paketzustellzentrum" and
  "In Zustellung" decide a row with no milestone, and the in-transit ones also
  move one past `Start`. Don't widen that to
  substrings. An out-for-delivery parcel whose CarLoad milestone has no day
  takes its whole-day window from the sentence's day; a dated CarLoad wins. A panel with *no* milestone
  control at all is a different panel — warn once per tab, don't warn five
  times per field (`#35`). The Versand panel never carries milestones (`#48`,
  at two stages), so that tab is not warned about; its row sentence decides. Direction (`hidParcelFlowTypeID`) is a closed set of
  three and nothing branches on it, so only a fourth value is worth a warning.
- **The recipient-postcode check is never submitted and no address data is
  read.** `sender` and `receiver` stay `None`; `async_add_parcel` continues
  without a postcode instead.
- Existing German entries keep working without a new login:
  `async_migrate_entry` only drops the old `de_hardware_id`; the constant stays
  for that and for diagnostics redaction.

Only a login and one delivered return are confirmed on a real account.
Everything else mapped is provisional (an active parcel, a pickup point, the
other tabs, other icons), so `delivery_window` and `pickup_point` are pending
capabilities.

**Poland (`countries/pl/`)** — separate OAuth transport, receiver inbox only
(always returns an empty outgoing list). Payload shapes are not confirmed on a
parcel of our own yet, so log an unknown shape and never assume it is empty.

**Austria (`countries/at/`)** — the Austrian consumer portal, authenticated by
a bearer token from the user's own email/password login. The tripwires:

- **Own cookie jar per entry, and in the config flow.** The portal sets a
  session cookie, so on the shared HA session two accounts mix.
- **An inbox with none of the known directions is a failed poll**, never an
  empty account.
- **`delivered_at` comes from the scan named delivered**, never the last scan.


- **The success flag is not at a fixed depth and the token rotates per
  response.** `_unwrap` owns both. Flattening it makes login work and every
  poll fail; moving token handling back into the login path expires the
  session. Both were live bugs on 2026-10-10.
- **Only a real credential rejection may reach reauth.** The host runs bot
  protection whose refusal looks like an authorization failure, and a rejection
  can arrive with a success status code. Mapping either to `DpdAuthError` sends
  a user with working credentials into reauth — the same mistake Germany's
  reauth rule exists to prevent. A missing token on an accepted login is a
  shape problem, not an auth one.
- **The portal needs one page GET before the API is usable**, best-effort by
  design — don't make it fatal.
- **Never infer a wire format from the portal's renderer.** It slices only what
  it displays, which is how the scan-stamp format was got wrong; every
  timestamp was dropped and a delivered parcel reported no `delivered_at`. It
  failed as a missing field, not an error.
- **Two status vocabularies; prefer the stable one.** Each history entry
  carries a language-independent identifier beside the numeric stage, and it
  wins where it maps. `map_parcel_status_at` resolves terminal → failure →
  returns → pickup point → name → stage; reordering regresses real cases (a
  delivered parcel with an earlier failed attempt, a parcel at a ParcelShop
  whose stage still reads out-for-delivery). Status *text* is localised prose —
  `raw_status` only, never a key.
- **Trust the lifecycle, not the parcel-level `state` object.** Its own
  `delivered` reads false on a delivered parcel, and its delivery times are the
  account's standing preference, not a window. `verified: false` does **not**
  mean a parcel has no lifecycle.
- **The returns *tab* is not a return.** The carrier's own flags decide; the
  tab is only where the portal files a parcel. Falling back to the tab when the
  flags say false reported every parcel in it as `returning`.
- **Diagnostics redaction needs Austria's own spellings for every PII field**,
  including both parties' address blocks, the coordinates and a scan entry's
  typed detail payload. None matches an existing entry, and a guess at the
  names from reconstructed research left the whole address block in clear
  text. `tests/test_diagnostics.py` guards it.

As of 2026-10-10 the transport **and** one delivered parcel are wire-confirmed.
Still unseen: one stage value, an active parcel (so the delivery window is
unexercised), a pickup-point parcel, a failure and a return.

**UK MyDPD app (`countries/uk/`)** — a Firebase magic-link account stack,
routed via `_UK_APP_VALUE` like DE/AT and separate from the shared `DPD-UK`
option (which stays). The user pastes the sign-in link, from the app (needs the email) or the website
(`verificationId`, no email); each route has its own Firebase key and the entry
stores which one (`uk_link_source`) because only the app route needs the claims
upgrade — refresh tokens are *not* key-bound (both keys refresh either token,
measured 2026-10-27). **Sessions coexist** — a sign-in in the app or on the
website does not revoke this entry's token (measured 2026-10-31), so don't
build around a single-session assumption. But a stored token has once been
**dead on arrival**, cause unknown, so `_prove_refresh_token` spends it before
the entry keeps it; never store refresh material the sign-in has not proven.
Only the Firebase
refresh token and a generated device id are stored, never the id token or the
`dpdSession`. Tripwires: the claims upgrade (`consumerId`) is mandatory and a
missing claim is its own reauth message; only a Firebase-confirmed rejection
reaches reauth. The delivered path is confirmed on real parcels (2026-11-01), but
no active parcel has been seen yet. **The record's values reach us only through two routes, keep both
open and free of PII:** diagnostics carry an allowlist of `raw`, never a
redaction list, because most fields have only ever been null; and a field
outside `countries/uk/fields.py` logs its name and type once, never a value.
Status order is deliberate, see `map_parcel_status_uk`: a pickup pass beats
`deliveredToConsumer`, which can mean handed to the shop. Status sentences and
event texts can name a person or place, so neither is logged nor in
diagnostics; history's `raw_status` is the event code. The pickup-pass codes
and the tracking short code never enter `raw`. The barcode is the 14 digits
before the `*` of `parcelCode`, not the spaced `parcelNumber`, so it matches the
shared `DPD-UK` route and the aggregator's deduplication.

**Unmapped status** — in every country: the newest history event that maps, then
`unknown` plus one WARNING. A history entry we cannot map has status `None`, not
`unknown`.

**Parcel contract: window, pickup, delivered** — `countries/contract.py` holds
the helpers every normaliser shares (`planned_window`, `planned_for_status`,
`is_pickup`); never copy them into a country.
- `planned_*` come from `planned_window` and are emptied at `at_pickup_point`,
  `returning` and `delivered`; Poland's naive dates read in `Europe/Warsaw`.
- `pickup` is the carrier's own field where there is one, else a status or
  history entry that reached `at_pickup_point`, so it stays true once
  collected. That fallback is a guess for PL, AT and DE until a real
  pickup-point parcel is seen. Austria only counts an incoming parcel's shop
  entries (a sender's drop-off can carry one too); Germany also reads the
  pickup wording on any reached milestone text.
- `delivered` is `status is DELIVERED` everywhere; no DPD transport has a
  confirmed back-at-sender signal (Poland's `RETURNED_TO_SENDER` is unproven),
  so a `returning` parcel stays `delivered: false`.
- **Germany diverges on purpose:** the contract says a return that reached the
  sender is finished; here it reads `returning` with `delivered: false`,
  because a real return on a real account filled the Delivered milestone and
  said "Geliefert" while it was still a return.
- Germany's `history` is `[]` when the option is on and nothing is dated.
- The active/delivered split on the general path follows the mapped status.
- `next_delivery` skips a parcel whose window has ended; the calendar shows a
  00:00:00–23:59:59 window as an all-day event.

**`CAPABILITIES_BY_VARIANT` (not a flat `CAPABILITIES`)** — five keys,
`Germany` / `Poland` / `Austria` / `United Kingdom (app)` / `Other`, because the transports populate
different fields. It feeds the docs-site comparison table, so a wrong entry is a wrong
claim on the website. **Keep it in lockstep with any change to any of the
`normalize_parcel*` functions.**

**Parcel core** — unmapped `raw_status` falls to `ParcelStatus.UNKNOWN` with a
one-shot WARNING (`KNOWN_DESCRIPTIONS` / `_DESCRIPTION_MAP` both need updating
on a new DPD lifecycle stage). Per-parcel sensors are removed **by the summary
sensor**, not individually — self-removal races and leaves ghosts. Setup
cleanup is scoped to `domain == "sensor"` (else it deletes the refresh button)
and every non-parcel `{entry_id}_*` sensor **must** be listed in
`non_parcel_unique_ids`.

**Multi-parcel shipments** (general path, incoming) — the parcels list has
one entry per shipment; the other parcels come from the detail call's parcel
list (`_async_get_siblings`, see *Multi-parcel shipments* in
[`ARCHITECTURE.md`](ARCHITECTURE.md)). Two tripwires: siblings join the raw
list **before** normalization, never as a separate path downstream, or they
miss events, retention and the delivered list; and a sibling's record is built
from the list's own keys only (`shipment_from_detail`), never the whole detail
answer, which carries both parties' addresses and phone numbers.

**`extra` is an allowlist** next to `raw`, which stays unchanged until a later
major version removes it. Each `countries/<x>/extra_fields.py` (`general`, `de`,
`at`, `pl`, `uk`) places every known field in `EXTRA_FIELDS` or
`WITHHELD_FIELDS`; `countries/extra_common.py` does the work and the
conversions. A field about the parcel or its delivery is published, unless it is
personal, a secret, only of use to the carrier, or already in a contract field.
Codes that open or sign in to something and live coordinates never are. A field
other carriers have too gets the shared name; one only this carrier has keeps
its own in snake_case. Empty fields are left out; one in neither set is logged
once, by name only. Germany has no such warning: we build that record from a
page, and a test checks every key has a place. The UK record is checked against
`countries/uk/fields.py` instead, which a test keeps in step; only its events
go through the field list. Build `extra` from the carrier's replies, never from
what the integration added to `raw`. Detail-only general fields come from the
cached detail answer; once the status has moved only the lasting ones
(`_LASTING_DETAIL_EXTRA`) are kept. Don't add a request for `extra`. The rules
and the shared names are in
[`EXTRA_FIELDS.md`](https://github.com/ha-parcel-integrations/.github/blob/main/EXTRA_FIELDS.md).

**`raw_usage.py` is temporary**: a repair issue for automations and scripts that
seem to read `raw`. It searches their text, so it can miss one or name one too
many. It only runs once Home Assistant has started, and the issue is cleared
when the last entry is *removed*, not unloaded: deleting an issue also forgets
that the user ignored it. Remove it together with `raw`.

**Keep `docs/api-fields.md` and `docs/api-fields/` current, in the same
commit**, when the carrier sends a field or value we did not know, a field moves
between the two sets or gets another name, the integration starts or stops using
a field, or a real response confirms a type. A test compares the field names,
the `extra` names and the headings. It does not notice a stale *Type*, *Used by*
or *Why*, so check those yourself.

## Planned / skipped

- **Planned (next major)**: exception translations (`UpdateFailed` f-strings →
  `translation_key` + placeholders).
- **Shipped (2026-08-20)**: `pickup_point` — see *Status and pickup point* in
  [`ARCHITECTURE.md`](ARCHITECTURE.md).

## Next expected update diagnostic

`next_update` (diagnostic timestamp) is last successful poll + the coordinator's
current interval. `poll_paused` is true only when polling is disabled or there is
no interval: the quiet window is not a pause. It is an estimate (stagger,
backoff), never proof of a successful retrieval. The full text is in ARCHITECTURE.md.

## Running tests

```
python -m pytest tests/ --cov=custom_components.dpd
```

Coverage must stay **above 95%** (silver `test-coverage` rule). Run before
committing. A code change updates the README, `ARCHITECTURE.md` and this file
in the same commit.

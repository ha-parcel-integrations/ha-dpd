# DPD & BRT Italy — Parcel Tracker

<!-- ha-marketplace:exclude-start -->
[![Release](https://img.shields.io/github/v/release/ha-parcel-integrations/ha-dpd.svg)](https://github.com/ha-parcel-integrations/ha-dpd/releases)
[![Downloads](https://img.shields.io/github/downloads/ha-parcel-integrations/ha-dpd/total.svg)](https://github.com/ha-parcel-integrations/ha-dpd/releases)
[![Marketplace](https://img.shields.io/badge/Marketplace-Default-41BDF5.svg)](https://hacs.xyz)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
<!-- ha-marketplace:exclude-end -->

> 📦 Part of [**ha-parcel-integrations**](https://ha-parcel-integrations.github.io/), a family of package-tracking integrations for Home Assistant that all publish the same parcel format, statuses and events, so they plug into cross-carrier automations and the optional [Parcel Aggregator](https://github.com/ha-parcel-integrations/ha-parcel-aggregator). Browse the other carriers on the website.
>
> 💬 Questions or feedback? Join the discussion on the [Home Assistant community](https://community.home-assistant.io/t/packages-postnl-dhl-nl-dpd-and-gls-parcel-integration/112433/).

A custom Home Assistant integration that tracks your DPD shipments — including
shipments handled through **BRT**, DPD's brand name in Italy. Same operator,
same myDPD backend; BRT is just DPD's public identity in that one country, so
this integration answers to both names there.

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Options](#options)
- [Dynamic polling](#dynamic-polling)
- [Removal](#removal)
- [Sensors](#sensors)
- [Parcel status reference](#parcel-status-reference)
- [Events](#events)
- [Actions](#actions)
- [Examples](#examples)
- [Debugging](#debugging)
- [Troubleshooting](#troubleshooting)
- [Related integrations](#related-integrations)
- [Disclaimer](#disclaimer)
- [Contributing](#contributing)
- [License](#license)

## Features

- Incoming and outgoing active-parcel count sensors
- Per-parcel sensor per active incoming parcel, with full status details as attributes
- Each box of a multi-box incoming shipment gets its own sensor, not only the one DPD's parcel list shows (countries on DPD's shared myDPD backend)
- Optional per-parcel status history timeline (opt-in; off by default)
- Configurable delivered-parcels sensor (last N days, or N most recent)
- Automatic lifecycle management — per-parcel sensors are created and removed as parcels move through delivery
- Re-authentication support
- A `dpd.track_parcel` action that adds a parcel to your myDPD account by its number
- Country (business unit) selection during setup — Netherlands plus 14 other countries on DPD's shared myDPD backend (Argentina, Belgium, Croatia, Czech Republic, Estonia, France, Hungary, Italy, Latvia, Lithuania, Luxembourg, Portugal, Slovakia, Slovenia), the UK (riding on the same NL backend), and Germany, Poland, Austria and the UK MyDPD app (each its own separate backend), more to come
- UI translated into the language of every supported country (plus English), including the country dropdown itself

## Requirements

- A DPD account (the same credentials you use in the myDPD mobile app). For Germany, a myDPD account with an e-mail address and password; accounts that only sign in with Apple, Google, Facebook or netID are not supported.

<!-- ha-marketplace:exclude-start -->
## Installation

### Marketplace (recommended)

This integration is available in the default Marketplace.

1. Open the Marketplace, search for **DPD** and install it
2. Restart Home Assistant if it asks you to

Or click the button below to open it directly in the Marketplace:

[![Open your Home Assistant instance and open a repository inside the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ha-parcel-integrations&repository=ha-dpd&category=integration)

### Manual

1. Copy the `dpd` folder into your `config/custom_components/` directory
2. Restart Home Assistant
<!-- ha-marketplace:exclude-end -->

## Configuration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=dpd)

Or set it up by hand:

1. Go to **Settings → Devices & Services → Add Integration**
2. Search for **DPD**
3. Pick your **country**, then enter its account credentials. Poland uses a mobile number and one SMS code; **United Kingdom (MyDPD)** uses a sign-in link from your email; every other country, Austria included, uses email and password.
4. Choose how you want the **delivered parcels** sensor to filter (last N days, or N most recent)
5. Click **Submit**

### Setup parameters

| Field | Description |
|---|---|
| Country | Choose the country before entering credentials. Netherlands and the other shared-backend countries use a DPD account email and password. **Germany** uses the email and password of your myDPD account at dpd.com, and **Austria** has its own backend, also with email and password. **Poland** uses a Polish nine-digit mobile number and a one-time SMS code; Home Assistant stores the refresh token only, never the SMS code. |

For Poland, the phone field accepts the local nine-digit form as well as
`+48`/`0048` prefixes (with spaces or dashes). It normalizes every accepted
form to the nine digits expected by DPD Polska. The receiver inbox is read-only:
outgoing parcels are not requested.

**United Kingdom (MyDPD)** is for accounts that sign in to the DPD UK app
with an emailed link (the accounts **United Kingdom (Business)**, which rides
on the shared myDPD backend, cannot log in). In the app, or at
`login.dpd.co.uk`, choose email sign-in, then copy
the full link from the email without opening it and paste it into the setup form.
The email address field is only needed for the link from the app; a
`login.dpd.co.uk` link needs none. The link works once and expires quickly. The account
needs a finished DPD UK consumer profile. Only parcels you receive are read.
Home Assistant keeps the sign-in refresh token, a generated device id and which
sign-in route was used, never the link. When the sign-in lapses, Home Assistant asks for a new link.

> **The UK MyDPD app source is not fully confirmed yet.** Signing in and reading delivered
> parcels work on a real account, but a parcel on its way has not been seen yet.
> The integration shows the status, the sender, the tracking link, the weight of a
> single-parcel shipment, the expected delivery day and, with the history option
> on, the timeline. Delivered parcels are confirmed; the status of a parcel on its
> way and the timeline still await a real parcel. Please attach the integration's diagnostics to an issue, and
> report any warning it logs: it lists field names and codes, never values. The
> diagnostics keep the fields that describe the delivery and leave out everything
> about you, including the address, the tracking number and DPD's status sentence.

For Germany, the integration signs in to your myDPD account and reads its
parcel list: the Empfang, Versand and Retoure tabs. It shows the status, the
five daily steps DPD lists (data handed over, on the road, at the depot, in
delivery, delivered), the weight and a link to the tracking page, with the
delivery day for a parcel that is out for delivery (once DPD has shown one). It does not show times of
day, locations, the sender or dimensions, and no sender or recipient names.
Germany setups made before this change keep working without signing in again.
If DPD asks for a captcha at login, Home Assistant cannot answer it: the
integration logs a warning, keeps showing the last data and waits six hours
between sign-in attempts. A reload does not retry sooner; signing in again
through the integration's re-authenticate option (or re-adding it) does.
Signing in once at dpd.com in your browser may clear it.
DPD sometimes rejects a correct login for a while. The integration then logs a
warning and tries again, and only asks you to re-authenticate if the rejections
go on for two hours or more.

For Austria, use the email address and password of your
[mydpd.at](https://www.mydpd.at) account. **If you created that account with
Google, Facebook or Apple sign-in, it has no password and cannot be used
here** — set a password on the portal first, or use a different account. One
poll reads incoming, sent and returned parcels together.

> **Austria is not fully confirmed yet.** One real delivered parcel has been confirmed
> end to end, but several cases have not been seen yet: an active parcel (so
> the delivery window is unverified), a parcel waiting at a ParcelShop, a
> failed delivery and a return. The integration logs a warning with a link
> when it meets a status it cannot map — please report those; they are what
> makes the mapping precise.

## Options

Click **Configure** on the integration card. The form is split into two
sections:

### Delivered parcels

| Option | Description |
|---|---|
| Filter by | `Days` keeps delivered parcels visible for the last N days. `Number of parcels` keeps only the N most recent regardless of age. |
| Amount | The N used by the filter above. |

### Parcel history

| Option | Description |
|---|---|
| Include status history | Adds a `history` attribute to each parcel — the ordered list of status updates (timestamp, canonical status, original DPD text), capped to the most recent 20. **Off by default.** The attribute is kept out of the recorder database. |

## Dynamic polling

Polling isn't a setting here — instead of checking DPD at the same rate around
the clock, the integration adjusts its own cadence to what your parcels are
actually doing:

- **Quiet hours** — no polling between 00:00–06:00 local time, aside from one
  catch-up check at each end of that window (around midnight and around 6
  AM), so an overnight update is never missed.
- **Hot (every 15 minutes)** — while any tracked incoming or outgoing parcel
  is out for delivery today, starting an hour before its delivery window
  opens (or immediately if no window is known yet).
- **Normal (every 45 minutes)** otherwise — this is also the minimum cadence,
  since it's the only way to discover a new shipment that appears on the
  account without going through Home Assistant. Delivered parcels never
  affect the cadence — only what's still in transit counts.
- **After an error** — when one check fails on a DPD server error or a lost
  connection, your parcels stay as they were and DPD is tried again after 5
  minutes, also during quiet hours. Only if that fails too do the sensors
  become unavailable. **Last update** keeps showing the last check that worked.
- A small, fixed per-install offset is added on top, so not every DPD
  installation out there polls at exactly the same second.

This applies to every backend the integration talks to — the general/myDPD
one, DPD Germany and DPD Poland alike. Installs that were still on a fixed
interval move over automatically — nothing to change. This is now the polling
behaviour across the parcel-integrations suite, where the cadence is no longer
a setting anywhere.

## Removal

Standard HA removal applies: **Settings → Devices & Services →
DPD → ⋮ → Delete**. No DPD-side cleanup is needed; deleting the
config entry stops the polling. To revoke API access entirely, change
your DPD account password — the integration will trigger a re-auth
notification, which you can then ignore.

## Sensors

The integration creates one device per DPD account, named
**`DPD account`**. With several accounts, rename the devices to tell them apart.
Their entity IDs start with `dpd_account`. Entities created before 3.2.3 keep their old entity IDs.

| Friendly name pattern | Description |
|---|---|
| `DPD account Incoming parcels` | Number of active incoming parcels |
| `DPD account Parcel <barcode>` | Canonical status of a single incoming parcel |
| `DPD account Next delivery` | Earliest expected delivery datetime |
| `DPD account En route to ParcelShop` | Active incoming parcels still in transit to a DPD ParcelShop |
| `DPD account Awaiting pickup` | Parcels that have arrived at a ParcelShop and are ready to collect |
| `DPD account Delivered parcels` | Recently delivered incoming parcels (configurable window) |
| `DPD account Outgoing parcels` | Number of active outgoing parcels |
| `DPD account Outgoing delivered parcels` | Recently delivered outgoing parcels (same configurable window) |
| `DPD account Deliveries` | Read-only calendar of expected deliveries, no extra API calls |
| `DPD account Last update` | Diagnostic timestamp of the last successful poll — alert on this if the integration goes silently stale |

A **`DPD account Deliveries`** calendar entity is also created, showing
expected delivery dates for active parcels — read-only, no extra API calls.

A **`DPD account Refresh`** button entity forces an immediate poll,
without waiting for the next scheduled interval.

Every parcel exposed on a sensor attribute uses a carrier-agnostic shape:

| Key | Type | Meaning |
|---|---|---|
| `carrier` | string | `"DPD"` |
| `barcode` | string | Parcel tracking number |
| `sender` | string \| null | Sender name (e.g. webshop) |
| `receiver` | string \| null | Recipient name. May briefly be `null` the first time a new barcode appears. |
| `contents` | string \| null | What is in the parcel, in your own words; set it with `dpd.update_contents`. DPD never fills it; it titles the calendar event and shows on the next-delivery sensor. |
| `status` | `ParcelStatus` | Canonical status — see the [status reference](#parcel-status-reference) |
| `raw_status` | string \| null | Original DPD status description |
| `delivered` | bool | Whether the parcel has been delivered |
| `delivered_at` | ISO 8601 \| null | Delivery moment, if known |
| `planned_from` | ISO 8601 \| null | Expected delivery window start (the precise hour on delivery day, otherwise midnight on the planned date) |
| `planned_to` | ISO 8601 \| null | Expected delivery window end; a single delivery time runs to the end of that day. Both are empty once the parcel is at a pickup point, returning or delivered |
| `pickup` | bool | Destined for a pickup point rather than a home address; stays true after collection |
| `pickup_point` | string \| null | ParcelShop name when `pickup` is true, where DPD gives one (NL and the other business units; Austria from a shop scan; the UK as its location code). `null` for Germany and Poland for now |
| `url` | string \| null | Deep link to the parcel's tracking page |
| `weight` | float \| null | Parcel weight in kilograms |
| `dimensions` | dict \| null | Parcel dimensions in centimeters: `{length, width, height, text}` where `text` is a pre-formatted `"L x W x H cm"` string |
| `history` | list \| null | Ordered status timeline (oldest → newest), each entry `{timestamp, status, raw_status}`, capped to the most recent 20. `null` unless the **Parcel history** option is enabled — see [Options](#options). |
| `raw` | dict | The original DPD API payload (for the other boxes of a multi-box shipment: the parcel-list fields, taken from their own detail). Will be removed in a later major version |
| `extra` | dict | Other useful fields from DPD, such as the country the parcel was sent from or the number of parcels in the shipment; which ones depends on your country. `{}` when there are none. [API fields](docs/api-fields.md) lists every field and what we do with it. Kept out of the recorder database |

`raw` will be removed in a later major version, so move your dashboards and
automations to `extra` ([announcement](https://github.com/orgs/ha-parcel-integrations/discussions/83)).
Home Assistant shows a message under **Settings → System → Repairs** when an
automation or script seems to read `raw`. It does not check dashboards, template
sensors and custom cards.

### Next expected update

The diagnostic **Next expected update** sensor estimates when the next automatic refresh is due, so a dashboard can tell current data from a stalled integration. It is unknown when polling is disabled or before the first successful poll; allow a small grace period, since the time is an estimate.

## Parcel status reference

`status` on every parcel is one of the canonical `ParcelStatus` values
below. Use these in your automations rather than DPD's raw description
strings — the raw value stays available on `raw_status` for power
users.

| `status` | Meaning | DPD raw description that maps here |
|---|---|---|
| `registered` | DPD knows about the label but the parcel is not yet in transit | `ORDER_CREATED` |
| `in_transit` | Picked up; somewhere in DPD's network | `PARCEL_HANDED`, `IN_TRANSIT`, `AT_DELIVERY_CENTER`, `UNSUCCESSFUL_DELIVERY_ATTEMPT` |
| `out_for_delivery` | On the delivery vehicle today | `PARCEL_OUT_FOR_DELIVERY` |
| `at_pickup_point` | Arrived at the ParcelShop, ready to collect | `AVAILABLE_FOR_COLLECTION` |
| `delivered` | Handed over (mailbox, recipient, neighbour, picked up) | `DELIVERED` |
| `returning` | Failed delivery, on the way back to the sender | `RETURN_TO_SENDER` |
| `problem` | Carrier reports an exception, intervention, or other issue | (not yet observed) |
| `unknown` | Raw description we have not mapped yet | anything else — logged once at warning level with a ready-to-paste issue link so it can be added to the map |

For Germany the status follows the furthest of the five daily steps DPD lists
for the parcel (data handed over is `registered`, on the road and at the depot
are `in_transit`, in delivery is `out_for_delivery`, delivered is `delivered`).
Where DPD shows no steps, a list line reading "Auftragsdaten übermittelt",
"Unterwegs", "Paket unterwegs", "Im Paketzustellzentrum" or "In Zustellung" (with or without a day after it) decides, and the three in-transit lines also count while only the first step is
filled in. A parcel in delivery gets that day as its expected delivery
day, from the in-delivery step or, when DPD leaves the steps empty, from the
day in the list line.
A parcel on its way back to the sender is `returning` even once it is delivered
back to them, so it never fires the delivered event.

## Events

The coordinator fires events on the HA event bus when something
interesting happens to a parcel, so automations can react without
polling per-parcel sensors.

| Event | When | Payload |
|---|---|---|
| `dpd_parcel_registered` | A new barcode appears in the active list | The full parcel dict (see the table above) |
| `dpd_parcel_status_changed` | A known barcode's canonical `status` value changes, except the final hop to delivered | Same payload plus `old_status` and `new_status` |
| `dpd_parcel_delivered` | An incoming parcel is delivered | The full parcel dict |
| `dpd_parcel_delivery_time_changed` | A known barcode's expected delivery time changes to a new value | Same payload plus `old_planned_from`, `new_planned_from`, `old_planned_to`, `new_planned_to` |
| `dpd_outgoing_parcel_status_changed` | A known **outgoing** parcel (something you sent) changes status, except the final hop to delivered | Same payload plus `old_status` and `new_status` |
| `dpd_outgoing_parcel_delivered` | An outgoing parcel reaches the recipient | The full parcel dict |

Every payload also carries a `device_id` identifying the DPD account the
parcel belongs to, so automations can tell two accounts apart.

Events do not fire for parcels that were already in your account when HA first started.

If you build automations in the UI, these same events are also available
as no-code **device triggers** (**Settings → Automations → Create → Add
trigger → Device**), scoped to the selected account's device. The raw
events above are there for templates and YAML automations.

See [`examples/automations/`](examples/automations/) for ready-to-paste
event-driven automations, or the
[parcel aggregator](https://github.com/ha-parcel-integrations/ha-parcel-aggregator)
for a carrier-agnostic re-emit layer that fires
`parcel_aggregator_parcel_*` events covering every installed carrier
in one go.

## Actions

### `dpd.track_parcel`

Adds a parcel to your myDPD account by its 14-digit parcel number, the same as
adding it in the myDPD app. The integration then refreshes and follows it like
every other parcel on the account. Handy for a parcel the account did not pick
up by itself, from a dashboard button or from an automation that reads the
number out of a shipping e-mail.

| Field | Required | Description |
|---|---|---|
| `tracking_code` | yes | The DPD parcel number. Spaces are ignored. |
| `config_entry_id` | no | The DPD account to add it to. Only needed when more than one is set up. |
| `contents` | no | What is in the parcel, in your own words. |

```yaml
action: dpd.track_parcel
data:
  tracking_code: "0123 4567 8901 23"
```

The action waits for the refresh and fails with a clear message when DPD does
not know the number, or answers without the parcel turning up on the account.
A parcel that is already on the account is left alone.

It works for accounts that sign in with the myDPD app login (the Netherlands
and the other countries on DPD's shared myDPD backend) and for **DPD Germany**.
Confirmed on live DPD Netherlands and DPD Germany parcels; the other
shared-backend countries use the same call as NL but have not been seen doing it
yet. Austria, Poland and the UK MyDPD app have no way to add a parcel by number
that this integration knows of, so the action refuses them.

### `dpd.update_contents`

Sets what is in a parcel, in your own words, for any account. An empty or missing
`contents` clears it. With several accounts it goes to every account that lists the
code, or to the one named by `config_entry_id` (needed when none lists it yet).

| Field | Required | Description |
|---|---|---|
| `tracking_code` | yes | The parcel's tracking code. |
| `contents` | no | What is in the parcel; empty clears it. |
| `config_entry_id` | no | The DPD account to store it for. |

## Examples

Ready-to-paste automations and dashboard cards live in [`examples/`](examples/).

### Community Lovelace cards

Third-party cards that work with this integration's sensors:

- [jonisnet/ha-parcel-card](https://github.com/jonisnet/ha-parcel-card)
- [klaptafel/ha-package-tracker-card](https://github.com/klaptafel/ha-package-tracker-card)

## Debugging

To capture the raw DPD API response (useful when reporting a bug or helping map the shipment object structure), enable debug logging for the integration:

1. Add this to your `configuration.yaml`:
   ```yaml
   logger:
     default: warning
     logs:
       custom_components.dpd: debug
   ```
2. Restart Home Assistant.
3. Wait for the next poll cycle (or reload the integration from **Settings → Devices & Services → DPD → ⋮ → Reload**).
4. Open **Settings → System → Logs**, filter for `dpd`, and copy the `DPD raw parcels payload: ...` line into your bug report or message to the maintainer.

The raw payload is only logged when there is at least one incoming or outgoing shipment.

## Troubleshooting

| Symptom | Likely cause |
|---------|--------------|
| `invalid_auth` error during setup | Wrong email or password |
| `captcha` error during setup, or a captcha warning in the log | DPD Germany is asking for a captcha at login. Sign in once at dpd.com in your browser, then try again |
| `cannot_connect` error during setup | DPD API is unreachable; check your network |
| Re-authentication prompt appears | DPD session expired and could not be refreshed silently; log in again. For Germany: DPD kept rejecting the stored login for two hours or more |
| Sensors not updating | Check **Settings → System → Logs** for `dpd` entries |

## Related integrations

This integration is part of [**ha-parcel-integrations**](https://ha-parcel-integrations.github.io/) — a family of
parcel-carrier integrations that all publish the same canonical parcel format,
statuses and events.

- [**Parcel Aggregator**](https://github.com/ha-parcel-integrations/ha-parcel-aggregator) rolls every installed carrier
  up into one set of sensors.
- Browse [the organisation](https://ha-parcel-integrations.github.io/) for the current list of supported carriers.

## Disclaimer

This is an independent, community-built project. It is not affiliated with, endorsed by, sponsored by, or supported by DPD, Home Assistant, or any other third party referenced in this project. Please don't contact DPD for support with this integration.

All third-party trademarks, trade names, product names, logos, and other brand assets are the property of their respective owners. References to them are solely to identify the relevant carrier or service and do not imply affiliation, sponsorship, or endorsement. Nothing in this project grants or implies any licence or right to use third-party brand assets.

This integration may rely on public, unofficial, or undocumented carrier interfaces, accessed with your own account or API key where required. These may change or be withdrawn without notice and may be subject to DPD's terms. Data is sent only to DPD's own services or those of its group; this project operates no servers of its own. You are responsible for ensuring that your use complies with applicable law and those terms. Use is at your own risk; see the [licence](LICENSE) for warranty limitations.

## Contributing

Pull requests and issues are welcome. Please open an issue before submitting a large change.

## License

MIT

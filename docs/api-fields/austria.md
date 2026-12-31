# API fields: Austria

> The `extra` attribute is not in the integration yet. This list shows what it
> will hold.

## Top level

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `id` | not confirmed | no | – | An internal id of the account |
| `parcelno` | string | no | `barcode`, `url` | Already in `barcode` |
| `parcel_name` | not confirmed | no | – | A name you typed yourself |
| `type` | string: `inc`, `send`, `ret` | no | `status` | Already in `status` |
| `verified` | boolean | no | – | No known use outside the carrier |
| `consignee_name1` | not confirmed | no | `receiver` | Personal |
| `consignee_addr_postcode` | not confirmed | no | – | Personal |
| `consignee_addr_city` | not confirmed | no | – | Personal |
| `consignee_addr_street` | not confirmed | no | – | Personal |
| `consignee_addr_country` | not confirmed | `destination_country` | – | The country the parcel goes to |
| `consignee_company_name` | not confirmed | no | – | Personal |
| `sender_name1` | not confirmed | no | `sender` | Personal |
| `sender_company_name` | not confirmed | no | – | Personal |
| `sender_addr_country` | not confirmed | `origin_country` | – | The country the parcel comes from |
| `sender_addr_postcode` | not confirmed | no | – | Personal |
| `sender_addr_city` | not confirmed | no | – | Personal |
| `sender_addr_street` | not confirmed | no | – | Personal |
| `sender_cust_no` | not confirmed | no | – | Personal |
| `plz` | not confirmed | no | – | Personal |
| `city` | not confirmed | no | – | Personal |
| `gkz` | not confirmed | no | – | Personal |
| `cusr_id` | not confirmed | no | – | Personal |
| `cincoming_id` | not confirmed | no | – | Personal |
| `verifiedPlz` | not confirmed | no | – | Personal |
| `dstCoords` | not confirmed | no | – | Personal |
| `lstCoords` | not confirmed | no | – | Personal |
| `order_status` | not confirmed | no | – | No known use outside the carrier |
| `date_created` | not confirmed | `created_at` | – | When the parcel was created |

## `lifecycle`

An object: the status of the parcel.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `lifecycle.state` | number (stage 0 to 5) | no | `status`, `delivered` | Already in `status` |
| `lifecycle.state_info` | string (German sentence) | no | `raw_status` | Already in `raw_status` |
| `lifecycle.stateV` | number | no | – | No known use outside the carrier |
| `lifecycle.predict` | not confirmed | no | `planned_from`, `planned_to` | Only filled while out for delivery |
| `lifecycle.deliver_date` | not confirmed | no | `delivered_at` | Already in `delivered_at` |
| `lifecycle.isRetoure` | boolean | no | `status` | Already in `status` |
| `lifecycle.isShopRetoure` | boolean | no | `status` | Already in `status` |
| `lifecycle.receiver` | not confirmed | no | – | Personal |
| `lifecycle.hideInfo` | not confirmed | no | – | No known use outside the carrier |
| `lifecycle.lang` | string | no | – | No known use outside the carrier |

## `lifecycle.entries[]`

A list of objects: every scan.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `lifecycle.entries[].datetime` | string (14 digits) | no | `delivered_at`, `history` | Already in `delivered_at` |
| `lifecycle.entries[].type` | string | no | – | No known use outside the carrier |
| `lifecycle.entries[].depot` | not confirmed | no | – | No known use outside the carrier |
| `lifecycle.entries[].depotData` | list of string | no | – | No known use outside the carrier |

## `lifecycle.entries[].state`

An object: the status at that scan.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `lifecycle.entries[].state.value` | number | no | – | No known use outside the carrier |
| `lifecycle.entries[].state.name` | string | no | `status`, `history` | Already in `status` |
| `lifecycle.entries[].state.additionalInfo` | string | no | – | An internal code; its values are not all known |
| `lifecycle.entries[].state.text` | string | no | `raw_status`, `history` | Already in `raw_status` |
| `lifecycle.entries[].state.textShort` | string | no | – | No known use outside the carrier |
| `lifecycle.entries[].state.infoType` | not confirmed | no | `status` | Already in `status` |
| `lifecycle.entries[].state.infoData` | not confirmed | no | `status` | Can name a neighbour or shop |

## `state`

An object: account bookkeeping, not the parcel status.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `state.delivered` | boolean | no | – | No known use outside the carrier |
| `state.statusMessage` | string | no | – | Personal |
| `state.state` | not confirmed | no | – | No known use outside the carrier |
| `state.delivery_times` | list of strings | no | – | Your standing delivery preference, not a time for this parcel |

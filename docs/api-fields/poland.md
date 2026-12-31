# API fields: Poland

> The `extra` attribute is not in the integration yet. This list shows what it
> will hold.

## Top level

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `waybill` | not confirmed | no | `barcode`, `url` | Already in `barcode` |
| `planned_delivery_date` | not confirmed | no | `planned_from`, `planned_to` | Already in `planned_from` |
| `is_manageable` | not confirmed | no | – | No known use outside the carrier |

## `main_status`

An object: the latest status.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `main_status.status` | not confirmed | no | `status`, `raw_status`, `delivered` | Already in `status` |
| `main_status.date` | not confirmed | no | `delivered_at` | Already in `delivered_at` |
| `main_status.create_time` | not confirmed | no | `delivered_at` | Already in `delivered_at` |
| `main_status.createTime` | not confirmed | no | `delivered_at` | Already in `delivered_at` |

## `delivery`

An object: delivery details.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `delivery.planned_delivery_date` | not confirmed | no | `planned_from`, `planned_to` | Already in `planned_from` |
| `delivery.delivered_datetime` | not confirmed | no | `delivered_at` | Already in `delivered_at` |
| `delivery.courier_name` | not confirmed | no | – | Personal |
| `delivery.courier_phone` | not confirmed | no | – | Personal |

## `statuses[]`

A list of objects: every status.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `statuses[].date` | not confirmed | no | `history` | Already in `history` |
| `statuses[].status` | not confirmed | no | `history` | Already in `history` |

## `sender`

An object: the sender.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `sender.name` | not confirmed | no | `sender` | Personal |
| `sender.company` | not confirmed | no | `sender` | Already in `sender` |
| `sender.address` | not confirmed | no | – | Personal |

## `delivery_point`

An object: a position.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `delivery_point.latitude` | not confirmed | no | – | A live or personal position |
| `delivery_point.longitude` | not confirmed | no | – | A live or personal position |

## `user_actions[]`

A list of objects: what can be done.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `user_actions[].code` | not confirmed | no | – | No known use outside the carrier |
| `user_actions[].validation_token` | not confirmed | no | – | Opens something or gives access |

## `mps`

An object: a shipment of several parcels.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `mps.current_parcel_number` | not confirmed | no | – | No known use outside the carrier |
| `mps.parcels_count` | not confirmed | `parcel_count` | – | Number of parcels in the shipment |

## `mps.parcels[]`

A list of objects: the other parcels.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `mps.parcels[].waybill` | not confirmed | no | – | Codes of the other parcels |

# API fields: Germany

> The `extra` attribute is not in the integration yet. This list shows what it
> will hold.

## Top level

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `barcode` | string | no | `barcode`, `url` | Already in `barcode` |
| `label` | string | no | – | A name you typed yourself |
| `status_sentence` | string (German sentence) | no | `status`, `raw_status`, `delivered` | Already in `status` |
| `status_icon` | number | no | `status` | Already in `status` |
| `detail_icon` | not confirmed | no | `status` | Already in `status` |
| `tab` | string: `incoming`, `sending`, `returning` | no | `status` | Already in `status` |
| `weight_text` | string | no | `weight` | Already in `weight` |
| `flow_type` | string | no | – | The carrier's own code; its values are not known well enough to tell the direction |
| `ucid` | string | no | – | An internal parcel id of the account |

## `slots[]`

A list of objects: the milestones of the parcel.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `slots[].slot` | string | no | `status`, `pickup`, `history` | Already in `status` |
| `slots[].text` | string | no | `status`, `pickup`, `history` | Already in `status` |
| `slots[].date` | string (date) | no | `planned_from`, `planned_to`, `delivered_at`, `history` | Already in `planned_from` |

# API fields: Germany

The carrier sends a web page here, not a data record. The integration reads the
page and builds this record itself, so no field arrives unasked and nothing is
logged about unknown fields.

## Top level

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `barcode` | string | no | `barcode`, `url` | Already in `barcode` |
| `label` | string | no | – | A name you typed yourself |
| `status_sentence` | string (German sentence) | no | `status`, `raw_status`, `delivered` | Already in `status` |
| `status_icon` | number | no | `status` | Already in `status` |
| `detail_icon` | not confirmed | no | `status` | Already in `status` |
| `tab` | string: `incoming`, `sending`, `returning` | `direction` | `status` | Whether you receive or send the parcel |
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

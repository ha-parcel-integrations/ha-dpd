# API fields: Netherlands and other countries

> The `extra` attribute is not in the integration yet. This list shows what it
> will hold.

## Top level

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `parcelNumber` | string | no | `barcode`, `url` | Already in `barcode` |
| `shipmentId` | string | no | – | No known use outside the carrier |
| `shipmentOriginalCode` | string | no | – | An internal sender code |
| `senderName` | string | no | `sender` | Already in `sender` |
| `deliveryDate` | string (date) | no | `planned_from`, `planned_to`, `delivered_at` | Already in `planned_from` |
| `deliveryTimeFrom` | string, a time of day | no | `planned_from` | Already in `planned_from` |
| `deliveryTimeTo` | string, a time of day | no | `planned_to` | Already in `planned_to` |
| `fmpRedirectionPossibility` | boolean | `fmp_redirection_possibility` | – | Whether the parcel can still be redirected |
| `refused` | boolean | `refused` | – | Whether the parcel was refused |
| `returning` | boolean | `returning` | – | Whether the parcel is on its way back |
| `shipmentBUCode` | string | no | – | No known use outside the carrier |
| `shipmentType` | string | `shipment_type` | – | The kind of shipment |
| `weight` | number | no | `weight` | Already in `weight` |
| `parcels` | not confirmed | no | – | No filled value seen yet |
| `product` | string | no | – | An internal product code without known names |
| `parcelType` | string, such as `INCOMING` | `direction` | – | Whether the parcel is on its way to you or from you |
| `parcelSearchType` | string | no | – | No known use outside the carrier |
| `type` | string | no | – | No known use outside the carrier |
| `ratingModifiable` | boolean | no | – | No known use outside the carrier |
| `actionBoxStatus` | string | no | – | No known use outside the carrier |
| `customerReference1` | string | `order_reference` | – | The sender's order reference |
| `gttsZipCode` | string | no | – | Personal |
| `confirmation` | string | no | – | No known use outside the carrier |
| `digitalLabelAvailable` | boolean | no | – | No known use outside the carrier |
| `isPredictiveDate` | boolean | `is_predictive_date` | – | Whether the delivery date is a prediction |
| `parcelHistory` | not confirmed | no | – | A second event list that is not read; no filled value recorded |
| `parcelCode` | string | no | `url` | UK business unit only, from a second lookup for the tracking link |
| `plannedDeliveryFrom` | ISO 8601 string with offset | no | – | Not read; the planned window is already in `planned_from` |
| `plannedDeliveryTo` | ISO 8601 string with offset | no | – | Not read; the planned window is already in `planned_to` |

## `status`

An object: the latest status.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `status.status` | number | no | – | No known use outside the carrier |
| `status.description` | string, such as `DELIVERED` | no | `status`, `raw_status`, `delivered` | Already in `status` |
| `status.deliveryType` | string: `HOME`, `PARCELSHOP` | no | `pickup` | Already in `pickup` |
| `status.eventDateAndTime` | ISO 8601 string without offset | no | `delivered_at` | Already in `delivered_at` |
| `status.eventDateAndTimeZoneId` | string (time zone name) | no | `delivered_at` | Already in `delivered_at` |
| `status.city` | string | no | – | Where the last scan was, which at delivery is the receiver's town |
| `status.countryCode` | string (two letters) | `status_country` | – | Country of the latest status |
| `status.homeDelivery` | boolean | `home_delivery` | – | Whether the parcel is delivered to your home |

## `availableActions.FOLLOW_MY_PARCEL[]`

A list of objects: live tracking, on the day of delivery.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `availableActions.FOLLOW_MY_PARCEL[].hashcode` | string | no | – | Signs in to the live tracking page |
| `availableActions.FOLLOW_MY_PARCEL[].url` | string | no | – | Opens without signing in |
| `availableActions.FOLLOW_MY_PARCEL[].actionType` | string | no | – | No known use outside the carrier |
| `availableActions.FOLLOW_MY_PARCEL[].state` | string | no | – | No known use outside the carrier |
| `availableActions.FOLLOW_MY_PARCEL[].portal` | string | no | – | No known use outside the carrier |
| `availableActions.FOLLOW_MY_PARCEL[].authorized` | boolean | no | – | No known use outside the carrier |
| `availableActions.FOLLOW_MY_PARCEL[].isGreen` | boolean | no | – | No known use outside the carrier |

## `fmpDeliveryDateAndTime`

An object: the live delivery window, added from the Follow My Parcel service.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `fmpDeliveryDateAndTime.deliveryDate` | string (date) | no | `planned_from`, `planned_to` | Already in `planned_from` |

## `fmpDeliveryDateAndTime.timeRange`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `fmpDeliveryDateAndTime.timeRange.from` | string, `HH:MM:SS` | no | `planned_from` | Already in `planned_from` |
| `fmpDeliveryDateAndTime.timeRange.to` | string, `HH:MM:SS` | no | `planned_to` | Already in `planned_to` |

## `dimensions`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `dimensions.length` | number | no | `dimensions` | Already in `dimensions` |
| `dimensions.width` | number | no | `dimensions` | Already in `dimensions` |
| `dimensions.height` | number | no | `dimensions` | Already in `dimensions` |

## `sender`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `sender.senderId` | string | no | – | An account number |
| `sender.name` | string | no | – | Personal |
| `sender.companyName` | not confirmed | no | – | Personal |
| `sender.emailAddress` | not confirmed | no | – | Personal |
| `sender.phoneNumber` | not confirmed | no | – | Personal |
| `sender.senderLogo` | not confirmed | no | – | No known use outside the carrier |

## `sender.address`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `sender.address.streetName` | string | no | – | Personal |
| `sender.address.zipCode` | string | no | – | Personal |
| `sender.address.city` | string | no | – | Personal |
| `sender.address.houseNumber` | not confirmed | no | – | Personal |
| `sender.address.doorCode` | not confirmed | no | – | Personal |
| `sender.address.additionalInformation` | not confirmed | no | – | Personal |
| `sender.address.door` | not confirmed | no | – | Personal |
| `sender.address.floor` | not confirmed | no | – | Personal |
| `sender.address.stairs` | not confirmed | no | – | Personal |
| `sender.address.typeOfRoad` | not confirmed | no | – | Personal |
| `sender.address.doorCode2` | not confirmed | no | – | Personal |
| `sender.address.interPhone` | not confirmed | no | – | Personal |
| `sender.address.additionalAddress` | not confirmed | no | – | Personal |
| `sender.address.building` | not confirmed | no | – | Personal |
| `sender.address.country` | string (two letters) | `origin_country` | – | The country the parcel was sent from |

## `receiver`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `receiver.companyName` | not confirmed | no | – | Personal |
| `receiver.emailAddress` | not confirmed | no | – | Personal |
| `receiver.phoneNumber` | not confirmed | no | – | Personal |
| `receiver.name` | string | no | `receiver`, `pickup_point` | Personal |

## `receiver.address`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `receiver.address.streetName` | string | no | – | Personal |
| `receiver.address.zipCode` | string | no | – | Personal |
| `receiver.address.city` | string | no | – | Personal |
| `receiver.address.houseNumber` | not confirmed | no | – | Personal |
| `receiver.address.doorCode` | not confirmed | no | – | Personal |
| `receiver.address.additionalInformation` | not confirmed | no | – | Personal |
| `receiver.address.door` | not confirmed | no | – | Personal |
| `receiver.address.floor` | not confirmed | no | – | Personal |
| `receiver.address.stairs` | not confirmed | no | – | Personal |
| `receiver.address.typeOfRoad` | not confirmed | no | – | Personal |
| `receiver.address.doorCode2` | not confirmed | no | – | Personal |
| `receiver.address.interPhone` | not confirmed | no | – | Personal |
| `receiver.address.additionalAddress` | not confirmed | no | – | Personal |
| `receiver.address.building` | not confirmed | no | – | Personal |
| `receiver.address.country` | string (two letters) | `destination_country` | – | The country the parcel goes to |

## `receiver.geoPosition`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `receiver.geoPosition.lat` | number | no | – | A live or personal position |
| `receiver.geoPosition.lon` | number | no | – | A live or personal position |

## `currentPosition`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `currentPosition.lat` | number | no | – | A live or personal position |
| `currentPosition.lon` | number | no | – | A live or personal position |

## `pickupPass`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `pickupPass.qrCode` | not confirmed | no | – | Opens something or gives access |
| `pickupPass.available` | boolean | `pickup_pass_available` | – | Whether a pickup pass is available |
| `pickupPass.idCheck` | boolean | `id_check_required` | – | Whether ID is checked at collection |

## `pickupPassLocker`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `pickupPassLocker.pinCode` | not confirmed | no | – | Opens something or gives access |

## `pickupPassLocker.datamatrix`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `pickupPassLocker.datamatrix.datamatrixValue` | not confirmed | no | – | Opens something or gives access |
| `pickupPassLocker.datamatrix.datamatrixAvailable` | boolean | no | – | No known use outside the carrier |
| `pickupPassLocker.datamatrix.pinCodeValue` | not confirmed | no | – | Opens something or gives access |

## `pickupPassParcelShop`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `pickupPassParcelShop.pinCode` | not confirmed | no | – | Opens something or gives access |
| `pickupPassParcelShop.securedPickupPass` | not confirmed | no | – | Opens something or gives access |
| `pickupPassParcelShop.idCheck` | boolean | no | – | No known use outside the carrier |

## `pickupPassParcelShop.standardPickupPass`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `pickupPassParcelShop.standardPickupPass.qrCode` | not confirmed | no | – | Opens something or gives access |
| `pickupPassParcelShop.standardPickupPass.qrCodeAvailable` | boolean | no | – | No known use outside the carrier |

## `shipperVoucherLogo`

An object.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `shipperVoucherLogo.shipperLogo` | not confirmed | no | – | No known use outside the carrier |

## `parcelEvents[]`

A list of objects: every scan. Turn on the parcel history option to get these as
the `history` attribute.

| Field | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|
| `parcelEvents[].time` | string | no | `history` | Already in `history` |
| `parcelEvents[].date` | string | no | `history` | Already in `history` |
| `parcelEvents[].translation` | not confirmed | no | – | No known use outside the carrier |
| `parcelEvents[].country` | string | no | – | No known use outside the carrier |
| `parcelEvents[].buShortName` | string | no | – | No known use outside the carrier |
| `parcelEvents[].depotCountry` | string | no | – | No known use outside the carrier |
| `parcelEvents[].pudoType` | not confirmed | no | – | No known use outside the carrier |
| `parcelEvents[].city` | string | no | – | No known use outside the carrier |
| `parcelEvents[].eventType` | string | no | `history` | Already in `history` |
| `parcelEvents[].eventTypeText` | string | no | `history` | Already in `history` |
| `parcelEvents[].pudoId` | not confirmed | no | – | No known use outside the carrier |
| `parcelEvents[].podUrl` | not confirmed | no | – | Opens without signing in |

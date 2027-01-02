# API fields: United Kingdom (app)

## Top level

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `alignedDepotCode` | `alignedDepotCode` | string | no | – | No known use outside the carrier |
| `alignedDepotName` | `alignedDepotName` | string | no | – | No known use outside the carrier |
| `businessUnit` | `businessUnit` | number | no | – | No known use outside the carrier |
| `callingCardNumber` | `callingCardNumber` | not confirmed | no | – | Personal |
| `canCollectParcel` | `canCollectParcel` | boolean | no | – | Its exact meaning is not confirmed |
| `collectFromDepotDiaryDate` | `collectFromDepotDiaryDate` | not confirmed | `collect_from_depot_date` | – | Date booked to collect from the depot |
| `collectedFromShop` | `collectedFromShop` | boolean | `collected_from_shop` | – | Whether the parcel was collected from a shop |
| `collectionCode` | `collectionCode` | not confirmed | no | – | Opens something or gives access |
| `collectionCodeDisplay` | `collectionCodeDisplay` | not confirmed | no | – | Opens something or gives access |
| `collectionDate` | `collectionDate` | string | `collection_date` | – | When the parcel was collected from the sender |
| `collectionOnDeliveryCode` | `collectionOnDeliveryCode` | not confirmed | no | – | Opens something or gives access |
| `collectionOnDeliveryName` | `collectionOnDeliveryName` | not confirmed | no | – | Personal |
| `consignmentCode` | `consignmentCode` | string | no | – | No known use outside the carrier |
| `consignmentNumber` | `consignmentNumber` | string | `consignment_number` | – | Shipment number the parcel belongs to |
| `consumerPreference` | `consumerPreference` | not confirmed | no | – | Personal |
| `consumerShipmentDetails` | `consumerShipmentDetails` | not confirmed | no | – | Personal |
| `consumerShipmentId` | `consumerShipmentId` | not confirmed | no | – | Personal |
| `consumerTrackingShortCode` | `consumerTrackingShortCode` | string | no | – | Opens something or gives access |
| `container` | `container` | not confirmed | no | – | No known use outside the carrier |
| `customerImageLogo` | `customerImageLogo` | string | no | – | Opens without signing in |
| `customerTargetDate` | `customerTargetDate` | string | no | – | No known use outside the carrier |
| `deliveredToConsumer` | `deliveredToConsumer` | boolean | no | `status`, `delivered` | Already in `status` |
| `deliveryAttempts` | `deliveryAttempts` | string | `delivery_attempts` | – | Delivery attempts, as counted by the carrier |
| `deliveryBusinessUnit` | `deliveryBusinessUnit` | number | no | – | No known use outside the carrier |
| `depotTargetDate` | `depotTargetDate` | string | no | – | No known use outside the carrier |
| `estimatedDeliveryActionCode` | `estimatedDeliveryActionCode` | not confirmed | no | – | No known use outside the carrier |
| `estimatedDeliveryDate` | `estimatedDeliveryDate` | not confirmed | no | `planned_from`, `planned_to` | Already in `planned_from` |
| `estimatedDeliveryEndTime` | `estimatedDeliveryEndTime` | string | no | `planned_to` | Already in `planned_to` |
| `estimatedDeliveryStartTime` | `estimatedDeliveryStartTime` | string | no | `planned_from` | Already in `planned_from` |
| `estimatedInstructions` | `estimatedInstructions` | string | no | – | Personal |
| `etaEtaTime` | `etaEtaTime` | string | `eta_time` | – | Expected arrival time |
| `eventLatestDisplayPosition` | `eventLatestDisplayPosition` | string | no | – | No known use outside the carrier |
| `eventLatestPosition` | `eventLatestPosition` | string | no | – | No known use outside the carrier |
| `goodsDescription` | `goodsDescription` | not confirmed | no | – | Personal |
| `goodsValue` | `goodsValue` | string | `goods_value` | – | Declared value of the goods |
| `hubGirth` | `hubGirth` | string | `hub_girth` | – | Girth as measured at the hub; the unit is not known |
| `hubLength` | `hubLength` | string | `hub_length` | – | Length as measured at the hub; the unit is not known |
| `idOnDeliveryRequiredName` | `idOnDeliveryRequiredName` | not confirmed | no | – | No known use outside the carrier |
| `investigationNotes` | `investigationNotes` | not confirmed | no | – | Personal |
| `invoiceDate` | `invoiceDate` | string | no | – | No known use outside the carrier |
| `issueDetails` | `issueDetails` | not confirmed | no | – | No known use outside the carrier |
| `ivrStatusCode` | `ivrStatusCode` | string | no | – | No known use outside the carrier |
| `labelSentMethod` | `labelSentMethod` | string | no | – | No known use outside the carrier |
| `lastConfirmDate` | `lastConfirmDate` | string | no | – | No known use outside the carrier |
| `lastConfirmDepot` | `lastConfirmDepot` | string | no | – | No known use outside the carrier |
| `lastInstructionDate` | `lastInstructionDate` | string | no | – | No known use outside the carrier |
| `messageActionCode` | `messageActionCode` | not confirmed | no | – | No known use outside the carrier |
| `messageResponseCode` | `messageResponseCode` | not confirmed | no | – | No known use outside the carrier |
| `notificationFromCustomerData` | `notificationFromCustomerData` | boolean | no | – | No known use outside the carrier |
| `outOfHomeType` | `outOfHomeType` | not confirmed | `out_of_home_type` | – | Kind of out-of-home delivery |
| `packagingDescription` | `packagingDescription` | not confirmed | `packaging_description` | – | Description of the packaging |
| `parcelCode` | `parcelCode` | string | no | `barcode`, `url` | Already in `barcode` |
| `parcelNumber` | `parcelNumber` | string | no | `barcode` | Already in `barcode` |
| `parcelStatusInfo` | `parcelStatusInfo` | not confirmed | no | – | No known use outside the carrier |
| `parcelStatusType` | `parcelStatusType` | number | no | `status` | Already in `status` |
| `parcelTypeName` | `parcelTypeName` | string | `parcel_type` | – | Kind of parcel |
| `parcelsCollectedOnDelivery` | `parcelsCollectedOnDelivery` | not confirmed | no | – | No known use outside the carrier |
| `parcelsDeliveredOnDelivery` | `parcelsDeliveredOnDelivery` | not confirmed | no | – | No known use outside the carrier |
| `partnerRef` | `partnerRef` | not confirmed | no | – | No known use outside the carrier |
| `perishableDate` | `perishableDate` | not confirmed | `perishable_date` | – | Date the contents perish |
| `perishableReturnDate` | `perishableReturnDate` | not confirmed | no | – | No known use outside the carrier |
| `pickupAvailable` | `pickupAvailable` | boolean | no | `status` | Already in `status` |
| `pickupAvailableDescription` | `pickupAvailableDescription` | not confirmed | `pickup_available_description` | – | Explanation of whether collection is possible |
| `pickupCollectionRequest` | `pickupCollectionRequest` | not confirmed | no | – | No known use outside the carrier |
| `pickupExpiryDate` | `pickupExpiryDate` | not confirmed | `pickup_deadline` | – | Last day to collect |
| `pickupLocationCode` | `pickupLocationCode` | not confirmed | no | `pickup_point` | Already in `pickup_point` |
| `pickupStatus` | `pickupStatus` | not confirmed | `pickup_status` | – | State of the collection |
| `pickupType` | `pickupType` | not confirmed | `pickup_type` | – | Kind of collection |
| `pickupValueGoods` | `pickupValueGoods` | string | no | – | No known use outside the carrier |
| `reconsignedConsignmentCode` | `reconsignedConsignmentCode` | not confirmed | `reconsigned_consignment_code` | – | New shipment number after re-consignment |
| `reconsignedParcelCode` | `reconsignedParcelCode` | not confirmed | `reconsigned_parcel_code` | – | New parcel number after re-consignment |
| `relabelledAsDisplayParcelCode` | `relabelledAsDisplayParcelCode` | not confirmed | no | – | No known use outside the carrier |
| `relabelledAsParcelCode` | `relabelledAsParcelCode` | not confirmed | `relabelled_as_parcel_code` | – | New parcel number after relabelling |
| `relabelledFromDisplayParcelCode` | `relabelledFromDisplayParcelCode` | not confirmed | no | – | No known use outside the carrier |
| `relabelledFromParcelCode` | `relabelledFromParcelCode` | not confirmed | `relabelled_from_parcel_code` | – | Old parcel number before relabelling |
| `relatedParcels` | `relatedParcels` | not confirmed | no | – | No known use outside the carrier |
| `serialNumber` | `serialNumber` | not confirmed | no | – | Personal |
| `serviceEndTime` | `serviceEndTime` | string | `service_end_time` | – | Latest delivery time of the service |
| `shipmentDate` | `shipmentDate` | string | `shipment_date` | – | The day the parcel was sent |
| `trackingStatusCurrent` | `trackingStatusCurrent` | string | no | `raw_status`, `status` | Already in `raw_status` |
| `transferToAgent` | `transferToAgent` | boolean | `transfer_to_agent` | – | Whether the parcel is handed to an agent |
| `undelivered` | `undelivered` | boolean | no | `status` | Already in `status` |

## `claimInfomation`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `claimInfomation.goodsDescription` | `goodsDescription` | not confirmed | no | – | Personal |
| `claimInfomation.goodsValue` | `goodsValue` | number | no | – | No known use outside the carrier |
| `claimInfomation.packagingDescription` | `packagingDescription` | not confirmed | no | – | No known use outside the carrier |

## `collectionDetails.address`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `collectionDetails.address.countryCode` | `countryCode` | string | `origin_country` | – | The country the parcel was sent from |
| `collectionDetails.address.countryName` | `countryName` | string | no | – | No known use outside the carrier |
| `collectionDetails.address.county` | `county` | not confirmed | no | – | Personal |
| `collectionDetails.address.locality` | `locality` | not confirmed | no | – | Personal |
| `collectionDetails.address.organisation` | `organisation` | string | no | – | Personal |
| `collectionDetails.address.postcode` | `postcode` | string | no | – | Personal |
| `collectionDetails.address.property` | `property` | string | no | – | Personal |
| `collectionDetails.address.street` | `street` | string | no | – | Personal |
| `collectionDetails.address.town` | `town` | string | no | – | Personal |

## `consumer.image[]`

A list of objects.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `consumer.image[].imageCaption` | `imageCaption` | string | no | – | No known use outside the carrier |
| `consumer.image[].imageKey` | `imageKey` | string | no | – | Personal |
| `consumer.image[].imageType` | `imageType` | string | no | – | No known use outside the carrier |

## `deliveryDepot`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `deliveryDepot.depotCode` | `depotCode` | string | no | – | No known use outside the carrier |
| `deliveryDepot.distanceToDelivery` | `distanceToDelivery` | not confirmed | no | – | No known use outside the carrier |
| `deliveryDepot.route` | `route` | not confirmed | no | – | No known use outside the carrier |

## `deliveryDetails.address`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `deliveryDetails.address.countryCode` | `countryCode` | string | `destination_country` | – | The country the parcel goes to |
| `deliveryDetails.address.countryName` | `countryName` | string | no | – | No known use outside the carrier |
| `deliveryDetails.address.county` | `county` | string | no | – | Personal |
| `deliveryDetails.address.locality` | `locality` | not confirmed | no | – | Personal |
| `deliveryDetails.address.organisation` | `organisation` | string | no | – | Personal |
| `deliveryDetails.address.postcode` | `postcode` | string | no | – | Personal |
| `deliveryDetails.address.property` | `property` | string | no | – | Personal |
| `deliveryDetails.address.street` | `street` | string | no | – | Personal |
| `deliveryDetails.address.town` | `town` | string | no | – | Personal |
| `deliveryDetails.address.addressPoint` | `addressPoint` | not confirmed | no | – | A live or personal position |

## `deliveryDetails.customsReceiverDetails`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `deliveryDetails.customsReceiverDetails.contactName` | `contactName` | string | no | – | Personal |
| `deliveryDetails.customsReceiverDetails.email` | `email` | not confirmed | no | – | Personal |
| `deliveryDetails.customsReceiverDetails.mobile` | `mobile` | string | no | – | Personal |

## `deliveryDetails`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `deliveryDetails.liability` | `liability` | boolean | `liability` | – | Whether liability cover applies |
| `deliveryDetails.liabilityValue` | `liabilityValue` | number | `liability_value` | – | Amount of liability cover |
| `deliveryDetails.numberOfParcels` | `numberOfParcels` | number | `parcel_count` | – | How many parcels the shipment has |
| `deliveryDetails.onRouteElectric` | `onRouteElectric` | boolean | `on_route_electric` | – | Whether an electric vehicle delivers it |
| `deliveryDetails.totalWeight` | `totalWeight` | number | no | `weight` | Already in `weight` |
| `deliveryDetails.vatNumber` | `vatNumber` | not confirmed | no | – | Personal |
| `deliveryDetails.verifiedWeight` | `verifiedWeight` | number | no | `weight` | Already in `weight` |

## `deliveryDetails.notificationDetails`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `deliveryDetails.notificationDetails.contactName` | `contactName` | string | no | – | Personal |
| `deliveryDetails.notificationDetails.email` | `email` | string | no | – | Personal |
| `deliveryDetails.notificationDetails.mobile` | `mobile` | string | no | – | Personal |

## `deliveryDetails.podDetails`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `deliveryDetails.podDetails.podDate` | `podDate` | string | no | `delivered_at` | Already in `delivered_at` |
| `deliveryDetails.podDetails.podDriverCode` | `podDriverCode` | string | no | – | Personal |
| `deliveryDetails.podDetails.podName` | `podName` | string | no | – | Personal |
| `deliveryDetails.podDetails.podNeighbour` | `podNeighbour` | not confirmed | no | – | Personal |
| `deliveryDetails.podDetails.podSafePlaceCode` | `podSafePlaceCode` | not confirmed | no | – | An internal code without known names |

## `duty`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `duty.adminFee` | `adminFee` | number | `duty_admin_fee` | – | Handling fee for import charges |
| `duty.adminFeeVat` | `adminFeeVat` | number | `duty_admin_fee_vat` | – | VAT on the handling fee |
| `duty.amount` | `amount` | number | `duty_amount` | – | Import charges to pay |
| `duty.dueDate` | `dueDate` | not confirmed | `duty_due_date` | – | Last day to pay import charges |
| `duty.dueSource` | `dueSource` | not confirmed | no | – | No known use outside the carrier |
| `duty.tax` | `tax` | number | `duty_tax` | – | Import tax |
| `duty.vat` | `vat` | number | `duty_vat` | – | Import VAT |

## `experience`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `experience.driverCompliment` | `driverCompliment` | not confirmed | no | – | No known use outside the carrier |
| `experience.notes` | `notes` | not confirmed | no | – | Personal |
| `experience.parcelCompliment` | `parcelCompliment` | not confirmed | no | – | No known use outside the carrier |
| `experience.parcelLike` | `parcelLike` | not confirmed | no | – | No known use outside the carrier |
| `experience.rating` | `rating` | not confirmed | no | – | No known use outside the carrier |

## `nextSteps`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `nextSteps.code` | `code` | string | no | – | No known use outside the carrier |
| `nextSteps.neighbourInstruction` | `neighbourInstruction` | string | no | – | Personal |
| `nextSteps.safePlace` | `safePlace` | not confirmed | no | – | Personal |

## `outForDeliveryDetails`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `outForDeliveryDetails.mapAvailable` | `mapAvailable` | boolean | `map_available` | – | Whether a live delivery map is available |
| `outForDeliveryDetails.outForDelivery` | `outForDelivery` | not confirmed | no | – | No known use outside the carrier |
| `outForDeliveryDetails.outForDeliveryDate[]` | `outForDeliveryDate[]` | string | no | – | No known use outside the carrier |

## `product`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `product.productCode` | `productCode` | string | no | – | No known use outside the carrier |
| `product.productDescription` | `productDescription` | string | `product_description` | – | The kind of item, such as a parcel |

## `rfiReason`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `rfiReason.rfiCarrierEmail` | `rfiCarrierEmail` | not confirmed | no | – | No known use outside the carrier |
| `rfiReason.rfiGroupCode` | `rfiGroupCode` | not confirmed | no | – | No known use outside the carrier |
| `rfiReason.rfiReasonDescription` | `rfiReasonDescription` | not confirmed | `information_request_reason` | – | Why more information is asked |
| `rfiReason.rfiReasonExplanation` | `rfiReasonExplanation` | not confirmed | `information_request_explanation` | – | Explanation of why more information is asked |
| `rfiReason.rfiWithCustomer` | `rfiWithCustomer` | boolean | `information_request_with_customer` | – | Whether the customer must answer a question |

## `service`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `service.serviceCode` | `serviceCode` | string | no | – | No known use outside the carrier |
| `service.serviceDescription` | `serviceDescription` | string | `service_name` | – | The delivery service, for example next day |

## `shipperDetails`

An object.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `shipperDetails.accountNumber` | `accountNumber` | string | no | – | Personal |
| `shipperDetails.customerDisplayName` | `customerDisplayName` | string | no | – | Personal |
| `shipperDetails.customerDisplayShortName` | `customerDisplayShortName` | string | no | – | Personal |
| `shipperDetails.organisation` | `organisation` | string | no | `sender` | Already in `sender` |
| `shipperDetails.shippingRef1` | `shippingRef1` | string | `shipping_ref_1` | – | First shipper reference |
| `shipperDetails.shippingRef2` | `shippingRef2` | string | `shipping_ref_2` | – | Second shipper reference |
| `shipperDetails.shippingRef3` | `shippingRef3` | not confirmed | `shipping_ref_3` | – | Third shipper reference |

## `events`

A list of objects: every scan, from a separate request. Turn on the parcel
history option to get these as the `history` attribute.

| Field | In `raw` as | Type | In `extra` as | Used by the integration for | Why |
|---|---|---|---|---|---|
| `events.eventCode` | not in it | not confirmed | no | `history` | Part of the separate event list, used for the history |
| `events.eventDate` | not in it | not confirmed | no | `history` | Part of the separate event list, used for the history |
| `events.eventText` | not in it | not confirmed | no | `history` | Free wording; only used to set the history status |
| `events.eventLocation` | not in it | not confirmed | no | – | Scan location in the separate event list |

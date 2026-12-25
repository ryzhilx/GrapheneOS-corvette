# Modified for PJX110 on 2026-12-24.
# Copyright (C) 2025 The LineageOS Project
# SPDX-License-Identifier: Apache-2.0
ifeq ($(OFFICIAL_BUILD),true)
$(error pjx110 has no official OTA channel)
endif

$(call inherit-product, $(SRC_TARGET_DIR)/product/core_64_bit_only.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/full_base_telephony.mk)
$(call inherit-product, device/oneplus/corvette/device.mk)

PRODUCT_COPY_FILES += device/sample/etc/apns-full-conf.xml:$(TARGET_COPY_OUT_PRODUCT)/etc/apns-conf.xml

PRODUCT_NAME := pjx110
PRODUCT_DEVICE := corvette
PRODUCT_MANUFACTURER := OnePlus
PRODUCT_BRAND := OnePlus
PRODUCT_MODEL := PJX110

PRODUCT_NAME_FOR_ATTESTATION := PJX110
PRODUCT_DEVICE_FOR_ATTESTATION := OP5D06L1

# PJX110 stock ODM requires remote provisioning for NXP StrongBox only.
PRODUCT_ODM_PROPERTIES += remote_provisioning.strongbox.rkp_only=true

# PJX110 Consumer IR
PRODUCT_PACKAGES += \
    android.hardware.ir-service.oplus

PRODUCT_COPY_FILES += \
    frameworks/native/data/etc/android.hardware.consumerir.xml:$(TARGET_COPY_OUT_ODM)/etc/permissions/android.hardware.consumerir.xml

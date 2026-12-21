# Modified for PJX110 on 2026-12-21.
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

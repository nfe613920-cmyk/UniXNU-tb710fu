## @file
# Copyright (c) 2011 - 2022, ARM Limited. All rights reserved.
# Copyright (c) 2014, Linaro Limited. All rights reserved.
# Copyright (c) 2015 - 2020, Intel Corporation. All rights reserved.
# Copyright (c) 2018, Bingxing Wang. All rights reserved.
# Copyright (c) Microsoft Corporation.
# SPDX-License-Identifier: BSD-2-Clause-Patent
#
# TB520FU (lapis, SM8650 8-core) source-only UEFI overlay derived from
# UniXNU-tb710fu and uefi-sheng@66421cb7.
##

[Defines]
  PLATFORM_NAME                  = tb520fu
  PLATFORM_GUID                  = 7E4B2D81-3C9A-4E12-8F55-520F001A9151
  PLATFORM_VERSION               = 0.1
  DSC_SPECIFICATION              = 0x00010005
  OUTPUT_DIRECTORY               = Build/tb520fuPkg
  SUPPORTED_ARCHITECTURES        = AARCH64
  BUILD_TARGETS                  = RELEASE|DEBUG
  SKUID_IDENTIFIER               = DEFAULT
  FLASH_DEFINITION               = tb520fuPkg/tb520fu.fdf

  # These gates are intentionally closed. The source-only volume contains
  # no vendor clock driver, PMIC service, display driver, button driver or
  # firmware blobs.
  USE_CUSTOM_DISPLAY_DRIVER      = 0
  TB520FU_VENDOR_HW              = 0
  # Minimal UFS publish path (the stock Qualcomm IO/clock/UFS DXE chain only).
  TB520FU_ENABLE_UFS             = 0
  # Opt-in USB Host (XHCI) + Hardware RNG peripheral chain (requires TB520FU_ENABLE_UFS=1).
  TB520FU_ENABLE_USB             = 0
  SOC_TYPE                       = 2
  DEVICE_MODEL                   = 0
  ENABLE_SECUREBOOT              = 0

!if $(USE_CUSTOM_DISPLAY_DRIVER) != 0
  !error TB520FU source-only overlay does not implement vendor display initialization
!endif
!if $(TB520FU_VENDOR_HW) != 0
  !error TB520FU source-only overlay does not include qualified vendor hardware inputs
!endif
!if $(ENABLE_SECUREBOOT) != 0
  !error TB520FU overlay has no qualified UEFI Secure Boot key and policy inputs
!endif

# Lanai is the SM8650 platform.
!include LanaiPkg/LanaiPkg.dsc.inc

[PcdsFixedAtBuild]
  gArmTokenSpaceGuid.PcdSystemMemoryBase|0x80000000
  gArmPlatformTokenSpaceGuid.PcdCPUCoresStackBase|0xA760D000
  gArmPlatformTokenSpaceGuid.PcdCPUCorePrimaryStackSize|0x40000

  # TB520FU uses the full 8-core SM8650 (2x A520 + 5x A720 + 1x X4).
  gArmPlatformTokenSpaceGuid.PcdCoreCount|8

  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemManufacturer|"Lenovo"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemRetailModel|"TB520FU"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemModel|"Lenovo Yoga Tab Plus"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemRetailSku|"TB520FU"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemBoardModel|"TB520FU"

  # TB520FU native landscape panel geometry (Tianma/BOE NT36532 dual-DSI, 2944x1840).
  # Actual ABL stride/pixel format in cont_splash must be verified on live hardware.
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferWidth|2944
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferHeight|1840
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferColorDepth|32

  # Source-only baseline keeps XBL HOB scan disabled; opt-in --ufs mode enables
  # stock XBL HOBs (SchedulerInterface/InfoBlk/ShimLib) required by Qualcomm DXEs.
!if $(TB520FU_ENABLE_UFS) == 1
  gQcomPkgTokenSpaceGuid.PcdBuildXblHobs|TRUE
  gQcomPkgTokenSpaceGuid.PcdPlatformType|"LA"
!else
  gQcomPkgTokenSpaceGuid.PcdBuildXblHobs|FALSE
!endif

  # Filename prefix for the OneSend QR log transfer (<model>-<date>-<time>.log).
  gUniXNUPkgTokenSpaceGuid.PcdUniXNUDeviceModel|"TB520FU"

[LibraryClasses]
  MemoryMapLib|tb520fuPkg/Library/MemoryMapLib/MemoryMapLib.inf
  ConfigurationMapLib|tb520fuPkg/Library/ConfigurationMapLib/ConfigurationMapLib.inf
  UniXNULib|UniXNUPkg/Library/UniXNULib/UniXNULib.inf
  FdtLib|MdePkg/Library/BaseFdtLib/BaseFdtLib.inf
  QrEncoderLib|MsGraphicsPkg/Library/QrEncoderLib/QrEncoderLib.inf

[Components]
  UniXNUPkg/Application/UniXNU/UniXNU.inf
  UniXNUPkg/Driver/UniXNUDxe/UniXNUDxe.inf
  UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf
  DarwinBootPkg/Driver/DarwinBoot.inf
  tb520fuPkg/Drivers/Tb520fuKeyInputDxe/Tb520fuKeyInputDxe.inf
  tb520fuPkg/Drivers/Tb520fuRamoopsDxe/Tb520fuRamoopsDxe.inf
  tb520fuPkg/Drivers/Tb520fuDiagDxe/Tb520fuDiagDxe.inf
  tb520fuPkg/Drivers/Tb520fuFastbootPlatformDxe/Tb520fuFastbootPlatformDxe.inf
  tb520fuPkg/Application/Tb520fuSlotSwitch/Tb520fuSlotSwitch.inf

!if $(TB520FU_ENABLE_UFS) == 1
  Binaries/tb520fu/QcomPkg/Drivers/EnvDxe/EnvDxeEnhanced.inf
  Binaries/tb520fu/QcomPkg/Drivers/SmemDxe/SmemDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/DALSYSDxe/DALSYSDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/HWIODxe/HWIODxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/ChipInfoDxe/ChipInfoDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/PlatformInfoDxe/PlatformInfoDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/HALIOMMUDxe/HALIOMMUDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/ULogDxe/ULogDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/CmdDbDxe/CmdDbDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/PwrUtilsDxe/PwrUtilsDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/NpaDxe/NpaDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/RpmhDxe/RpmhDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/ClockDxe/ClockDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/ShmBridgeDxe/ShmBridgeDxeLA.inf
  Binaries/tb520fu/QcomPkg/Drivers/TzDxe/ScmDxeCompat.inf
  Binaries/tb520fu/QcomPkg/Drivers/UFSDxe/UFSDxe.inf
!endif

!if $(TB520FU_ENABLE_USB) == 1
  Binaries/tb520fu/QcomPkg/Drivers/TLMMDxe/TLMMDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/I2CDxe/I2CDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/SPMIDxe/SPMIDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/XhciPciEmulationDxe/XhciPciEmulationDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/XhciDxe/XhciDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/UsbConfigDxe/UsbConfigDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/UsbInitDxe/UsbInitDxe.inf
  Binaries/tb520fu/QcomPkg/Drivers/RNGDxe/RngDxe.inf
!endif

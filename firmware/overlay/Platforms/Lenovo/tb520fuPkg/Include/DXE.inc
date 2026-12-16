# SPDX-License-Identifier: BSD-2-Clause
# Source-only effective gate=0 module list from reference 23235249d71604f8a6f743680ef8fd1003fe7189.
# Vendor hardware/display branches removed after audit; the board input driver is source-only.
  INF MdeModulePkg/Core/Dxe/DxeMain.inf
  INF MdeModulePkg/Universal/PCD/Dxe/Pcd.inf


  INF MdeModulePkg/Universal/ReportStatusCodeRouter/RuntimeDxe/ReportStatusCodeRouterRuntimeDxe.inf
  INF MdeModulePkg/Universal/StatusCodeHandler/RuntimeDxe/StatusCodeHandlerRuntimeDxe.inf
  INF ArmPkg/Drivers/CpuDxe/CpuDxe.inf
  INF MdeModulePkg/Core/RuntimeDxe/RuntimeDxe.inf
  INF MdeModulePkg/Universal/SecurityStubDxe/SecurityStubDxe.inf


  INF MdeModulePkg/Universal/WatchdogTimerDxe/WatchdogTimer.inf
  INF MdeModulePkg/Universal/CapsuleRuntimeDxe/CapsuleRuntimeDxe.inf
  INF MdeModulePkg/Universal/Variable/RuntimeDxe/VariableRuntimeDxe.inf
  INF EmbeddedPkg/EmbeddedMonotonicCounter/EmbeddedMonotonicCounter.inf
  INF MdeModulePkg/Universal/ResetSystemRuntimeDxe/ResetSystemRuntimeDxe.inf
  INF EmbeddedPkg/RealTimeClockRuntimeDxe/RealTimeClockRuntimeDxe.inf
  INF EmbeddedPkg/MetronomeDxe/MetronomeDxe.inf
  INF MdeModulePkg/Universal/HiiDatabaseDxe/HiiDatabaseDxe.inf
  INF ArmPkg/Drivers/ArmGicDxe/ArmGicDxe.inf
  INF ArmPkg/Drivers/TimerDxe/TimerDxe.inf


  INF MdeModulePkg/Universal/DevicePathDxe/DevicePathDxe.inf

  INF MdeModulePkg/Universal/Disk/DiskIoDxe/DiskIoDxe.inf
  INF MdeModulePkg/Universal/Disk/PartitionDxe/PartitionDxe.inf

  INF FatPkg/EnhancedFatDxe/Fat.inf
  INF MdeModulePkg/Universal/Disk/UnicodeCollation/EnglishDxe/EnglishDxe.inf

  # UniXNU: the payload FAT arrives as the ABL initrd; DarwinBoot must live in the
  # firmware volume (a loader read from a volume is refused by image verification).
  INF UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf
  INF UniXNUPkg/Driver/UniXNUDxe/UniXNUDxe.inf
  INF DarwinBootPkg/Driver/DarwinBoot.inf
  INF UniXNUPkg/Application/UniXNU/UniXNU.inf


  # Publish the physical-key console before the boot manager connects ConIn.
  INF tb520fuPkg/Drivers/Tb520fuKeyInputDxe/Tb520fuKeyInputDxe.inf
  INF tb520fuPkg/Drivers/Tb520fuRamoopsDxe/Tb520fuRamoopsDxe.inf
  INF tb520fuPkg/Drivers/Tb520fuDiagDxe/Tb520fuDiagDxe.inf
  INF MdeModulePkg/Universal/BdsDxe/BdsDxe.inf


  INF EmbeddedPkg/SimpleTextInOutSerial/SimpleTextInOutSerial.inf
  INF MdeModulePkg/Universal/PrintDxe/PrintDxe.inf
  INF MdeModulePkg/Universal/Console/ConPlatformDxe/ConPlatformDxe.inf
  INF MdeModulePkg/Universal/Console/ConSplitterDxe/ConSplitterDxe.inf
  INF MdeModulePkg/Universal/Console/GraphicsConsoleDxe/GraphicsConsoleDxe.inf


  INF SiliciumPkg/Drivers/SimpleFbDxe/SimpleFbDxe.inf


  INF MdeModulePkg/Bus/Usb/UsbBusDxe/UsbBusDxe.inf
  INF MdeModulePkg/Bus/Usb/UsbKbDxe/UsbKbDxe.inf
  INF MdeModulePkg/Bus/Usb/UsbMassStorageDxe/UsbMassStorageDxe.inf

!if $(TB520FU_ENABLE_UFS) == 1
  # Dependency-complete Qualcomm chain for UFS publication.
  # EnvDxeEnhanced, DALSYSDxe, ChipInfoDxe and PlatformInfoDxe are required
  # runtime/DEPEX prerequisites for HWIODxe, RpmhDxe, ClockDxe and UFSDxe.
  # Display/USB/PMIC/PIL/TZ drivers remain excluded.
  INF Binaries/tb520fu/QcomPkg/Drivers/EnvDxe/EnvDxeEnhanced.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/SmemDxe/SmemDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/DALSYSDxe/DALSYSDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/HWIODxe/HWIODxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/ChipInfoDxe/ChipInfoDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/PlatformInfoDxe/PlatformInfoDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/HALIOMMUDxe/HALIOMMUDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/ULogDxe/ULogDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/CmdDbDxe/CmdDbDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/PwrUtilsDxe/PwrUtilsDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/NpaDxe/NpaDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/RpmhDxe/RpmhDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/ClockDxe/ClockDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/ShmBridgeDxe/ShmBridgeDxeLA.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/TzDxe/ScmDxeCompat.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/UFSDxe/UFSDxe.inf
!endif

!if $(TB520FU_ENABLE_USB) == 1
  # Opt-in USB Host (XHCI) + Hardware RNG peripheral chain.
  INF MdeModulePkg/Universal/Acpi/AcpiTableDxe/AcpiTableDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/TLMMDxe/TLMMDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/I2CDxe/I2CDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/SPMIDxe/SPMIDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/XhciPciEmulationDxe/XhciPciEmulationDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/XhciDxe/XhciDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/UsbConfigDxe/UsbConfigDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/UsbInitDxe/UsbInitDxe.inf
  INF Binaries/tb520fu/QcomPkg/Drivers/RNGDxe/RngDxe.inf
!endif

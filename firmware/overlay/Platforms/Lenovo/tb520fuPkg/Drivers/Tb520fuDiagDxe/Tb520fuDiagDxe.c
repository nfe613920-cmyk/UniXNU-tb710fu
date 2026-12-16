/** @file
  Interactive UniXNU Tools plugin: TB520FU System, Memory, Storage (UFS/GPT) & Protocol Diagnostics.

  Runs strictly read-only probes on live UEFI state when opened from Tools:
  - Graphics Output Protocol & Ramoops persistent_ram (0xA2000000) status
  - GCD Memory Space Map (SystemMemory / Reserved / MMIO checks for UFS, USB, FDT)
  - Protocol presence (UniXNULoader, SimpleFS, BlockIo, USB, Fastboot)
  - Full read-only GPT validation & partition/slot_active dump across every UFS BlockIo LUN

  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include <PiDxe.h>
#include <Uefi.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/DxeServicesTableLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/PcdLib.h>
#include <Library/PrintLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Library/UefiLib.h>
#include <Protocol/BlockIo.h>
#include <Protocol/DiskIo.h>
#include <Protocol/SimpleFileSystem.h>
#include <Protocol/SimpleTextIn.h>
#include <Protocol/UniXNULoader.h>
#include <Protocol/UniXNUMenuPlugin.h>
#include <Protocol/AcpiTable.h>
#include <Protocol/Rng.h>
#include <Protocol/Smbios.h>
#include <Protocol/Usb2HostController.h>
#include <Protocol/UsbIo.h>
#include "Tb520fuDiagFont.h"
#include "../../Include/Tb520fuGpt.h"
#include "../Tb520fuRamoopsDxe/Ramoops.h"

#define RAMOOPS_PHYSICAL_BASE  0xA2000000U
#define MAX_DIAG_LINES         512U
#define MAX_LINE_CHARS         120U
#define ROW_GAP_PX             4U
#define PAD_X_PX               32U
#define PAD_Y_PX               16U

typedef enum {
  DiagColorNormal = 0,
  DiagColorHeader,
  DiagColorOk,
  DiagColorWarn,
  DiagColorError,
  DiagColorDim
} DIAG_COLOR_KIND;

typedef struct {
  DIAG_COLOR_KIND  Kind;
  CHAR8            Text[MAX_LINE_CHARS + 1];
} DIAG_LINE;

typedef struct {
  DIAG_LINE  *Lines;
  UINTN      Count;
  BOOLEAN    Truncated;
} DIAG_REPORT;

STATIC CONST EFI_GRAPHICS_OUTPUT_BLT_PIXEL  mBgColor     = { 0x0F, 0x0C, 0x0B, 0 };
STATIC CONST EFI_GRAPHICS_OUTPUT_BLT_PIXEL  mColorNormal = { 0xF5, 0xF3, 0xF2, 0 };
STATIC CONST EFI_GRAPHICS_OUTPUT_BLT_PIXEL  mColorHeader = { 0xFA, 0xA5, 0x60, 0 };
STATIC CONST EFI_GRAPHICS_OUTPUT_BLT_PIXEL  mColorOk     = { 0x80, 0xDE, 0x4A, 0 };
STATIC CONST EFI_GRAPHICS_OUTPUT_BLT_PIXEL  mColorWarn   = { 0x15, 0xCC, 0xFA, 0 };
STATIC CONST EFI_GRAPHICS_OUTPUT_BLT_PIXEL  mColorError  = { 0x80, 0x8A, 0xFF, 0 };
STATIC CONST EFI_GRAPHICS_OUTPUT_BLT_PIXEL  mColorDim    = { 0x8D, 0x83, 0x7C, 0 };

STATIC CONST EFI_GRAPHICS_OUTPUT_BLT_PIXEL *
ColorForKind (
  IN DIAG_COLOR_KIND  Kind
  )
{
  switch (Kind) {
    case DiagColorHeader: return &mColorHeader;
    case DiagColorOk:     return &mColorOk;
    case DiagColorWarn:   return &mColorWarn;
    case DiagColorError:  return &mColorError;
    case DiagColorDim:    return &mColorDim;
    default:              return &mColorNormal;
  }
}

STATIC
VOID
AddLine (
  IN OUT DIAG_REPORT      *Report,
  IN     DIAG_COLOR_KIND  Kind,
  IN     CONST CHAR8      *Format,
  ...
  )
{
  VA_LIST  Args;
  if (Report->Lines == NULL) {
    return;
  }
  if (Report->Count >= MAX_DIAG_LINES) {
    Report->Truncated = TRUE;
    return;
  }
  Report->Lines[Report->Count].Kind = Kind;
  VA_START (Args, Format);
  AsciiVSPrint (Report->Lines[Report->Count].Text, MAX_LINE_CHARS + 1, Format, Args);
  VA_END (Args);
  Report->Count++;
}

STATIC
UINTN
CountProtocolHandles (
  IN EFI_GUID  *Guid
  )
{
  EFI_STATUS  Status;
  EFI_HANDLE  *Handles = NULL;
  UINTN       Count = 0;

  Status = gBS->LocateHandleBuffer (ByProtocol, Guid, NULL, &Count, &Handles);
  if (Handles != NULL) {
    FreePool (Handles);
  }
  return EFI_ERROR (Status) ? 0 : Count;
}

STATIC
VOID
ProbeGcdMemory (
  IN OUT DIAG_REPORT  *Report
  )
{
  EFI_STATUS                       Status;
  UINTN                            NumDesc = 0;
  EFI_GCD_MEMORY_SPACE_DESCRIPTOR  *Map = NULL;
  UINT64                           SysBytes = 0;
  UINT64                           ResBytes = 0;
  UINTN                            SysCount = 0;
  UINTN                            ResCount = 0;
  UINTN                            MmioCount = 0;
  BOOLEAN                          UfsMapped = FALSE;
  BOOLEAN                          UsbMapped = FALSE;
  BOOLEAN                          FdtMapped = FALSE;
  BOOLEAN                          HighRamMapped = FALSE;
  UINT64                           MaxRamEnd = 0;

  AddLine (Report, DiagColorHeader, "[Memory Map (GCD)]");
  Status = gDS->GetMemorySpaceMap (&NumDesc, &Map);
  if (EFI_ERROR (Status) || Map == NULL) {
    AddLine (Report, DiagColorError, "  GetMemorySpaceMap failed: %r", Status);
    return;
  }

  for (UINTN i = 0; i < NumDesc; i++) {
    UINT64  Base = Map[i].BaseAddress;
    UINT64  End  = Base + Map[i].Length;

    if (Map[i].GcdMemoryType == EfiGcdMemoryTypeSystemMemory) {
      SysCount++;
      SysBytes += Map[i].Length;
      if (Base <= 0xB7025000ULL && End >= 0xB7FFFFFFULL) {
        FdtMapped = TRUE;
      }
      if (Base >= 0x800000000ULL) {
        HighRamMapped = TRUE;
      }
      if (End > MaxRamEnd) {
        MaxRamEnd = End;
      }
    } else if (Map[i].GcdMemoryType == EfiGcdMemoryTypeReserved) {
      ResCount++;
      ResBytes += Map[i].Length;
    } else if (Map[i].GcdMemoryType == EfiGcdMemoryTypeMemoryMappedIo) {
      MmioCount++;
      if (Base <= 0x01D84000ULL && End >= 0x01D87000ULL) {
        UfsMapped = TRUE;
      }
      if (Base <= 0x0A600000ULL && End >= 0x0A610000ULL) {
        UsbMapped = TRUE;
      }
    }
  }

  FreePool (Map);

  AddLine (Report, DiagColorNormal,
           "  SystemRAM: %Lu MiB (%u desc, top=0x%Lx) | Reserved: %Lu MiB (%u) | MMIO: %u",
           SysBytes >> 20, (UINT32)SysCount, MaxRamEnd,
           ResBytes >> 20, (UINT32)ResCount, (UINT32)MmioCount);
  AddLine (Report, (FdtMapped && HighRamMapped) ? DiagColorOk : DiagColorWarn,
           "  Checks: FDT/Initrd(0xB7025000)=%a | HighBank(>32G)=%a | USB(0x0A600000)=%a",
           FdtMapped ? "OK" : "MISSING",
           HighRamMapped ? "OK" : "NO",
           UsbMapped ? "MMIO" : "NO");
  AddLine (Report, UfsMapped ? DiagColorOk : DiagColorWarn,
           "  UFS_MMIO(0x01D84000): %a (expected in static map if HWIO does not add)",
           UfsMapped ? "MAPPED" : "NOT IN STATIC GCD");
}

STATIC
VOID
ProbeRamoops (
  IN OUT DIAG_REPORT  *Report
  )
{
  CONST TR_BYTE  *Zone = (CONST TR_BYTE *)(UINTN)RAMOOPS_PHYSICAL_BASE;
  TR_VIEW        View0;
  TR_VIEW        View16;
  UINT32         Sig;
  BOOLEAN        Ok0;
  BOOLEAN        Ok16;

  AddLine (Report, DiagColorHeader, "[Ramoops Persistent Console @ 0x%08x]", RAMOOPS_PHYSICAL_BASE);
  Sig  = TrLe32 (Zone);
  Ok0  = TrParse (Zone, TR_ZONE_BYTES, 0, &View0) != 0;
  Ok16 = TrParse (Zone, TR_ZONE_BYTES, 16, &View16) != 0;

  if (Ok0 || Ok16) {
    AddLine (Report, DiagColorOk,
             "  DBGC valid: sig=0x%08x ECC0=%a(sz=%u) ECC16=%a(sz=%u)",
             Sig,
             Ok0 ? "OK" : "NO", Ok0 ? View0.Size : 0U,
             Ok16 ? "OK" : "NO", Ok16 ? View16.Size : 0U);
  } else {
    AddLine (Report, DiagColorDim,
             "  No retained kernel console (sig=0x%08x, start=0x%08x, size=0x%08x)",
             Sig, TrLe32 (Zone + 4), TrLe32 (Zone + 8));
  }
}

STATIC
VOID
ProbeProtocols (
  IN OUT DIAG_REPORT  *Report
  )
{
  UINTN  Loader     = CountProtocolHandles (&gUniXNULoaderProtocolGuid);
  UINTN  Fs         = CountProtocolHandles (&gEfiSimpleFileSystemProtocolGuid);
  UINTN  ConIn      = CountProtocolHandles (&gEfiSimpleTextInProtocolGuid);
  UINTN  Usb2Hc     = CountProtocolHandles (&gEfiUsb2HcProtocolGuid);
  UINTN  UsbIo      = CountProtocolHandles (&gEfiUsbIoProtocolGuid);
  UINTN  RngCount   = CountProtocolHandles (&gEfiRngProtocolGuid);
  UINTN  AcpiCount  = CountProtocolHandles (&gEfiAcpiTableProtocolGuid);
  UINTN  SmbiosCnt  = CountProtocolHandles (&gEfiSmbiosProtocolGuid);
  UINTN  QcomFn     = CountProtocolHandles (&gEfiUsbfnIoProtocolGuid);
  UINTN  QcomUsbDev = CountProtocolHandles (&gEfiUsbDeviceProtocolGuid);
  UINTN  EdkUsbDev  = CountProtocolHandles (&gUsbDeviceProtocolGuid);
  UINTN  FbPlat     = CountProtocolHandles (&gAndroidFastbootPlatformProtocolGuid);
  UINTN  FbTrans    = CountProtocolHandles (&gAndroidFastbootTransportProtocolGuid);

  AddLine (Report, DiagColorHeader, "[UEFI Protocols]");
  AddLine (Report, Loader ? DiagColorOk : DiagColorWarn,
           "  UniXNULoader=%u | SimpleFS=%u | SimpleTextIn=%u | Usb2Hc=%u | UsbIo=%u",
           (UINT32)Loader, (UINT32)Fs, (UINT32)ConIn, (UINT32)Usb2Hc, (UINT32)UsbIo);
  if (RngCount > 0) {
    EFI_RNG_PROTOCOL  *Rng = NULL;
    UINT64            Sample = 0;
    EFI_STATUS        RngSt = gBS->LocateProtocol (&gEfiRngProtocolGuid, NULL, (VOID **)&Rng);
    if (!EFI_ERROR (RngSt) && Rng != NULL) {
      RngSt = Rng->GetRNG (Rng, NULL, sizeof (Sample), (UINT8 *)&Sample);
    }
    AddLine (Report, !EFI_ERROR (RngSt) ? DiagColorOk : DiagColorWarn,
             "  Platform: Rng=%u (sample=0x%016Lx %r) | AcpiTbl=%u | Smbios=%u",
             (UINT32)RngCount, Sample, RngSt, (UINT32)AcpiCount, (UINT32)SmbiosCnt);
  } else {
    AddLine (Report, DiagColorDim,
             "  Platform: Rng=%u | AcpiTbl=%u | Smbios=%u",
             (UINT32)RngCount, (UINT32)AcpiCount, (UINT32)SmbiosCnt);
  }
  if (UsbIo > 0) {
    EFI_HANDLE  *UsbHandles = NULL;
    UINTN       UsbNum = 0;
    if (!EFI_ERROR (gBS->LocateHandleBuffer (ByProtocol, &gEfiUsbIoProtocolGuid, NULL, &UsbNum, &UsbHandles)) && UsbHandles != NULL) {
      for (UINTN u = 0; u < UsbNum && u < 6; u++) {
        EFI_USB_IO_PROTOCOL        *Io = NULL;
        EFI_USB_DEVICE_DESCRIPTOR  DevDesc;
        if (!EFI_ERROR (gBS->HandleProtocol (UsbHandles[u], &gEfiUsbIoProtocolGuid, (VOID **)&Io)) &&
            Io != NULL && !EFI_ERROR (Io->UsbGetDeviceDescriptor (Io, &DevDesc))) {
          AddLine (Report, DiagColorOk,
                   "  USB[%u]: VID=0x%04x PID=0x%04x Class=0x%02x/0x%02x",
                   (UINT32)u, DevDesc.IdVendor, DevDesc.IdProduct, DevDesc.DeviceClass, DevDesc.DeviceSubClass);
        }
      }
      FreePool (UsbHandles);
    }
  }
  AddLine (Report, (EdkUsbDev && FbTrans) ? DiagColorOk : DiagColorDim,
           "  USB Dev: QcomUsbfn=%u QcomUsbDev=%u Edk2UsbDev=%u | Fastboot: Plat=%u Trans=%u",
           (UINT32)QcomFn, (UINT32)QcomUsbDev, (UINT32)EdkUsbDev, (UINT32)FbPlat, (UINT32)FbTrans);
}

STATIC
BOOLEAN
IsHighlightName (
  IN CONST CHAR8  *Name
  )
{
  return AsciiStrCmp (Name, "userdata") == 0 ||
         AsciiStrCmp (Name, "super") == 0 ||
         AsciiStrCmp (Name, "misc") == 0 ||
         AsciiStrnCmp (Name, "boot_", 5) == 0 ||
         AsciiStrnCmp (Name, "vendor_boot_", 12) == 0 ||
         AsciiStrnCmp (Name, "init_boot_", 10) == 0 ||
         AsciiStrnCmp (Name, "recovery_", 9) == 0 ||
         AsciiStrnCmp (Name, "dtbo_", 5) == 0 ||
         AsciiStrnCmp (Name, "vbmeta", 6) == 0 ||
         AsciiStrnCmp (Name, "uefi_", 5) == 0 ||
         AsciiStrnCmp (Name, "xbl_", 4) == 0;
}

STATIC
VOID
ProbeStorageAndGpt (
  IN OUT DIAG_REPORT  *Report,
  OUT    UINTN        *OutPhysicalDisks,
  OUT    UINTN        *OutValidGptDisks
  )
{
  EFI_STATUS  Status;
  EFI_HANDLE  *Handles = NULL;
  UINTN       HandleCount = 0;
  UINTN       Physical = 0;
  UINTN       Logical = 0;
  UINTN       ValidGpt = 0;
  UINT8       HeaderBuf[TB_GPT_HEADER_MAX_SIZE];

  *OutPhysicalDisks = 0;
  *OutValidGptDisks = 0;

  Status = gBS->LocateHandleBuffer (ByProtocol, &gEfiBlockIoProtocolGuid, NULL, &HandleCount, &Handles);
  if (EFI_ERROR (Status) || HandleCount == 0) {
    AddLine (Report, DiagColorWarn, "[Storage / BlockIo & UFS]");
    AddLine (Report, DiagColorWarn,
             "  No BlockIo handles (%r) -> UFS DXE not loaded or did not publish BlockIo", Status);
    if (Handles != NULL) {
      FreePool (Handles);
    }
    return;
  }

  for (UINTN i = 0; i < HandleCount; i++) {
    EFI_BLOCK_IO_PROTOCOL  *Bio;
    if (!EFI_ERROR (gBS->HandleProtocol (Handles[i], &gEfiBlockIoProtocolGuid, (VOID **)&Bio)) &&
        Bio->Media != NULL) {
      if (Bio->Media->LogicalPartition) {
        Logical++;
      } else {
        Physical++;
      }
    }
  }

  AddLine (Report, Physical ? DiagColorHeader : DiagColorWarn,
           "[Storage / BlockIo & UFS] Total=%u | PhysicalDisks=%u | Partitions=%u",
           (UINT32)HandleCount, (UINT32)Physical, (UINT32)Logical);

  UINTN  DiskIdx = 0;
  for (UINTN i = 0; i < HandleCount; i++) {
    EFI_BLOCK_IO_PROTOCOL  *Bio;
    EFI_DISK_IO_PROTOCOL   *Dio;
    TB_GPT_META            Meta;
    UINT64                 Bytes;
    UINT8                  *Entries = NULL;
    UINTN                  EntriesSize;
    UINTN                  NonEmpty = 0;
    UINTN                  Listed = 0;
    EFI_STATUS             GptSt;

    if (EFI_ERROR (gBS->HandleProtocol (Handles[i], &gEfiBlockIoProtocolGuid, (VOID **)&Bio)) ||
        Bio->Media == NULL || Bio->Media->LogicalPartition) {
      continue;
    }

    Bytes = MultU64x32 (Bio->Media->LastBlock + 1ULL, Bio->Media->BlockSize);
    AddLine (Report, DiagColorOk,
             "  Disk[%u]: Id=%u BlkSz=%u LastLba=%Lu (%Lu MiB) Present=%u RO=%u Rem=%u",
             (UINT32)DiskIdx, Bio->Media->MediaId, Bio->Media->BlockSize,
             Bio->Media->LastBlock, Bytes >> 20,
             Bio->Media->MediaPresent ? 1U : 0U,
             Bio->Media->ReadOnly ? 1U : 0U,
             Bio->Media->RemovableMedia ? 1U : 0U);
    DiskIdx++;

    if (!Bio->Media->MediaPresent || Bio->Media->BlockSize < 512U) {
      continue;
    }
    if (EFI_ERROR (gBS->HandleProtocol (Handles[i], &gEfiDiskIoProtocolGuid, (VOID **)&Dio))) {
      AddLine (Report, DiagColorWarn, "    No DiskIo protocol on handle");
      continue;
    }

    GptSt = Dio->ReadDisk (Dio, Bio->Media->MediaId, Bio->Media->BlockSize,
                           sizeof (HeaderBuf), HeaderBuf);
    if (EFI_ERROR (GptSt)) {
      AddLine (Report, DiagColorError, "    ReadDisk LBA 1 failed: %r", GptSt);
      continue;
    }
    if (!TbGptParseHeader (HeaderBuf, sizeof (HeaderBuf), Bio->Media->BlockSize, &Meta)) {
      AddLine (Report, DiagColorDim, "    No valid primary GPT at LBA 1");
      continue;
    }

    EntriesSize = (UINTN)Meta.NumberOfPartitionEntries * (UINTN)Meta.SizeOfPartitionEntry;
    Entries = AllocatePool (EntriesSize);
    if (Entries == NULL) {
      AddLine (Report, DiagColorError, "    OOM reading %u bytes of GPT entries", (UINT32)EntriesSize);
      continue;
    }

    GptSt = Dio->ReadDisk (Dio, Bio->Media->MediaId,
                           MultU64x32 (Meta.PartitionEntryLba, Bio->Media->BlockSize),
                           EntriesSize, Entries);
    if (EFI_ERROR (GptSt)) {
      AddLine (Report, DiagColorError, "    ReadDisk entries failed: %r", GptSt);
      FreePool (Entries);
      continue;
    }

    if (!TbGptVerifyEntriesCrc (Entries, &Meta)) {
      AddLine (Report, DiagColorError, "    GPT header valid, Entries CRC32 mismatch");
      FreePool (Entries);
      continue;
    }

    ValidGpt++;
    for (UINT32 j = 0; j < Meta.NumberOfPartitionEntries; j++) {
      if (!TbGptEntryIsEmpty (Entries + (UINTN)j * Meta.SizeOfPartitionEntry)) {
        NonEmpty++;
      }
    }

    AddLine (Report, DiagColorOk,
             "    GPT OK: %u non-empty / %u slots (Usable LBA %Lu..%Lu)",
             (UINT32)NonEmpty, Meta.NumberOfPartitionEntries,
             Meta.FirstUsableLba, Meta.LastUsableLba);

    for (UINT32 j = 0; j < Meta.NumberOfPartitionEntries; j++) {
      UINT8     *E = Entries + (UINTN)j * Meta.SizeOfPartitionEntry;
      uint16_t  WName[37];
      CHAR8     AName[40];
      UINT64    FirstLba;
      UINT64    LastLba;
      UINT64    Attrs;
      UINT64    PartMiB;
      BOOLEAN   Switchable;
      BOOLEAN   Active;

      if (TbGptEntryIsEmpty (E)) {
        continue;
      }

      TbGptReadEntryName (E, WName);
      for (UINTN k = 0; k < 36; k++) {
        if (WName[k] == 0) {
          AName[k] = '\0';
          break;
        }
        AName[k] = (WName[k] >= 32 && WName[k] <= 126) ? (CHAR8)WName[k] : '?';
      }
      AName[36] = '\0';

      FirstLba   = TbGptReadLe64 (E + 32);
      LastLba    = TbGptReadLe64 (E + 40);
      Attrs      = TbGptReadLe64 (E + 48);
      PartMiB    = MultU64x32 ((LastLba >= FirstLba) ? (LastLba - FirstLba + 1ULL) : 0ULL,
                               Bio->Media->BlockSize) >> 20;
      Switchable = TbGptIsSwitchableName (WName) != 0;
      Active     = (Attrs & TB_AB_ATTR_SLOT_ACTIVE) != 0ULL;

      if (!IsHighlightName (AName) && Listed >= 12 && NonEmpty > 20) {
        continue;
      }
      Listed++;
      AddLine (Report,
               (Switchable && Active) ? DiagColorOk : (Switchable ? DiagColorNormal : DiagColorDim),
               "      [%2u] %-16a LBA %8Lu..%-8Lu (%5Lu MiB) %a",
               j + 1U, AName, FirstLba, LastLba, PartMiB,
               (Switchable && Active) ? "[ACTIVE]" : (Active ? "[bit0]" : ""));
    }

    FreePool (Entries);
  }

  FreePool (Handles);
  *OutPhysicalDisks = Physical;
  *OutValidGptDisks = ValidGpt;
}

STATIC
VOID
DrawAsciiString (
  IN OUT EFI_GRAPHICS_OUTPUT_BLT_PIXEL  *BackBuffer,
  IN     UINT32                         BufWidth,
  IN     UINT32                         BufHeight,
  IN     UINT32                         X,
  IN     UINT32                         Y,
  IN     UINT32                         Scale,
  IN     EFI_GRAPHICS_OUTPUT_BLT_PIXEL  Fg,
  IN     CONST CHAR8                    *Text,
  IN     UINTN                          MaxChars
  )
{
  UINT32  Cw = TB_DIAG_GLYPH_WIDTH * Scale;
  UINT32  Ch = TB_DIAG_GLYPH_HEIGHT * Scale;

  if (Y + Ch > BufHeight) {
    return;
  }

  for (UINTN idx = 0; Text[idx] != '\0' && idx < MaxChars; idx++) {
    UINT32  Gx = X + (UINT32)idx * Cw;
    UINT8   ChCode;
    CONST UINT8 *Glyph;

    if (Gx + Cw > BufWidth) {
      break;
    }
    ChCode = (UINT8)Text[idx];
    Glyph  = mTbDiagGlyphs[(ChCode >= 0x20 && ChCode <= 0x7E) ? (ChCode - 0x20) : ('?' - 0x20)];

    for (UINT32 Row = 0; Row < TB_DIAG_GLYPH_HEIGHT; Row++) {
      for (UINT32 Col = 0; Col < TB_DIAG_GLYPH_WIDTH; Col++) {
        if ((Glyph[Row] & (0x80U >> Col)) == 0U) {
          continue;
        }
        UINT32  Py = Y + Row * Scale;
        UINT32  Px = Gx + Col * Scale;
        for (UINT32 Sy = 0; Sy < Scale; Sy++) {
          for (UINT32 Sx = 0; Sx < Scale; Sx++) {
            BackBuffer[(Py + Sy) * BufWidth + (Px + Sx)] = Fg;
          }
        }
      }
    }
  }
}

STATIC
VOID
RenderPage (
  IN EFI_GRAPHICS_OUTPUT_PROTOCOL    *Gop,
  IN CONST UNIXNU_PLUGIN_RECT        *Content,
  IN EFI_GRAPHICS_OUTPUT_BLT_PIXEL   *BackBuffer,
  IN CONST DIAG_REPORT               *Report,
  IN UINTN                           Page,
  IN UINTN                           PageCount,
  IN UINTN                           RowsPerPage,
  IN UINT32                          Scale,
  IN UINTN                           MaxCols,
  IN UNIXNU_MENU_PLUGIN_PROTOCOL     *This,
  IN UNIXNU_MENU_PLUGIN_DRAW_STATUS  DrawStatus,
  IN UINTN                           PhysDisks,
  IN UINTN                           GptDisks
  )
{
  UINTN   TotalPixels = (UINTN)Content->Width * Content->Height;
  UINT32  RowHeight   = (TB_DIAG_GLYPH_HEIGHT + ROW_GAP_PX) * Scale;
  UINTN   StartLine   = Page * RowsPerPage;
  CHAR16  StatusLine[120];

  for (UINTN i = 0; i < TotalPixels; i++) {
    BackBuffer[i] = mBgColor;
  }

  for (UINTN r = 0; r < RowsPerPage && (StartLine + r) < Report->Count; r++) {
    CONST DIAG_LINE *Line = &Report->Lines[StartLine + r];
    DrawAsciiString (
      BackBuffer,
      Content->Width,
      Content->Height,
      PAD_X_PX,
      PAD_Y_PX + (UINT32)r * RowHeight,
      Scale,
      *ColorForKind (Line->Kind),
      Line->Text,
      MaxCols
      );
  }

  Gop->Blt (Gop, BackBuffer, EfiBltBufferToVideo, 0, 0,
            Content->X, Content->Y, Content->Width, Content->Height, 0);

  if (DrawStatus != NULL) {
    UnicodeSPrint (
      StatusLine,
      sizeof (StatusLine),
      L"Diag %u/%u | Disks:%u GPT:%u%s | Vol +/- page, Power back",
      (UINT32)(Page + 1U),
      (UINT32)PageCount,
      (UINT32)PhysDisks,
      (UINT32)GptDisks,
      Report->Truncated ? L" [TRUNC]" : L""
      );
    DrawStatus (This, 0, StatusLine);
  }
}

STATIC
EFI_STATUS
EFIAPI
RunDiagnostics (
  IN UNIXNU_MENU_PLUGIN_PROTOCOL     *This,
  IN EFI_GRAPHICS_OUTPUT_PROTOCOL    *Gop,
  IN CONST UNIXNU_PLUGIN_RECT        *Content,
  IN UNIXNU_MENU_PLUGIN_DRAW_STATUS  DrawStatus
  )
{
  DIAG_REPORT                    Report;
  EFI_GRAPHICS_OUTPUT_BLT_PIXEL  *BackBuffer;
  UINT32                         Scale;
  UINT32                         RowHeight;
  UINTN                          MaxCols;
  UINTN                          RowsPerPage;
  UINTN                          Page = 0;
  UINTN                          PageCount;
  UINTN                          PhysDisks = 0;
  UINTN                          GptDisks = 0;
  EFI_INPUT_KEY                  Key;
  UINTN                          EventIndex;

  if (Gop == NULL || Content == NULL || Content->Width == 0 || Content->Height == 0) {
    return EFI_INVALID_PARAMETER;
  }

  ZeroMem (&Report, sizeof (Report));
  Report.Lines = AllocateZeroPool (MAX_DIAG_LINES * sizeof (DIAG_LINE));
  if (Report.Lines == NULL) {
    return EFI_OUT_OF_RESOURCES;
  }

  BackBuffer = AllocatePool ((UINTN)Content->Width * Content->Height * sizeof (*BackBuffer));
  if (BackBuffer == NULL) {
    FreePool (Report.Lines);
    return EFI_OUT_OF_RESOURCES;
  }

  AddLine (&Report, DiagColorHeader, "TB520FU UEFI System, Memory & Storage Diagnostics (%a)",
           (CONST CHAR8 *)FixedPcdGetPtr (PcdUniXNUDeviceModel));
  if (Gop->Mode != NULL && Gop->Mode->Info != NULL) {
    AddLine (&Report, DiagColorOk,
             "  GOP: %ux%u pitch=%u fmt=%d FB=0x%Lx size=0x%Lx",
             Gop->Mode->Info->HorizontalResolution,
             Gop->Mode->Info->VerticalResolution,
             Gop->Mode->Info->PixelsPerScanLine,
             (INT32)Gop->Mode->Info->PixelFormat,
             Gop->Mode->FrameBufferBase,
             (UINT64)Gop->Mode->FrameBufferSize);
  }

  ProbeRamoops (&Report);
  ProbeGcdMemory (&Report);
  ProbeProtocols (&Report);
  ProbeStorageAndGpt (&Report, &PhysDisks, &GptDisks);

  Scale       = (Content->Width >= 1800 && Content->Height >= 700) ? 2U : 1U;
  RowHeight   = (TB_DIAG_GLYPH_HEIGHT + ROW_GAP_PX) * Scale;
  RowsPerPage = (Content->Height > 2 * PAD_Y_PX) ? ((Content->Height - 2 * PAD_Y_PX) / RowHeight) : 1U;
  if (RowsPerPage == 0) {
    RowsPerPage = 1U;
  }
  MaxCols = (Content->Width > 2 * PAD_X_PX) ? ((Content->Width - 2 * PAD_X_PX) / (TB_DIAG_GLYPH_WIDTH * Scale)) : 20U;
  if (MaxCols > MAX_LINE_CHARS) {
    MaxCols = MAX_LINE_CHARS;
  }
  PageCount = (Report.Count + RowsPerPage - 1U) / RowsPerPage;
  if (PageCount == 0) {
    PageCount = 1U;
  }

  RenderPage (Gop, Content, BackBuffer, &Report, Page, PageCount,
              RowsPerPage, Scale, MaxCols, This, DrawStatus, PhysDisks, GptDisks);

  if (gST->ConIn == NULL) {
    gBS->Stall (5000000);
  } else {
    for ( ; ;) {
      if (EFI_ERROR (gBS->WaitForEvent (1, &gST->ConIn->WaitForKey, &EventIndex))) {
        break;
      }
      if (EFI_ERROR (gST->ConIn->ReadKeyStroke (gST->ConIn, &Key))) {
        continue;
      }
      if (Key.UnicodeChar == CHAR_CARRIAGE_RETURN ||
          Key.UnicodeChar == CHAR_LINEFEED ||
          Key.ScanCode == SCAN_ESC) {
        break;
      }
      if (Key.ScanCode == SCAN_UP || Key.UnicodeChar == L'k') {
        Page = (Page > 0) ? (Page - 1U) : (PageCount - 1U);
        RenderPage (Gop, Content, BackBuffer, &Report, Page, PageCount,
                    RowsPerPage, Scale, MaxCols, This, DrawStatus, PhysDisks, GptDisks);
      } else if (Key.ScanCode == SCAN_DOWN || Key.UnicodeChar == L'j') {
        Page = (Page + 1U) % PageCount;
        RenderPage (Gop, Content, BackBuffer, &Report, Page, PageCount,
                    RowsPerPage, Scale, MaxCols, This, DrawStatus, PhysDisks, GptDisks);
      }
    }
  }

  FreePool (BackBuffer);
  FreePool (Report.Lines);
  return EFI_SUCCESS;
}

STATIC UNIXNU_MENU_PLUGIN_PROTOCOL  mDiagPlugin = {
  UNIXNU_MENU_PLUGIN_PROTOCOL_SIGNATURE,
  UNIXNU_MENU_PLUGIN_PROTOCOL_VERSION,
  L"Inspect UFS, GPT & System",
  RunDiagnostics
};

EFI_STATUS
EFIAPI
Tb520fuDiagEntry (
  IN EFI_HANDLE        ImageHandle,
  IN EFI_SYSTEM_TABLE  *SystemTable
  )
{
  EFI_HANDLE  PluginHandle = NULL;
  (VOID)ImageHandle;
  (VOID)SystemTable;

  return gBS->InstallProtocolInterface (
                &PluginHandle,
                &gUniXNUMenuPluginProtocolGuid,
                EFI_NATIVE_INTERFACE,
                &mDiagPlugin
                );
}

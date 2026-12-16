/** @file
  Tb520fuSlotSwitch: inspect (and prepare to switch) the Android A/B active slot from UEFI.

  Reads every EFI_BLOCK_IO_PROTOCOL, locates valid GPT disks via Tb520fuGpt.h,
  and inspects the Android A/B "slot active" attribute (GPT partition entry
  Attributes bit 0) across all A/B partition pairs.

  This doubles as a standalone UFS probe: if UFSDxe has published BlockIo,
  this app reports every switchable A/B partition and GPT CRC status. Write-back
  remains read-only until UFS read stability is verified on live TB520FU hardware.

  SPDX-License-Identifier: BSD-2-Clause-Patent
**/

#include <Uefi.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/DebugLib.h>
#include <Library/MemoryAllocationLib.h>
#include <Library/PrintLib.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Library/UefiLib.h>
#include <Protocol/BlockIo.h>
#include <Protocol/DiskIo.h>
#include <Protocol/LoadedImage.h>
#include "../../Include/Tb520fuGpt.h"

// Which slot suffix to target, resolved from LoadOptions ("a" or "b").
STATIC CHAR16 TargetSuffix[8];   // L"_a" or L"_b"

STATIC
EFI_STATUS
ReadAndValidateGpt (
  IN  EFI_BLOCK_IO_PROTOCOL  *BlockIo,
  IN  EFI_DISK_IO_PROTOCOL   *DiskIo,
  OUT TB_GPT_META            *Meta,
  OUT UINT8                  **EntriesOut
  )
{
  EFI_STATUS  Status;
  UINT8       HeaderBuf[TB_GPT_HEADER_MAX_SIZE];
  UINTN       EntriesSize;
  UINT8       *Entries;

  *EntriesOut = NULL;
  ZeroMem (Meta, sizeof (*Meta));

  if (BlockIo->Media == NULL || !BlockIo->Media->MediaPresent || BlockIo->Media->BlockSize < 512U) {
    return EFI_NO_MEDIA;
  }

  // Primary GPT header starts at LBA 1.
  Status = DiskIo->ReadDisk (DiskIo, BlockIo->Media->MediaId, BlockIo->Media->BlockSize,
                             sizeof (HeaderBuf), HeaderBuf);
  if (EFI_ERROR (Status)) {
    return Status;
  }

  if (!TbGptParseHeader (HeaderBuf, sizeof (HeaderBuf), BlockIo->Media->BlockSize, Meta)) {
    return EFI_NOT_FOUND;
  }

  EntriesSize = (UINTN)Meta->NumberOfPartitionEntries * (UINTN)Meta->SizeOfPartitionEntry;
  Entries = AllocatePool (EntriesSize);
  if (Entries == NULL) {
    return EFI_OUT_OF_RESOURCES;
  }

  Status = DiskIo->ReadDisk (DiskIo, BlockIo->Media->MediaId,
                             MultU64x32 (Meta->PartitionEntryLba, BlockIo->Media->BlockSize),
                             EntriesSize, Entries);
  if (EFI_ERROR (Status)) {
    FreePool (Entries);
    return Status;
  }

  if (!TbGptVerifyEntriesCrc (Entries, Meta)) {
    FreePool (Entries);
    return EFI_CRC_ERROR;
  }

  *EntriesOut = Entries;
  return EFI_SUCCESS;
}

STATIC
EFI_STATUS
InspectSlotOnDisk (
  IN EFI_BLOCK_IO_PROTOCOL  *BlockIo,
  IN EFI_DISK_IO_PROTOCOL   *DiskIo
  )
{
  EFI_STATUS   Status;
  TB_GPT_META  Meta;
  UINT8        *Entries;
  UINT32       Index;
  UINTN        Switchable = 0;
  UINTN        CurrentlyActiveTarget = 0;

  Status = ReadAndValidateGpt (BlockIo, DiskIo, &Meta, &Entries);
  if (EFI_ERROR (Status)) {
    return Status;
  }

  for (Index = 0; Index < Meta.NumberOfPartitionEntries; Index++) {
    UINT8     *Entry = Entries + (UINTN)Index * Meta.SizeOfPartitionEntry;
    uint16_t  Name[37];
    uint64_t  Attrs;
    BOOLEAN   IsTarget;

    if (TbGptEntryIsEmpty (Entry)) {
      continue;
    }

    TbGptReadEntryName (Entry, Name);
    if (!TbGptIsSwitchableName (Name)) {
      continue;
    }

    Attrs = TbGptReadLe64 (Entry + 48);
    IsTarget = (TbGptSlotSuffixChar (Name, 36) == (uint16_t)TargetSuffix[1]);
    if (IsTarget && ((Attrs & TB_AB_ATTR_SLOT_ACTIVE) != 0ULL)) {
      CurrentlyActiveTarget++;
    }
    Switchable++;
  }

  FreePool (Entries);

  if (Switchable == 0) {
    return EFI_NOT_FOUND;
  }

  // Write-back stays read-only until UFS BlockIo is verified on hardware.
  Print (L"SlotSwitch: verified GPT (%u entries), %u switchable A/B entries (%u active on %s)\n",
         Meta.NumberOfPartitionEntries, (UINT32)Switchable,
         (UINT32)CurrentlyActiveTarget, TargetSuffix);
  return EFI_SUCCESS;
}

EFI_STATUS
EFIAPI
SlotSwitchEntry (
  IN EFI_HANDLE        ImageHandle,
  IN EFI_SYSTEM_TABLE  *SystemTable
  )
{
  EFI_STATUS                 Status;
  EFI_HANDLE                 *Handles;
  UINTN                      HandleCount;
  UINTN                      Index;
  EFI_LOADED_IMAGE_PROTOCOL  *Loaded;
  CHAR16                     *LoadOptions;
  UINTN                      DisksFound = 0;

  (VOID)SystemTable;

  // Resolve target slot from LoadOptions ("a" or "b").
  StrCpyS (TargetSuffix, sizeof (TargetSuffix) / sizeof (CHAR16), L"_b");
  Status = gBS->HandleProtocol (ImageHandle, &gEfiLoadedImageProtocolGuid, (VOID **)&Loaded);
  if (!EFI_ERROR (Status) && Loaded->LoadOptions != NULL && Loaded->LoadOptionsSize >= sizeof (CHAR16)) {
    LoadOptions = (CHAR16 *)Loaded->LoadOptions;
    if (LoadOptions[0] == L'a' || LoadOptions[0] == L'b') {
      TargetSuffix[1] = LoadOptions[0];
    }
  }
  Print (L"SlotSwitch: target slot %s\n", TargetSuffix);

  Status = gBS->LocateHandleBuffer (ByProtocol, &gEfiBlockIoProtocolGuid, NULL, &HandleCount, &Handles);
  if (EFI_ERROR (Status)) {
    Print (L"SlotSwitch: no BlockIo handles (%r) -> UFS NOT published\n", Status);
    return Status;
  }

  for (Index = 0; Index < HandleCount; Index++) {
    EFI_BLOCK_IO_PROTOCOL  *BlockIo;
    EFI_DISK_IO_PROTOCOL   *DiskIo;

    Status = gBS->HandleProtocol (Handles[Index], &gEfiBlockIoProtocolGuid, (VOID **)&BlockIo);
    if (EFI_ERROR (Status)) {
      continue;
    }
    if (BlockIo->Media == NULL || BlockIo->Media->LogicalPartition) {
      continue;
    }

    Status = gBS->HandleProtocol (Handles[Index], &gEfiDiskIoProtocolGuid, (VOID **)&DiskIo);
    if (EFI_ERROR (Status)) {
      continue;
    }

    Status = InspectSlotOnDisk (BlockIo, DiskIo);
    if (!EFI_ERROR (Status)) {
      DisksFound++;
    }
  }

  FreePool (Handles);

  if (DisksFound == 0) {
    Print (L"SlotSwitch: no GPT disk with A/B slots found\n");
    return EFI_NOT_FOUND;
  }

  Print (L"SlotSwitch: inspected %u A/B GPT disk(s)\n", (UINT32)DisksFound);
  return EFI_SUCCESS;
}

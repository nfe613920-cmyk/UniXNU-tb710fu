/** @file
  Portable read-only GPT header/CRC32 and Android A/B slot name helpers.
  Shared between Tb520fuSlotSwitch, Tb520fuDiagDxe, and C11 host unit tests.

  SPDX-License-Identifier: BSD-2-Clause-Patent
**/
#ifndef TB520FU_GPT_H_
#define TB520FU_GPT_H_

#ifdef TB520FU_GPT_HOST_TEST
#include <stddef.h>
#include <stdint.h>
#else
#include <Uefi.h>
typedef UINT8   uint8_t;
typedef UINT16  uint16_t;
typedef UINT32  uint32_t;
typedef UINT64  uint64_t;
typedef UINTN   size_t;
#endif

#define TB_GPT_SIGNATURE              0x5452415020494645ULL
#define TB_GPT_HEADER_MIN_SIZE        92U
#define TB_GPT_HEADER_MAX_SIZE        512U
#define TB_GPT_MAX_ENTRIES            4096U
#define TB_GPT_ENTRY_MIN_SIZE         128U
#define TB_GPT_ENTRY_MAX_SIZE         1024U
#define TB_AB_ATTR_SLOT_ACTIVE        0x1ULL

typedef struct {
  uint64_t  PartitionEntryLba;
  uint32_t  NumberOfPartitionEntries;
  uint32_t  SizeOfPartitionEntry;
  uint32_t  PartitionEntryArrayCrc32;
  uint64_t  FirstUsableLba;
  uint64_t  LastUsableLba;
} TB_GPT_META;

static inline uint32_t
TbGptReadLe32 (
  const uint8_t  *P
  )
{
  return (uint32_t)P[0] | ((uint32_t)P[1] << 8) |
         ((uint32_t)P[2] << 16) | ((uint32_t)P[3] << 24);
}

static inline uint64_t
TbGptReadLe64 (
  const uint8_t  *P
  )
{
  return (uint64_t)TbGptReadLe32 (P) | ((uint64_t)TbGptReadLe32 (P + 4) << 32);
}

static inline uint16_t
TbGptReadLe16 (
  const uint8_t  *P
  )
{
  return (uint16_t)P[0] | ((uint16_t)P[1] << 8);
}

static inline uint32_t
TbGptCrc32 (
  const uint8_t  *Data,
  size_t         Length
  )
{
  uint32_t  Crc = 0xFFFFFFFFU;
  size_t    Idx;
  unsigned  Bit;

  for (Idx = 0; Idx < Length; Idx++) {
    Crc ^= Data[Idx];
    for (Bit = 0; Bit < 8; Bit++) {
      Crc = (Crc >> 1) ^ ((0U - (Crc & 1U)) & 0xEDB88320U);
    }
  }
  return Crc ^ 0xFFFFFFFFU;
}

/*
 * Validate a primary/backup GPT header buffer read from LBA 1 (or backup LBA).
 * Returns 1 on valid signature + HeaderSize + CRC32 + bounded entry geometry.
 */
static inline int
TbGptParseHeader (
  const uint8_t  *Hdr,
  size_t         HdrBytes,
  uint32_t       BlockSize,
  TB_GPT_META    *Meta
  )
{
  uint8_t   Scratch[TB_GPT_HEADER_MAX_SIZE];
  uint32_t  HeaderSize;
  uint32_t  StoredCrc;
  uint32_t  CalcCrc;
  uint32_t  NumEntries;
  uint32_t  EntrySize;

  if (Hdr == 0 || Meta == 0 || HdrBytes < TB_GPT_HEADER_MIN_SIZE || BlockSize < 512U) {
    return 0;
  }
  if ((BlockSize & (BlockSize - 1U)) != 0U) {
    return 0;
  }
  if (TbGptReadLe64 (Hdr) != TB_GPT_SIGNATURE) {
    return 0;
  }
  HeaderSize = TbGptReadLe32 (Hdr + 12);
  if (HeaderSize < TB_GPT_HEADER_MIN_SIZE || HeaderSize > TB_GPT_HEADER_MAX_SIZE ||
      HeaderSize > HdrBytes || HeaderSize > BlockSize) {
    return 0;
  }
  StoredCrc = TbGptReadLe32 (Hdr + 16);
  for (uint32_t i = 0; i < HeaderSize; i++) {
    Scratch[i] = Hdr[i];
  }
  Scratch[16] = 0;
  Scratch[17] = 0;
  Scratch[18] = 0;
  Scratch[19] = 0;
  CalcCrc = TbGptCrc32 (Scratch, HeaderSize);
  if (CalcCrc != StoredCrc) {
    return 0;
  }

  NumEntries = TbGptReadLe32 (Hdr + 80);
  EntrySize  = TbGptReadLe32 (Hdr + 84);
  if (NumEntries == 0 || NumEntries > TB_GPT_MAX_ENTRIES ||
      EntrySize < TB_GPT_ENTRY_MIN_SIZE || EntrySize > TB_GPT_ENTRY_MAX_SIZE ||
      (EntrySize % 8U) != 0U) {
    return 0;
  }

  Meta->FirstUsableLba           = TbGptReadLe64 (Hdr + 40);
  Meta->LastUsableLba            = TbGptReadLe64 (Hdr + 48);
  Meta->PartitionEntryLba        = TbGptReadLe64 (Hdr + 72);
  Meta->NumberOfPartitionEntries = NumEntries;
  Meta->SizeOfPartitionEntry     = EntrySize;
  Meta->PartitionEntryArrayCrc32 = TbGptReadLe32 (Hdr + 88);
  return 1;
}

static inline int
TbGptVerifyEntriesCrc (
  const uint8_t      *Entries,
  const TB_GPT_META  *Meta
  )
{
  size_t  Total;
  if (Entries == 0 || Meta == 0 ||
      Meta->NumberOfPartitionEntries == 0 ||
      Meta->NumberOfPartitionEntries > TB_GPT_MAX_ENTRIES ||
      Meta->SizeOfPartitionEntry < TB_GPT_ENTRY_MIN_SIZE ||
      Meta->SizeOfPartitionEntry > TB_GPT_ENTRY_MAX_SIZE) {
    return 0;
  }
  Total = (size_t)Meta->NumberOfPartitionEntries * (size_t)Meta->SizeOfPartitionEntry;
  return TbGptCrc32 (Entries, Total) == Meta->PartitionEntryArrayCrc32;
}

static inline int
TbGptEntryIsEmpty (
  const uint8_t  *EntryBytes
  )
{
  if (EntryBytes == 0) {
    return 1;
  }
  for (unsigned i = 0; i < 16; i++) {
    if (EntryBytes[i] != 0) {
      return 0;
    }
  }
  return 1;
}

/* Read bounded UCS-2 name (up to 36 UTF-16 code units starting at entry + 56). */
static inline size_t
TbGptReadEntryName (
  const uint8_t  *EntryBytes,
  uint16_t       NameOut[37]
  )
{
  size_t  Len = 0;
  if (EntryBytes == 0 || NameOut == 0) {
    return 0;
  }
  for (size_t i = 0; i < 36; i++) {
    uint16_t Ch = TbGptReadLe16 (EntryBytes + 56 + i * 2);
    if (Ch == 0) {
      break;
    }
    NameOut[Len++] = Ch;
  }
  NameOut[Len] = 0;
  return Len;
}

/* Returns 'a' or 'b' if Name ends with _a or _b (bounded to 36 code units), else 0. */
static inline uint16_t
TbGptSlotSuffixChar (
  const uint16_t  *Name,
  size_t          MaxChars
  )
{
  size_t  Len = 0;
  if (Name == 0) {
    return 0;
  }
  while (Len < MaxChars && Name[Len] != 0) {
    Len++;
  }
  if (Len < 2 || Name[Len - 2] != (uint16_t)'_') {
    return 0;
  }
  if (Name[Len - 1] == (uint16_t)'a' || Name[Len - 1] == (uint16_t)'b') {
    return Name[Len - 1];
  }
  return 0;
}

static inline int
TbGptAsciiEqN (
  const uint16_t  *Wide,
  const char      *Ascii,
  size_t          Len
  )
{
  for (size_t i = 0; i < Len; i++) {
    if (Wide[i] != (uint16_t)(unsigned char)Ascii[i]) {
      return 0;
    }
  }
  return 1;
}

/* Strict A/B slot partition check: PartitionName must equal "<prefix>_a" or "<prefix>_b". */
static inline int
TbGptIsSwitchableName (
  const uint16_t  *Name
  )
{
  static const char *const Prefixes[] = {
    "boot",
    "init_boot",
    "vendor_boot",
    "recovery",
    "dtbo",
    "vbmeta",
    "vbmeta_system",
    "uefi",
  };
  size_t  Len = 0;

  if (Name == 0) {
    return 0;
  }
  while (Len < 36 && Name[Len] != 0) {
    Len++;
  }
  if (TbGptSlotSuffixChar (Name, Len) == 0) {
    return 0;
  }
  for (size_t i = 0; i < sizeof (Prefixes) / sizeof (Prefixes[0]); i++) {
    size_t  PLen = 0;
    while (Prefixes[i][PLen] != '\0') {
      PLen++;
    }
    if (Len == PLen + 2 && TbGptAsciiEqN (Name, Prefixes[i], PLen)) {
      return 1;
    }
  }
  return 0;
}

#endif

/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#define TB520FU_GPT_HOST_TEST
#include "../../../Include/Tb520fuGpt.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void put16(uint8_t *p, uint16_t v)
{
  p[0] = (uint8_t)v;
  p[1] = (uint8_t)(v >> 8);
}

static void put32(uint8_t *p, uint32_t v)
{
  p[0] = (uint8_t)v;
  p[1] = (uint8_t)(v >> 8);
  p[2] = (uint8_t)(v >> 16);
  p[3] = (uint8_t)(v >> 24);
}

static void put64(uint8_t *p, uint64_t v)
{
  put32(p, (uint32_t)v);
  put32(p + 4, (uint32_t)(v >> 32));
}

static void set_name(uint8_t *entry, const char *ascii)
{
  memset(entry + 56, 0, 72);
  for (size_t i = 0; ascii[i] != '\0' && i < 36; i++) {
    put16(entry + 56 + i * 2, (uint16_t)(unsigned char)ascii[i]);
  }
}

static void make_gpt(uint8_t *hdr, uint8_t *entries, uint32_t num_entries, uint32_t entry_size)
{
  memset(hdr, 0, 512);
  put64(hdr + 0, TB_GPT_SIGNATURE);
  put32(hdr + 8, 0x00010000U);
  put32(hdr + 12, 92U);
  put64(hdr + 24, 1ULL);
  put64(hdr + 40, 34ULL);
  put64(hdr + 48, 60884986ULL);
  put64(hdr + 72, 2ULL);
  put32(hdr + 80, num_entries);
  put32(hdr + 84, entry_size);
  uint32_t ecrc = TbGptCrc32(entries, (size_t)num_entries * entry_size);
  put32(hdr + 88, ecrc);
  uint32_t hcrc = TbGptCrc32(hdr, 92U);
  put32(hdr + 16, hcrc);
}

int main(void)
{
  uint8_t hdr[512];
  uint8_t *entries = calloc(32, 128);
  TB_GPT_META meta;
  assert(entries != NULL);

  /* Sparse layout: entry 0 empty, entry 1 = boot_a, entry 5 = boot_b active, entry 15 = userdata. */
  entries[1 * 128 + 0] = 0xAA;
  set_name(entries + 1 * 128, "boot_a");
  put64(entries + 1 * 128 + 48, 0ULL);

  entries[5 * 128 + 0] = 0xBB;
  set_name(entries + 5 * 128, "boot_b");
  put64(entries + 5 * 128 + 48, TB_AB_ATTR_SLOT_ACTIVE);

  entries[8 * 128 + 0] = 0xCC;
  set_name(entries + 8 * 128, "boot_foobar_a");

  entries[15 * 128 + 0] = 0xDD;
  set_name(entries + 15 * 128, "userdata");

  make_gpt(hdr, entries, 32, 128);
  assert(TbGptParseHeader(hdr, sizeof(hdr), 4096U, &meta) == 1);
  assert(meta.NumberOfPartitionEntries == 32 && meta.SizeOfPartitionEntry == 128);
  assert(TbGptVerifyEntriesCrc(entries, &meta) == 1);

  /* Header CRC corruption must reject cleanly. */
  hdr[40] ^= 0x01;
  assert(TbGptParseHeader(hdr, sizeof(hdr), 4096U, &meta) == 0);
  make_gpt(hdr, entries, 32, 128);

  /* Non-power-of-two block size or truncated header rejects cleanly. */
  assert(TbGptParseHeader(hdr, sizeof(hdr), 3000U, &meta) == 0);
  assert(TbGptParseHeader(hdr, 91U, 4096U, &meta) == 0);
  assert(TbGptParseHeader(NULL, sizeof(hdr), 4096U, &meta) == 0);

  /* Signature mismatch rejects cleanly. */
  hdr[0] ^= 0x10;
  assert(TbGptParseHeader(hdr, sizeof(hdr), 4096U, &meta) == 0);
  make_gpt(hdr, entries, 32, 128);

  /* Entry CRC mismatch rejects cleanly. */
  entries[5 * 128 + 60] ^= 0x02;
  assert(TbGptVerifyEntriesCrc(entries, &meta) == 0);
  entries[5 * 128 + 60] ^= 0x02;
  assert(TbGptVerifyEntriesCrc(entries, &meta) == 1);

  /* Verify sparse scanning and strict A/B suffix rules. */
  uint16_t name[37];
  assert(TbGptEntryIsEmpty(entries + 0 * 128) == 1);
  assert(TbGptEntryIsEmpty(entries + 1 * 128) == 0);

  TbGptReadEntryName(entries + 1 * 128, name);
  assert(TbGptSlotSuffixChar(name, 36) == 'a');
  assert(TbGptIsSwitchableName(name) == 1);

  TbGptReadEntryName(entries + 5 * 128, name);
  assert(TbGptSlotSuffixChar(name, 36) == 'b');
  assert(TbGptIsSwitchableName(name) == 1);

  TbGptReadEntryName(entries + 8 * 128, name);
  assert(TbGptSlotSuffixChar(name, 36) == 'a');
  assert(TbGptIsSwitchableName(name) == 0);

  TbGptReadEntryName(entries + 15 * 128, name);
  assert(TbGptSlotSuffixChar(name, 36) == 0);
  assert(TbGptIsSwitchableName(name) == 0);

  free(entries);
  puts("PASS: GPT header/entries CRC32, sparse scan, and strict A/B partition matching");
  return 0;
}

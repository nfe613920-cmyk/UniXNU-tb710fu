// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t UINT8;
typedef uint16_t UINT16;
typedef uint32_t UINT32;
typedef uint64_t UINT64;
typedef size_t UINTN;
typedef char CHAR8;
typedef bool BOOLEAN;
typedef void VOID;
#define TRUE true
#define FALSE false
static inline VOID CopyMem(VOID *dst, const VOID *src, UINTN len) { if (len) memmove(dst, src, len); }
static inline VOID ZeroMem(VOID *dst, UINTN len) { if (len) memset(dst, 0, len); }
static inline VOID SetMem(VOID *dst, UINTN len, UINT8 val) { if (len) memset(dst, val, len); }
static inline int CompareMem(const VOID *a, const VOID *b, UINTN len) { return memcmp(a, b, len); }
static UINT16 darwin_le16(const UINT8 *p)
{
    return (UINT16)p[0] | ((UINT16)p[1] << 8);
}

static VOID darwin_put_le16(UINT8 *p, UINT16 v)
{
    p[0] = (UINT8)v;
    p[1] = (UINT8)(v >> 8);
}

static UINT32 darwin_le32(const UINT8 *p)
{
    return (UINT32)p[0] | ((UINT32)p[1] << 8) | ((UINT32)p[2] << 16) | ((UINT32)p[3] << 24);
}

static VOID darwin_put_le32(UINT8 *p, UINT32 v)
{
    p[0] = (UINT8)v;
    p[1] = (UINT8)(v >> 8);
    p[2] = (UINT8)(v >> 16);
    p[3] = (UINT8)(v >> 24);
}

static UINT32 darwin_crc32(const UINT8 *d, UINTN n)
{
    UINT32 c = 0xFFFFFFFFU;
    for (UINTN i = 0; i < n; ++i) {
        c ^= d[i];
        for (UINTN b = 0; b < 8U; ++b) c = (c >> 1) ^ (0xEDB88320U & (0U - (c & 1U)));
    }
    return ~c;
}

static BOOLEAN darwin_cstr_eq(const CHAR8 *a, const CHAR8 *b)
{
    while (*a && *a == *b) {
        ++a;
        ++b;
    }
    return *a == *b;
}

static BOOLEAN darwin_hex_nibble(CHAR8 c, UINT8 *out)
{
    if (c >= '0' && c <= '9') { *out = (UINT8)(c - '0'); return TRUE; }
    if (c >= 'a' && c <= 'f') { *out = (UINT8)(c - 'a' + 10); return TRUE; }
    if (c >= 'A' && c <= 'F') { *out = (UINT8)(c - 'A' + 10); return TRUE; }
    return FALSE;
}

// Mirrors XNU iokit/Kernel/IONVRAM.cpp parseVariableName() + libkern/uuid/uuid.c uuid_parse().
static BOOLEAN darwin_parse_nvram_key(const CHAR8 *key, UINTN key_len,
                                      const UINT8 default_guid[16],
                                      UINT8 out_guid[16], const CHAR8 **out_name, UINTN *out_nlen)
{
    if (key_len > 37U && key[36] == ':' &&
        key[8] == '-' && key[13] == '-' && key[18] == '-' && key[23] == '-') {
        UINT8 parsed[16];
        UINTN pos = 0, byte_idx = 0;
        BOOLEAN ok = TRUE;
        while (pos < 36U) {
            if (pos == 8U || pos == 13U || pos == 18U || pos == 23U) {
                ++pos;
                continue;
            }
            UINT8 hi = 0, lo = 0;
            if (!darwin_hex_nibble(key[pos], &hi) || !darwin_hex_nibble(key[pos + 1U], &lo)) {
                ok = FALSE;
                break;
            }
            parsed[byte_idx++] = (UINT8)((hi << 4) | lo);
            pos += 2U;
        }
        if (ok && byte_idx == 16U) {
            CopyMem(out_guid, parsed, 16U);
            *out_name = key + 37U;
            *out_nlen = key_len - 37U;
            return TRUE;
        }
    }
    CopyMem(out_guid, default_guid, 16U);
    *out_name = key;
    *out_nlen = key_len;
    return FALSE;
}

// IONVRAMSystemVariableList from XNU iokit/IOKit/IOKitKeysPrivate.h:170-190.
static BOOLEAN darwin_is_system_var(const CHAR8 *name)
{
    static const CHAR8 *const kSystemVars[] = {
        "allow-root-hash-mismatch",
        "auto-boot",
        "auto-boot-halt-stage",
        "base-system-path",
        "boot-args",
        "boot-command",
        "boot-image",
        "bootdelay",
        "com.apple.System.boot-nonce",
        "darkboot",
        "emu",
        "one-time-boot-command",
        "policy-nonce-digests",
        "prevent-restores",
        "prev-lang:kbd",
        "root-live-fs",
        "sep-debug-args",
        "StartupMute",
        "SystemAudioVolume",
        "SystemAudioVolumeExtension",
        "SystemAudioVolumeSaved",
    };
    for (UINTN i = 0; i < sizeof(kSystemVars) / sizeof(kSystemVars[0]); ++i) {
        if (darwin_cstr_eq(name, kSystemVars[i])) return TRUE;
    }
    return FALSE;
}

// Parses an Apple Silicon V3 NVRAM image (/chosen/nvram-proxy-data), routes the key by GUID and
// IONVRAMSystemVariableList (XNU IONVRAM.cpp:547-574 / IONVRAMV3Handler.cpp:901-916), replaces an existing entry or
// appends a new one with IEEE CRC-32, and fills the free tail with 0xFF. Leaves nv untouched on failure.
BOOLEAN darwin_nvram_set_var(UINT8 *nv, UINTN sz, const CHAR8 *name, const UINT8 *val, UINTN vlen)
{
    enum {
        V3_STORE_HDR_BYTES = 24,
        V3_VAR_HDR_BYTES = 36,
        V3_STORE_SIG = 0x4E565633U,  // 'NVV3' (IONVRAMV3Handler.cpp:31)
        V3_STORE_VER = 1U,           // VARIABLE_STORE_VERSION (IONVRAMV3Handler.cpp:34)
        V3_VAR_DATA = 0x55AAU,       // VARIABLE_DATA (IONVRAMV3Handler.cpp:36)
        V3_VAR_ADDED = 0x7FU,        // VAR_ADDED (IONVRAMV3Handler.cpp:43)
    };
    // 40A0DDD2-77F8-4392-B4A3-1E7304206516 (IONVRAM.cpp:189)
    static const UINT8 kAppleSystemGuid[16] = {
        0x40, 0xA0, 0xDD, 0xD2, 0x77, 0xF8, 0x43, 0x92, 0xB4, 0xA3, 0x1E, 0x73, 0x04, 0x20, 0x65, 0x16
    };
    // 7C436110-AB2A-4BBB-A880-FE41995C9F82 (IONVRAM.cpp:193)
    static const UINT8 kAppleCommonGuid[16] = {
        0x7C, 0x43, 0x61, 0x10, 0xAB, 0x2A, 0x4B, 0xBB, 0xA8, 0x80, 0xFE, 0x41, 0x99, 0x5C, 0x9F, 0x82
    };

    if (!nv || !name || !name[0] || (!val && vlen) || sz < V3_STORE_HDR_BYTES || sz > 0xFFFFFFFFU || vlen > sz)
        return FALSE;

    UINTN full_len = 0;
    while (name[full_len]) {
        if (name[full_len] == '=' || full_len >= sz) return FALSE;
        ++full_len;
    }

    // Validate v3_store_header (IONVRAMV3Handler.cpp:53-63,97-99,611-616).
    if (darwin_le32(nv) != V3_STORE_SIG || darwin_le32(nv + 4U) != (UINT32)sz || nv[14] != V3_STORE_VER)
        return FALSE;
    UINTN system_cap = darwin_le32(nv + 16U);
    UINTN common_raw = darwin_le32(nv + 20U);
    if (common_raw < V3_STORE_HDR_BYTES || system_cap > sz || common_raw > sz - system_cap ||
        system_cap + common_raw != sz)
        return FALSE;
    UINTN common_cap = common_raw - V3_STORE_HDR_BYTES;

    // Resolve GUID and target region (IONVRAMV3Handler.cpp:901-916).
    UINT8 raw_guid[16], dest_guid[16];
    const CHAR8 *var_name = NULL;
    UINTN var_nlen = 0;
    darwin_parse_nvram_key(name, full_len, kAppleCommonGuid, raw_guid, &var_name, &var_nlen);
    if (!var_nlen || var_nlen >= sz) return FALSE;
    BOOLEAN is_sys_var = !CompareMem(raw_guid, kAppleSystemGuid, 16U) || darwin_is_system_var(var_name);
    if (system_cap != 0U) {
        CopyMem(dest_guid, is_sys_var ? kAppleSystemGuid : raw_guid, 16U);
    } else {
        CopyMem(dest_guid, is_sys_var ? kAppleCommonGuid : raw_guid, 16U);
    }
    BOOLEAN dest_is_sys = (system_cap != 0U) && is_sys_var;

    // Scan existing entries and verify the trailing 0xFF free area before mutating nv.
    UINTN off = V3_STORE_HDR_BYTES, match_off = 0, match_len = 0;
    UINTN sys_used = 0, com_used = 0;
    BOOLEAN found = FALSE;
    while (off < sz) {
        if (nv[off] == 0xFFU) {
            for (UINTN i = off; i < sz; ++i) {
                if (nv[i] != 0xFFU) return FALSE;
            }
            break;
        }
        if (sz - off <= V3_VAR_HDR_BYTES) return FALSE;
        const UINT8 *vh = nv + off;
        if (darwin_le16(vh) != V3_VAR_DATA || vh[2] != V3_VAR_ADDED) return FALSE;
        UINTN entry_nlen = darwin_le32(vh + 8U);
        UINTN entry_dlen = darwin_le32(vh + 12U);
        if (entry_nlen < 2U || entry_nlen > sz - off - V3_VAR_HDR_BYTES ||
            entry_dlen > sz - off - V3_VAR_HDR_BYTES - entry_nlen)
            return FALSE;
        const UINT8 *entry_name = vh + V3_VAR_HDR_BYTES;
        if (entry_name[entry_nlen - 1U] != '\0') return FALSE;
        for (UINTN i = 0; i < entry_nlen - 1U; ++i) {
            if (!entry_name[i] || entry_name[i] == '=') return FALSE;
        }
        const UINT8 *entry_data = entry_name + entry_nlen;
        if (darwin_crc32(entry_data, entry_dlen) != darwin_le32(vh + 32U)) return FALSE;

        UINTN entry_len = V3_VAR_HDR_BYTES + entry_nlen + entry_dlen;
        BOOLEAN entry_is_sys = (system_cap != 0U) && !CompareMem(vh + 16U, kAppleSystemGuid, 16U);
        if (entry_is_sys) {
            if (entry_len > system_cap - sys_used) return FALSE;
            sys_used += entry_len;
        } else {
            if (entry_len > common_cap - com_used) return FALSE;
            com_used += entry_len;
        }

        if (!CompareMem(vh + 16U, dest_guid, 16U) && entry_nlen == var_nlen + 1U &&
            !CompareMem(entry_name, var_name, var_nlen)) {
            if (found) return FALSE;
            found = TRUE;
            match_off = off;
            match_len = entry_len;
        }
        off += entry_len;
    }
    UINTN used_end = off;

    if (var_nlen + 1U > sz - V3_VAR_HDR_BYTES || vlen > sz - V3_VAR_HDR_BYTES - (var_nlen + 1U))
        return FALSE;
    UINTN new_len = V3_VAR_HDR_BYTES + var_nlen + 1U + vlen;
    UINTN region_cap = dest_is_sys ? system_cap : common_cap;
    UINTN region_used = dest_is_sys ? sys_used : com_used;
    if (new_len > region_cap - (region_used - match_len)) return FALSE;

    // Commit in-place: shift tail if replacing with a different size, write v3_var_header + name + data, 0xFF-fill tail.
    UINTN write_at = found ? match_off : used_end;
    if (found && new_len != match_len)
        CopyMem(nv + match_off + new_len, nv + match_off + match_len, used_end - (match_off + match_len));

    UINT8 *vh = nv + write_at;
    ZeroMem(vh, V3_VAR_HDR_BYTES);
    darwin_put_le16(vh, V3_VAR_DATA);
    vh[2] = V3_VAR_ADDED;
    darwin_put_le32(vh + 8U, (UINT32)(var_nlen + 1U));
    darwin_put_le32(vh + 12U, (UINT32)vlen);
    CopyMem(vh + 16U, dest_guid, 16U);
    darwin_put_le32(vh + 32U, darwin_crc32(val, vlen));
    CopyMem(vh + V3_VAR_HDR_BYTES, var_name, var_nlen + 1U);
    if (vlen) CopyMem(vh + V3_VAR_HDR_BYTES + var_nlen + 1U, val, vlen);

    UINTN new_used_end = used_end - match_len + new_len;
    SetMem(nv + new_used_end, sz - new_used_end, 0xFFU);
    return TRUE;
}

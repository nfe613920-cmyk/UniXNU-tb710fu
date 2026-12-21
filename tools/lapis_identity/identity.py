# SPDX-License-Identifier: BSD-2-Clause-Patent
"""DRID v2 identity for an existing lapis installation.

Keep the installed ECID and radio MAC. Only the serial and MLB are new.
The host supplies the same record to every build for this tablet.

Version 2 layout (64 bytes), compatible with DarwinBundle.c:

  offset  bytes  field
       0      4  magic "DRID"
       4      2  version, little-endian: 2
       6      2  zero
       8      8  ECID: /chosen/unique-chip-id (little-endian u64), not all zero
      16      6  Wi-Fi MAC (and NVRAM ROM), first byte first: unicast, not all zero
      22      6  zero
      28     10  serial number: 10 uppercase ASCII alphanumeric characters
      38     17  MLB: 17 uppercase ASCII alphanumeric characters
      55      5  zero
      60      4  CRC-32 (IEEE 802.3, as zlib.crc32) of bytes 0-59, little-endian
"""
import secrets
import struct
import zlib

MAGIC = b'DRID'
VERSION = 2
BYTES = 64
SERIAL_LEN = 10
MLB_LEN = 17
ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'
_VALID = frozenset(b'0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ')


def _check_ecid_mac(ecid, mac):
    if len(ecid) != 8 or not any(ecid):
        raise ValueError('The ECID must be 8 bytes, not all zero')
    if len(mac) != 6 or mac[0] & 1 or not any(mac):
        raise ValueError('The Wi-Fi MAC must be a 6-byte unicast address')


def _check_token(value, length, label):
    raw = value.encode('ascii') if isinstance(value, str) else bytes(value)
    if len(raw) != length or any(b not in _VALID for b in raw):
        raise ValueError(f'The {label} must be {length} uppercase ASCII alphanumeric characters')
    return raw


def _random_token(length):
    return ''.join(secrets.choice(ALPHABET) for _ in range(length))


def pack(ecid, mac, serial, mlb):
    """Pack a 64-byte version 2 IDENTITY.BIN record."""
    _check_ecid_mac(ecid, mac)
    serial_bytes = _check_token(serial, SERIAL_LEN, 'serial')
    mlb_bytes = _check_token(mlb, MLB_LEN, 'MLB')
    body = (MAGIC + struct.pack('<HH', VERSION, 0) + bytes(ecid) + bytes(mac)
            + bytes(6) + serial_bytes + mlb_bytes + bytes(5))
    return body + struct.pack('<I', zlib.crc32(body))


def unpack(data):
    """Return (ECID, MAC, serial, MLB) of a valid v2 file; ValueError otherwise."""
    if len(data) != BYTES or data[:4] != MAGIC:
        raise ValueError('Not a version 2 identity file')
    ver, res = struct.unpack_from('<HH', data, 4)
    if ver != VERSION or res or any(data[22:28]) or any(data[55:60]):
        raise ValueError('Not a version 2 identity file')
    if struct.unpack_from('<I', data, 60)[0] != zlib.crc32(data[:60]):
        raise ValueError('Identity file checksum differs')
    ecid, mac = bytes(data[8:16]), bytes(data[16:22])
    _check_ecid_mac(ecid, mac)
    serial = _check_token(data[28:38], SERIAL_LEN, 'serial').decode('ascii')
    mlb = _check_token(data[38:55], MLB_LEN, 'MLB').decode('ascii')
    return ecid, mac, serial, mlb


def generate(ecid, mac):
    return pack(ecid, mac, _random_token(SERIAL_LEN), _random_token(MLB_LEN))

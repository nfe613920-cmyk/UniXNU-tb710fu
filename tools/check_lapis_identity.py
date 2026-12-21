#!/usr/bin/env python3
"""Check one lapis release against its local installation record."""
from pathlib import Path
import subprocess
import sys
import tempfile
import zlib

from lapis_adt_identity import apply_identity, chosen_properties, empty_nvram_proxy, identity, read_nodes


def check(deps, build):
    record = deps / 'identity/lapis/IDENTITY.BIN'
    raw = record.read_bytes()
    ecid, mac, serial, mlb = identity.unpack(raw)
    source = (deps / 'work/UniXNU-tb520fu/.work/lapis/release01/lapis_8g9.adt').read_bytes()
    images = build / 'images'
    fat = (images / 'payload.fat').read_bytes()
    temp = (images / 'tb520fu-xnu-release01.img').read_bytes()
    assert zlib.decompress(temp[4096:], 31).endswith(fat)
    with (images / 'vendor_boot.img').open('rb') as vendor:
        vendor.seek(4096)
        assert vendor.read(len(fat)) == fat
    adt = subprocess.check_output(['mtype', '-i', images / 'payload.fat',
                                   '::/EFI/UniXNU/Payloads/kernel.macho.adt'])
    assert adt == apply_identity(source, raw, build / 'nvram.so')
    tree = read_nodes(adt)
    root, chosen = dict(tree[0]), dict(chosen_properties(tree))
    assert root['serial-number'] == serial.encode() + b'\0'
    assert root['mlb-serial-number'] == mlb.encode() + b'\0'
    assert chosen['unique-chip-id'] == ecid and chosen['mac-address-wifi0'] == mac
    assert chosen['nvram-bank-size'] == (65536).to_bytes(4, 'little')
    assert chosen['nvram-raw'] == bytes(4)

    with tempfile.TemporaryDirectory(dir=build) as tmp:
        exe = Path(tmp) / 'test_nvram'
        c = Path(__file__).parent / 'lapis_identity/test_nvram.c'
        subprocess.run(['clang', '-std=c11', '-Wall', '-Wextra', '-Werror', c, '-o', exe], check=True)
        empty = Path(tmp) / 'empty.v3'
        empty.write_bytes(dict(empty_nvram_proxy())['nvram-proxy-data'])
        subprocess.run([exe, empty, record], input=chosen['nvram-proxy-data'], check=True)
    print('PASS: both payloads, repeatable ADT, original ECID, serial, MLB and GUID-scoped V3 MLB/ROM')


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())

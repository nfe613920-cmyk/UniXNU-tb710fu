#!/usr/bin/env python3
"""Provision a lapis identity once and apply it to each staged boot ADT."""
import argparse
import ctypes
from pathlib import Path

from adt_desktop_identity import add_property
from adt_set_defaults import enc_node
from check_adt_identity import name_of, read_nodes
from lapis_identity import identity
from lapis_identity.devicetree import empty_nvram_proxy


def chosen_properties(tree):
    chosen, = [node for node in tree[1] if name_of(node) == 'chosen']
    return chosen[0]


def provision(adt, record, mac):
    chosen = dict(chosen_properties(read_nodes(adt)))
    data = identity.generate(chosen['unique-chip-id'], mac)
    with record.open('xb') as output:
        output.write(data)


def apply_identity(adt, record, library):
    ecid, mac, serial, mlb = identity.unpack(record)
    tree = read_nodes(adt)
    props = chosen_properties(tree)
    chosen = dict(props)
    if chosen['unique-chip-id'] != ecid:
        raise ValueError('Identity ECID differs from the installed lapis ADT')
    add_property(tree[0], 'serial-number', serial.encode('ascii') + b'\0')
    add_property(tree[0], 'mlb-serial-number', mlb.encode('ascii') + b'\0')
    add_property(props, 'mac-address-wifi0', mac)

    set_var = ctypes.CDLL(str(library)).darwin_nvram_set_var
    set_var.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p,
                        ctypes.c_char_p, ctypes.c_size_t]
    set_var.restype = ctypes.c_bool
    # The release input carries an empty CHRP bank. V3 preserves the GUID
    # of each variable when IONVRAM builds its lookup dictionary.
    proxy = dict(empty_nvram_proxy())
    original = proxy['nvram-proxy-data']
    bank = ctypes.create_string_buffer(original, len(original))
    for name, value in [(b'MLB', mlb.encode('ascii')), (b'ROM', mac)]:
        key = b'4D1EDE05-38C7-4A6A-9CC6-4BCCA8B38C14:' + name
        if not set_var(bank, len(bank), key, value, len(value)):
            raise ValueError(f'Cannot set {name!r} in V3 NVRAM')
    proxy['nvram-proxy-data'] = bank.raw
    props[:] = [(k, v) for k, v in props if k not in proxy]
    props.extend(proxy.items())
    return enc_node(tree)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('adt', type=Path)
    parser.add_argument('record', type=Path)
    action = parser.add_subparsers(dest='command', required=True)
    action.add_parser('init').add_argument('mac', type=bytes.fromhex, help='six hex bytes without colons')
    stage = action.add_parser('stage')
    stage.add_argument('library', type=Path)
    stage.add_argument('output', type=Path)
    args = parser.parse_args()
    source = args.adt.read_bytes()
    if args.command == 'init':
        provision(source, args.record, args.mac)
    else:
        result = apply_identity(source, args.record.read_bytes(), args.library)
        args.output.write_bytes(result)
        print('PASS: lapis identity v2, original ECID, ADT serial/MLB and V3 MLB/ROM')

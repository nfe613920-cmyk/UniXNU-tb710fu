#!/usr/bin/env python3
"""Exercise the 26C5035r arm64e watchdogd connection code with simulated IOKit calls."""
from pathlib import Path
import struct
import subprocess
import sys

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import (UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_SP,
                                 UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2,
                                 UC_ARM64_REG_X3)

BASE = 0x100000000
STACK = 0x200000000


def connect(image, service, rc, port):
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    cpu.mem_map(BASE, 0x28000)
    # __TEXT, __DATA_CONST and the file-backed part of __DATA are contiguous.
    cpu.mem_write(BASE, image[:0x24000])
    cpu.mem_map(STACK, 0x10000)
    cpu.reg_write(UC_ARM64_REG_SP, STACK + 0xf000)
    cpu.reg_write(UC_ARM64_REG_LR, STACK + 0x100)
    for offset, dest in [(0x19cf8, STACK), (0x19e88, STACK + 8)]:
        cpu.mem_write(BASE + offset, struct.pack('<Q', dest))
    cpu.mem_write(STACK + 8, struct.pack('<I', 42))
    # dispatch_once completed with kern.hv_vmm_present=0, as observed on lapis.
    cpu.mem_write(BASE + 0x243d8, b'\xff' * 8)
    calls = []

    def hook(u, pc, size, data):
        offset = pc - BASE
        x0, x1, x2, x3 = (u.reg_read(r) for r in (
            UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3))
        result = 0
        if offset == 0xd058:
            assert u.mem_read(x0, 11) == b'IOWatchdog\0'
            result = STACK + 0x200
        elif offset == 0xd048:
            assert x1 == STACK + 0x200
            result = service
        elif offset == 0xd068:
            assert (x0, x1, x2) == (service, 42, 1)
            u.mem_write(x3, struct.pack('<I', port))
            calls.append('open')
            result = rc
        elif offset == 0xcfd8:
            assert x0 == service
            calls.append('release')
        elif offset == 0xd158:
            assert u.mem_read(x1, 20) == b'IOServiceOpen failed'
            assert struct.unpack('<I', u.mem_read(u.reg_read(UC_ARM64_REG_SP), 4))[0] == rc
            u.mem_write(x0, struct.pack('<Q', x1))
        elif offset == 0xd108:
            assert (b'IOServiceOpen failed' if service else b'unable to lookup watchdog KEXT') in u.mem_read(x0, 100)
            calls.append('crash')
        elif offset in (0xc948, 0xc92c, 0x2b78):
            u.emu_stop()
            return
        elif offset != 0xb664:  # log
            assert offset < 0xcfc0, hex(pc)
            return
        u.reg_write(UC_ARM64_REG_X0, result)
        u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))

    cpu.hook_add(UC_HOOK_CODE, hook)
    cpu.emu_start(BASE + 0x2acc, STACK + 0x100, count=500)
    return cpu.reg_read(UC_ARM64_REG_PC) - BASE, calls


if __name__ == '__main__':
    path = Path(sys.argv[1])
    headers = subprocess.check_output(['llvm-objdump', '--macho', '--private-headers', path], text=True)
    assert '3258367C-791C-38D8-89C8-B5DE978B556E' in headers
    image = path.read_bytes()
    assert struct.unpack_from('<3I', image) == (0xfeedfacf, 0x100000c, 0x80000002)
    for trap in (0xc948, 0xc92c):
        assert struct.unpack_from('<I', image, trap)[0] == 0xd4200020
    assert connect(image, 0, 0, 0) == (0xc948, ['crash'])
    for rc in (0xe00002c7, 0):
        assert connect(image, 99, rc, 0) == (0xc92c, ['open', 'release', 'crash'])
    assert connect(image, 99, 0, 123) == (0x2b78, ['open', 'release'])
    print('PASS: 26C5035r watchdogd missing service, open failure, null port and connected (simulated IOKit)')

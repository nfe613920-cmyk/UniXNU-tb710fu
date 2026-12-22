#!/usr/bin/env python3
"""Compare the packed lapis kernel with the TB710FU IOWatchdog ABI and run its wdt=-1 branch."""
import lzma
from pathlib import Path
import re
import struct
import subprocess
import sys
import tomllib

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import (UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_SP, UC_ARM64_REG_X0,
                                 UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X20)

REFERENCE = '58abced63c1b03c2fe5bbbafe2eabfa22ed2621d'
BASE = 0xfffffff007004000


def check_slots(source, symbols, image):
    for key, suffix in [('MetaClass', '10gMetaClassE'), ('Global', '12_gIOWatchdogE'),
                        ('C2', 'C2EPK11OSMetaClass'), ('New', 'nwEm'), ('Start', '5startEP9IOServiceyy')]:
        addr = re.search(r'kIOWatchdog' + key + r'VA\s*=\s*(0x[0-9a-f]+)', source)
        assert int(addr[1], 16) == symbols['__ZN10IOWatchdog' + suffix], key

    def slots(name):
        # The Itanium address point follows the offset-to-top and typeinfo words.
        return struct.unpack_from('<276Q', image, symbols['__ZTV' + name] - BASE + 16)

    base = slots('10IOWatchdog')
    apple = slots('21AppleARMWatchdogTimer')
    table = source.split('kWatchdogVtableDiversity[kWatchdogVtableSlots] = {')[1].split('};')[0]
    values = [int(v, 16) for v in re.findall(r'0x([0-9a-f]+)u', table)]
    assert values == [(v >> 32) & 0xffff for v in base]
    for index, method in enumerate(('14enableWatchdogEv', '15disableWatchdogEv', '14extendWatchdogEv'), 272):
        assert BASE + (base[index] & 0xffffffff) == symbols['___cxa_pure_virtual']
        assert BASE + (apple[index] & 0xffffffff) == symbols['__ZN21AppleARMWatchdogTimer' + method]
    print('PASS: five IOWatchdog symbols, 276 diversity values and enable/disable/extend slots')


def check_disabled(image, symbols, args):
    start = symbols["__ZN10IOWatchdog5startEP9IOServiceyy"] - BASE
    assert [arg for arg in args.split() if arg.startswith('wdt=')] == ['wdt=-1']
    # Run from the wdt argument lookup to the first property-publication call setup.
    # Keep PC-relative references intact by mapping the image relative to its base.
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    cpu.mem_map(0, (len(image) + 4095) & ~4095)
    cpu.mem_write(0, image)
    obj = 0x20000000
    cpu.mem_map(obj, 0x4000)
    cpu.reg_write(UC_ARM64_REG_X20, obj)
    cpu.reg_write(UC_ARM64_REG_SP, obj + 0x2000)
    cpu.mem_write(obj + 0xa8, b'\x01')
    cpu.mem_write(obj + 0x89, b'\x01' * 4)
    calls = []

    def hook(u, pc, size, data):
        x0 = u.reg_read(UC_ARM64_REG_X0)
        if pc == start + 0xa8:
            assert u.mem_read(x0, 4) == b'wdt\0' and u.reg_read(UC_ARM64_REG_X2) == 8
            u.mem_write(u.reg_read(UC_ARM64_REG_X1), struct.pack('<q', -1))
            u.reg_write(UC_ARM64_REG_X0, 1)
            calls.append('wdt')
        elif pc == start + 0x194:
            assert u.mem_read(x0, 31).startswith(b'watchdog disabled by boot-arg')
            calls.append('disabled')
        else:
            return
        u.reg_write(UC_ARM64_REG_PC, pc + 4)

    cpu.hook_add(UC_HOOK_CODE, hook)
    cpu.emu_start(start + 0x98, start + 0x1b0, count=64)
    assert cpu.reg_read(UC_ARM64_REG_PC) == start + 0x1b0 and calls == ['wdt', 'disabled']
    assert cpu.mem_read(obj + 0xa8, 1) == b'\0'  # userspaceCheckEnabled
    for method in ('21getSocWatchdogEnabledEv', '24getKernelWatchdogEnabledEv'):
        getter = symbols['__ZNK10IOWatchdog' + method] - BASE
        cpu.reg_write(UC_ARM64_REG_X0, obj)
        cpu.reg_write(UC_ARM64_REG_LR, obj + 0x1000)
        cpu.emu_start(getter, obj + 0x1000, count=8)
        assert cpu.reg_read(UC_ARM64_REG_PC) == obj + 0x1000 and cpu.reg_read(UC_ARM64_REG_X0) == 0

    print('PASS: wdt=-1 clears SoC, kernel and userspace monitoring in IOWatchdog::start (simulated boot argument)')


if __name__ == '__main__':
    build, repo = map(Path, sys.argv[1:])
    source = subprocess.check_output(['git', '-C', repo, 'show', REFERENCE + ':package/Tb710fuWatchdog.cpp'], text=True)
    kernel, = build.glob('work/board/.work/UniXNU/out/*/*/*/kernel/kernel.macho')
    names = subprocess.check_output(['llvm-nm', kernel], text=True)
    symbols = {name: int(addr, 16) for addr, name in re.findall(r'^([a-f0-9]{16}) . (\S+)', names, re.M)}
    image = lzma.decompress((build / 'images/kernel.lzma').read_bytes())
    config = tomllib.loads((build / 'images/unixnu.toml').read_text())
    args = next(e['args'] for e in config['entry'] if e['id'] == config['boot']['default'])
    check_slots(source, symbols, image)
    check_disabled(image, symbols, args)

#!/usr/bin/env python3
"""Check lapis watchdog wiring and stop the vendor driver before each emulated SMC."""
from pathlib import Path
import struct
import subprocess
import sys
import tarfile

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
from unicorn.arm64_const import (UC_ARM64_REG_PC, UC_ARM64_REG_SP, UC_ARM64_REG_X0,
                                 UC_ARM64_REG_X1, UC_ARM64_REG_X2)


def check_tree(dump):
    with tarfile.open(dump / 'devicetree/dt-base.tar.gz') as tree:
        hyp = 'base/hypervisor/'
        node = hyp + 'qcom,gh-watchdog/'
        assert b'qcom,gunyah-hypervisor' in tree.extractfile(hyp + 'compatible').read().split(b'\0')
        assert tree.extractfile(node + 'compatible').read() == b'qcom,gh-watchdog\0'
        assert struct.unpack('>3I', tree.extractfile(node + 'interrupts').read()) == (0, 0, 4)
        assert node + 'reg' not in tree.getnames()


def read_driver(dump):
    with (dump / 'boot-chain/vendor_boot_b.img').open('rb') as stream:
        header = stream.read(28)
        assert header[:8] == b'VNDRBOOT'
        version, page, _, _, size = struct.unpack_from('<5I', header, 8)
        assert (version, page) == (4, 4096)
        stream.seek(page)
        ramdisk = subprocess.check_output(['lz4', '-dc'], input=stream.read(size))

    def member(name):
        return subprocess.check_output(['cpio', '--quiet', '-i', '--to-stdout', 'lib/modules/' + name],
                                       input=ramdisk)

    order = member('modules.load').splitlines()
    assert order.index(b'qcom_wdt_core.ko') < order.index(b'gh_virt_wdt.ko')
    return member('gh_virt_wdt.ko')


def check_calls(driver):
    code = subprocess.check_output(['llvm-objcopy', '--dump-section', '.text=/dev/stdout', '-', '/dev/null'],
                                   input=driver)
    symbols = subprocess.check_output(['llvm-nm', '--defined-only', '-'], input=driver)
    offsets = {name: int(addr, 16) for addr, kind, name in
               (line.split() for line in symbols.decode().splitlines()) if kind == 't'}
    for name, args, expected in [
        ('gh_show_wdt_status', (0x2000, 0), (0x86000006, 0)),
        ('gh_set_wdt_bark', (12000, 0x2000), (0x86000008, 12000, 0xffff)),
        ('gh_set_wdt_bite', (15000, 0x2000), (0x86000008, 0xffff, 15000)),
        ('gh_enable_wdt', (0, 0x2000), (0x86000005, 3)),
        ('gh_reset_wdt', (0x2000, 0), (0x86000007, 0)),
        ('gh_disable_wdt', (0x2000, 0), (0x86000005, 2)),
    ]:
        cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        cpu.mem_map(0x1000, 0x3000)
        cpu.mem_write(0x1000, code)
        cpu.reg_write(UC_ARM64_REG_SP, 0x4000)
        cpu.reg_write(UC_ARM64_REG_X0, args[0])
        cpu.reg_write(UC_ARM64_REG_X1, args[1])
        if name == 'gh_disable_wdt':
            cpu.mem_write(0x20d0, b'\x01')  # driver enabled state
        start = offsets[name]
        stop = code.index(struct.pack('<I', 0xd4000003), start)
        cpu.emu_start(0x1000 + start, 0x1000 + stop, count=32)
        assert cpu.reg_read(UC_ARM64_REG_PC) == 0x1000 + stop, name
        regs = (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2)
        assert tuple(cpu.reg_read(r) for r in regs[:len(expected)]) == expected, name


if __name__ == '__main__':
    dump = Path(sys.argv[1])
    check_tree(dump)
    check_calls(read_driver(dump))
    print('PASS: lapis Gunyah DT, module order and six vendor call sites (stopped before SMC)')

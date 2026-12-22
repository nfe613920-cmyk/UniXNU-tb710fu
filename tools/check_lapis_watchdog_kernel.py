#!/usr/bin/env python3
"""Compare the packed lapis kernel with IOWatchdog ABI, permissions, checkin, and timeout."""
import lzma
from pathlib import Path
import re
import struct
import subprocess
import sys
import tomllib

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import (UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_SP,
                                 UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2,
                                 UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5,
                                 UC_ARM64_REG_X20)

REFERENCE = '58abced63c1b03c2fe5bbbafe2eabfa22ed2621d'
BASE = 0xfffffff007004000
PAC_SKIP = (0xd50323ff, 0xd50323df)
PAC_RET = (0xd65f0fff, 0xd65f0bff)


def _map_kernel(image):
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    cpu.mem_map(0, (len(image) + 4095) & ~4095)
    cpu.mem_write(0, image)
    return cpu


def _handle_pac(u, pc):
    insn = struct.unpack('<I', u.mem_read(pc, 4))[0]
    if insn in PAC_RET:
        u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
        return True
    if insn in PAC_SKIP:
        u.reg_write(UC_ARM64_REG_PC, pc + 4)
        return True
    return False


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

    # IOWatchdog::stop dispatches vtable slot 273 (+0x888, disableWatchdog).
    stop_off = symbols['__ZN10IOWatchdog4stopEP9IOService'] - BASE
    stop_words = struct.unpack_from('<32I', image, stop_off)
    assert 0xd2811111 in stop_words  # mov x17, #0x888
    print('PASS: five IOWatchdog symbols, 276 diversity values, stop slot 273, and enable/disable/extend slots')


def check_disabled(image, symbols, args):
    start = symbols["__ZN10IOWatchdog5startEP9IOServiceyy"] - BASE
    assert [arg for arg in args.split() if arg.startswith('wdt=')] == ['wdt=-1']
    cpu = _map_kernel(image)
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


def check_new_user_client(image, symbols):
    entry = symbols['__ZN10IOWatchdog13newUserClientEP4taskPvjP12OSDictionaryPP12IOUserClient'] - BASE
    checked_priv = []
    checked_ent = []

    def run_case(client_type, active_client, priv_rc, ent_val):
        cpu = _map_kernel(image)
        obj = 0x20000000
        out_client = 0x20001000
        ret_addr = 0x20002000
        cpu.mem_map(obj, 0x4000)
        cpu.mem_write(obj + 152, struct.pack('<Q', active_client))
        cpu.reg_write(UC_ARM64_REG_SP, obj + 0x3000)
        cpu.reg_write(UC_ARM64_REG_LR, ret_addr)
        cpu.reg_write(UC_ARM64_REG_X0, obj)
        cpu.reg_write(UC_ARM64_REG_X1, 0x1111)
        cpu.reg_write(UC_ARM64_REG_X2, 0x2222)
        cpu.reg_write(UC_ARM64_REG_X3, client_type)
        cpu.reg_write(UC_ARM64_REG_X4, 0)
        cpu.reg_write(UC_ARM64_REG_X5, out_client)

        def hook(u, pc, size, data):
            if pc == ret_addr:
                u.emu_stop()
                return
            if _handle_pac(u, pc):
                return
            if pc in (0xfffffff008d0d6e0 - BASE, 0xfffffff008d0d6f0 - BASE):
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
                return
            if pc == 0xfffffff008d0d870 - BASE:  # clientHasPrivilege(securityID, "root")
                x1 = u.reg_read(UC_ARM64_REG_X1)
                val = u.mem_read(x1, 5)
                assert val == b'root\0'
                checked_priv.append(val)
                u.reg_write(UC_ARM64_REG_X0, priv_rc)
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
                return
            if pc == 0xfffffff008d0d880 - BASE:  # copyClientEntitlement(task, "com.apple.private.iowatchdog.user-access")
                x1 = u.reg_read(UC_ARM64_REG_X1)
                val = u.mem_read(x1, 41)
                assert val == b'com.apple.private.iowatchdog.user-access\0'
                checked_ent.append(val)
                u.reg_write(UC_ARM64_REG_X0, ent_val)
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
                return

        cpu.hook_add(UC_HOOK_CODE, hook)
        cpu.emu_start(entry, ret_addr, count=256)
        assert cpu.reg_read(UC_ARM64_REG_PC) == ret_addr
        return cpu.reg_read(UC_ARM64_REG_X0) & 0xffffffff

    assert run_case(0, 0, 0, 1) == 0xe00002c2  # kIOReturnBadArgument (type != 1)
    assert run_case(1, 0xdeadbeef, 0, 1) == 0xe00002c5  # kIOReturnExclusiveAccess
    assert run_case(1, 0, 1, 1) == 0xe00002c1  # kIOReturnNotPrivileged (non-root)
    assert checked_priv == [b'root\0']
    assert run_case(1, 0, 0, 0) == 0xe00002c1  # kIOReturnNotPrivileged (missing entitlement)
    assert checked_ent == [b'com.apple.private.iowatchdog.user-access\0']
    print('PASS: IOWatchdog::newUserClient enforces type=1, exclusivity, root, and entitlement')


def check_userspace_methods(image, symbols):
    # Selector 0: IOWatchdog::userspaceCheckEnabled
    chk_entry = symbols['__ZN10IOWatchdog21userspaceCheckEnabledEP8OSObjectPvP25IOExternalMethodArguments'] - BASE
    for enabled in (0, 1):
        cpu = _map_kernel(image)
        obj = 0x20000000
        args_ptr = 0x20000800
        out_scalar = 0x20001000
        ret_addr = 0x20002000
        cpu.mem_map(obj, 0x4000)
        cpu.mem_write(obj + 0xa8, bytes([enabled]))
        cpu.mem_write(args_ptr + 72, struct.pack('<Q', out_scalar))
        cpu.mem_write(out_scalar, struct.pack('<Q', 0x55555555))
        cpu.reg_write(UC_ARM64_REG_SP, obj + 0x3000)
        cpu.reg_write(UC_ARM64_REG_LR, ret_addr)
        cpu.reg_write(UC_ARM64_REG_X0, obj)
        cpu.reg_write(UC_ARM64_REG_X1, 0)
        cpu.reg_write(UC_ARM64_REG_X2, args_ptr)

        def u_hook(u, pc, size, data):
            if pc == ret_addr:
                u.emu_stop()
                return
            if _handle_pac(u, pc):
                return
            if pc == 0xfffffff008d0d8e0 - BASE:  # safeMetaCast -> returns x0
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
            elif pc == 0xfffffff008d0db60 - BASE:  # ml_set_interrupts_enabled
                u.reg_write(UC_ARM64_REG_X0, 1)
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
            elif pc in (0xfffffff008d0d760 - BASE, 0xfffffff008d0d780 - BASE):
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))

        cpu.hook_add(UC_HOOK_CODE, u_hook)
        cpu.emu_start(chk_entry, ret_addr, count=128)
        assert cpu.reg_read(UC_ARM64_REG_PC) == ret_addr
        assert (cpu.reg_read(UC_ARM64_REG_X0) & 0xffffffff) == 0
        assert struct.unpack('<Q', cpu.mem_read(out_scalar, 8))[0] == enabled

    # Selector 1: IOWatchdog::userspaceCheckin (90s deadline)
    in_entry = symbols['__ZN10IOWatchdog16userspaceCheckinEP8OSObjectPvP25IOExternalMethodArguments'] - BASE
    cpu = _map_kernel(image)
    obj = 0x20000000
    ret_addr = 0x20002000
    cpu.mem_map(obj, 0x4000)
    cpu.reg_write(UC_ARM64_REG_SP, obj + 0x3000)
    cpu.reg_write(UC_ARM64_REG_LR, ret_addr)
    cpu.reg_write(UC_ARM64_REG_X0, obj)
    cpu.reg_write(UC_ARM64_REG_X1, 0)
    cpu.reg_write(UC_ARM64_REG_X2, 0)

    def in_hook(u, pc, size, data):
        if pc == ret_addr:
            u.emu_stop()
            return
        if _handle_pac(u, pc):
            return
        if pc == 0xfffffff008d0d8e0 - BASE:
            u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
        elif pc == 0xfffffff008d0db60 - BASE:
            u.reg_write(UC_ARM64_REG_X0, 1)
            u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
        elif pc in (0xfffffff008d0d760 - BASE, 0xfffffff008d0d780 - BASE):
            u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
        elif pc == 0xfffffff008d0db10 - BASE:  # mach_absolute_time
            u.reg_write(UC_ARM64_REG_X0, 1000)
            u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
        elif pc == 0xfffffff008d0da50 - BASE:  # clock_interval_to_deadline(90, 1e9, &deadline)
            x0, x1, x2 = u.reg_read(UC_ARM64_REG_X0), u.reg_read(UC_ARM64_REG_X1), u.reg_read(UC_ARM64_REG_X2)
            assert x0 == 90 and x1 == 1_000_000_000
            u.mem_write(x2, struct.pack('<Q', 1000 + x0 * x1))
            u.reg_write(UC_ARM64_REG_X0, 0)
            u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))

    cpu.hook_add(UC_HOOK_CODE, in_hook)
    cpu.emu_start(in_entry, ret_addr, count=128)
    assert cpu.reg_read(UC_ARM64_REG_PC) == ret_addr
    assert (cpu.reg_read(UC_ARM64_REG_X0) & 0xffffffff) == 0
    assert cpu.mem_read(obj + 0xab, 1) == b'\x01'
    assert struct.unpack('<Q', cpu.mem_read(obj + 0xc0, 8))[0] == 1000
    assert struct.unpack('<Q', cpu.mem_read(obj + 0xc8, 8))[0] == 90_000_001_000
    assert struct.unpack('<Q', cpu.mem_read(obj + 0xb8, 8))[0] == 1
    print('PASS: IOWatchdog::userspaceCheckEnabled and userspaceCheckin (90 s deadline)')


def check_watchdog_timeout(image, symbols):
    entry = symbols['__ZN10IOWatchdog13checkWatchdogEv'] - BASE
    cold_addrs = {
        symbols['__ZN10IOWatchdog13checkWatchdogEv.cold.1'] - BASE,
        symbols['__ZN10IOWatchdog13checkWatchdogEv.cold.2'] - BASE,
    }

    def run_check(enabled, defang, now, deadline):
        cpu = _map_kernel(image)
        obj = 0x20000000
        ret_addr = 0x20002000
        cpu.mem_map(obj, 0x4000)
        cpu.mem_write(obj + 0xa8, bytes([enabled]))
        cpu.mem_write(obj + 0xe0, struct.pack('<I', defang))
        cpu.mem_write(obj + 0x8f, b'\x00')
        cpu.mem_write(obj + 0xab, b'\x01')
        cpu.mem_write(obj + 0xb8, struct.pack('<Q', 1))
        cpu.mem_write(obj + 0xc8, struct.pack('<Q', deadline))
        cpu.reg_write(UC_ARM64_REG_SP, obj + 0x3000)
        cpu.reg_write(UC_ARM64_REG_LR, ret_addr)
        cpu.reg_write(UC_ARM64_REG_X0, obj)
        hit_cold = []

        def hook(u, pc, size, data):
            if pc == ret_addr:
                u.emu_stop()
                return
            if pc in cold_addrs:
                hit_cold.append(pc)
                u.emu_stop()
                return
            if _handle_pac(u, pc):
                return
            if pc == 0xfffffff008d0db60 - BASE:  # ml_set_interrupts_enabled (tail-called on exit)
                u.reg_write(UC_ARM64_REG_X0, 1)
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
            elif pc == 0xfffffff008d0db10 - BASE:  # mach_absolute_time
                u.reg_write(UC_ARM64_REG_X0, now)
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
            elif pc == 0xfffffff008d0d740 - BASE:  # isSystemShuttingDown
                u.reg_write(UC_ARM64_REG_X0, 0)
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
            elif pc in (0xfffffff008d0d760 - BASE, 0xfffffff008d0d780 - BASE):
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))

        cpu.hook_add(UC_HOOK_CODE, hook)
        cpu.emu_start(entry, ret_addr, count=128)
        if not hit_cold:
            assert cpu.reg_read(UC_ARM64_REG_PC) == ret_addr
        return bool(hit_cold)

    assert not run_check(1, 0, 50_000_000_000, 90_000_001_000)
    assert not run_check(0, 0, 100_000_000_000, 90_000_001_000)
    assert not run_check(1, 1, 100_000_000_000, 90_000_001_000)
    assert run_check(1, 0, 100_000_000_000, 90_000_001_000)
    print('PASS: IOWatchdog::checkWatchdog returns cleanly before deadline/disabled/defanged and traps past deadline')


def check_adt(build):
    data = (build / 'images/lapis_8g9.adt').read_bytes()
    assert b'IOPMUPrimary' not in data
    assert b'/arm-io/wdt' not in data
    print('PASS: lapis_8g9.adt has no spoofed IOPMUPrimary or /arm-io/wdt node')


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
    check_new_user_client(image, symbols)
    check_userspace_methods(image, symbols)
    check_watchdog_timeout(image, symbols)
    check_adt(build)

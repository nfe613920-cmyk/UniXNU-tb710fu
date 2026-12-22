#!/usr/bin/env python3
"""Exercise 26C5035r arm64e watchdogd connection, PMU init, BootStage, and selectors."""
from pathlib import Path
import struct
import subprocess
import sys

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import (UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_SP,
                                 UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2,
                                 UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5)

BASE = 0x100000000
STACK = 0x200000000
HEAP = 0x300000000

RETAB_INSNS = (0xd65f0fff, 0xd65f0bff)


def _new_cpu(image):
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    cpu.mem_map(BASE, 0x28000)
    cpu.mem_write(BASE, image[:0x24000])
    cpu.mem_map(STACK, 0x10000)
    cpu.mem_map(HEAP, 0x10000)
    cpu.reg_write(UC_ARM64_REG_SP, STACK + 0xf000)
    cpu.reg_write(UC_ARM64_REG_LR, STACK + 0x100)
    # _kIOMainPortDefault, _kCFAllocatorDefault, _OBJC_CLASS_$_NSNumber
    cpu.mem_write(BASE + 0x19cf8, struct.pack('<Q', STACK))
    cpu.mem_write(BASE + 0x19de8, struct.pack('<Q', STACK + 0x10))
    cpu.mem_write(BASE + 0x19d50, struct.pack('<Q', HEAP + 0x100))
    return cpu


def _handle_retab(u, pc):
    insn = struct.unpack('<I', u.mem_read(pc, 4))[0]
    if insn in RETAB_INSNS:
        u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
        return True
    return False


def connect(image, service, rc, port):
    cpu = _new_cpu(image)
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


def check_pmu_init(image, *, internal_diag, boot_args=b'', entry_obj=0, prop_val=b'', service_port=0):
    cpu = _new_cpu(image)
    heap_cursor = [HEAP + 0x200]

    def alloc(data):
        addr = heap_cursor[0]
        heap_cursor[0] = (addr + len(data) + 15) & ~15
        cpu.mem_write(addr, data)
        return addr

    boot_args_ptr = alloc(boot_args + b'\0')
    prop_ptr = alloc(prop_val) if prop_val else 0
    dict_ptr = alloc(b'\0' * 64)
    checked_paths = []
    checked_props = []
    events = []

    def hook(u, pc, size, data):
        if pc == STACK + 0x100:
            u.emu_stop()
            return
        offset = pc - BASE
        if offset == 0xc51c:
            events.append(('brk1', offset))
            u.emu_stop()
            return
        if _handle_retab(u, pc):
            return
        x0, x1, x2, x3 = (u.reg_read(r) for r in (
            UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3))
        if offset == 0xd238:  # _dispatch_once(token, block)
            assert x0 == BASE + 0x244b8 and x1 == BASE + 0x186b0
            u.mem_write(x0, struct.pack('<q', -1))
            u.reg_write(UC_ARM64_REG_X0, x1)
            u.reg_write(UC_ARM64_REG_PC, BASE + 0xb19c)
            return
        result = 0
        if offset == 0xd738:  # _os_variant_has_internal_diagnostics
            assert u.mem_read(x0, 20) == b'com.apple.watchdogd\0'
            result = 1 if internal_diag else 0
        elif offset == 0x5f14:  # get boot-args string
            result = boot_args_ptr
        elif offset == 0xd9c8:  # _strnstr(haystack, needle, maxlen)
            haystack = u.mem_read(x0, min(x2, 1024)).split(b'\0', 1)[0]
            needle = u.mem_read(x1, 64).split(b'\0', 1)[0]
            assert needle == b'-wdt_no_pmu'
            result = x0 if needle in haystack else 0
        elif offset == 0xd008:  # _IORegistryEntryFromPath
            path_str = u.mem_read(x1, 64).split(b'\0', 1)[0]
            checked_paths.append(path_str)
            result = entry_obj
        elif offset == 0xd018:  # _IORegistryEntrySearchCFProperty
            plane = u.mem_read(x1, 32).split(b'\0', 1)[0]
            assert plane == b'IODeviceTree'
            assert x2 == BASE + 0x19198  # CFString "no-pmu"
            checked_props.append((x0, x2))
            result = prop_ptr
        elif offset in (0xceb8, 0xcfd8):  # _CFRelease / _IOObjectRelease
            checked_props.append(('release', x0))
            result = 0
        elif offset == 0xd058:  # _IOServiceMatching
            assert u.mem_read(x0, 10) == b'IOService\0'
            events.append(('matching', b'IOService'))
            result = dict_ptr
        elif offset == 0xce78:  # _CFDictionarySetValue
            assert x0 == dict_ptr and x1 == BASE + 0x19158 and x2 == BASE + 0x19568
            events.append(('set_property_match', x1, x2))
            result = 0
        elif offset == 0xd048:  # _IOServiceGetMatchingService
            assert x1 == dict_ptr
            events.append(('get_service', x1))
            result = service_port
        elif offset in (0xd0f8, 0xd108):  # _os_assert_log / _os_crash
            events.append(('assert_crash', offset))
            result = 0
        else:
            return
        u.reg_write(UC_ARM64_REG_X0, result)
        u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))

    cpu.hook_add(UC_HOOK_CODE, hook)
    cpu.emu_start(BASE + 0xb030, STACK + 0x100, count=2000)
    end_pc = cpu.reg_read(UC_ARM64_REG_PC)
    no_pmu = struct.unpack('<B', cpu.mem_read(BASE + 0x244c0, 1))[0]
    pmu_svc = struct.unpack('<I', cpu.mem_read(BASE + 0x244b0, 4))[0]
    return end_pc, no_pmu, pmu_svc, checked_paths, checked_props, events


def check_boot_stage(image, *, no_pmu, pmu_svc, set_rc):
    cpu = _new_cpu(image)
    cpu.mem_write(BASE + 0x244b8, struct.pack('<q', -1))
    cpu.mem_write(BASE + 0x244c0, bytes([no_pmu]))
    cpu.mem_write(BASE + 0x244b0, struct.pack('<I', pmu_svc))
    cpu.mem_write(BASE + 0x244c4, b'\x00')
    calls = []

    def hook(u, pc, size, data):
        if pc == STACK + 0x100:
            u.emu_stop()
            return
        if _handle_retab(u, pc):
            return
        offset = pc - BASE
        x0, x1, x2 = (u.reg_read(r) for r in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2))
        if offset == 0xe2a0:  # +[NSNumber numberWithUnsignedChar:0xfe]
            assert x2 == 0xfe
            calls.append(('nsnumber', x2))
            u.reg_write(UC_ARM64_REG_X0, HEAP + 0x400)
            u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
        elif offset == 0xd028:  # _IORegistryEntrySetCFProperty
            calls.append(('set_prop', x0, x1, x2))
            u.reg_write(UC_ARM64_REG_X0, set_rc)
            u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
        elif offset == 0xb278:  # log
            calls.append(('log',))
            u.reg_write(UC_ARM64_REG_X0, 0)
            u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))

    cpu.hook_add(UC_HOOK_CODE, hook)
    cpu.emu_start(BASE + 0xb0c0, STACK + 0x100, count=500)
    assert cpu.reg_read(UC_ARM64_REG_PC) == STACK + 0x100
    boot_stage_set = struct.unpack('<B', cpu.mem_read(BASE + 0x244c4, 1))[0]
    return calls, boot_stage_set


def check_selector(image, entry_off, *, rc, out_val=0):
    cpu = _new_cpu(image)
    cpu.mem_write(BASE + 0x23e14, struct.pack('<I', 77))
    calls = []
    hit_trap = [None]

    def hook(u, pc, size, data):
        if pc == STACK + 0x100:
            u.emu_stop()
            return
        offset = pc - BASE
        if offset in (0xc94c, 0xc9b4):
            hit_trap[0] = offset
            u.emu_stop()
            return
        if _handle_retab(u, pc):
            return
        if offset == 0xcf28:  # _IOConnectCallScalarMethod
            conn = u.reg_read(UC_ARM64_REG_X0)
            sel = u.reg_read(UC_ARM64_REG_X1)
            out_scalar = u.reg_read(UC_ARM64_REG_X4)
            out_cnt_ptr = u.reg_read(UC_ARM64_REG_X5)
            out_cnt = struct.unpack('<I', u.mem_read(out_cnt_ptr, 4))[0] if out_cnt_ptr else 0
            calls.append((conn, sel, out_cnt))
            if out_scalar and out_cnt >= 1:
                u.mem_write(out_scalar, struct.pack('<Q', out_val))
            u.reg_write(UC_ARM64_REG_X0, rc)
            u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
            return
        if offset == 0xb278:  # log tail-call
            calls.append(('log',))
            u.reg_write(UC_ARM64_REG_X0, 0)
            u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))

    cpu.hook_add(UC_HOOK_CODE, hook)
    cpu.emu_start(BASE + entry_off, STACK + 0x100, count=500)
    ret_x0 = cpu.reg_read(UC_ARM64_REG_X0)
    return calls, ret_x0, hit_trap[0]


if __name__ == '__main__':
    path = Path(sys.argv[1])
    headers = subprocess.check_output(['llvm-objdump', '--macho', '--private-headers', path], text=True)
    assert '3258367C-791C-38D8-89C8-B5DE978B556E' in headers
    image = path.read_bytes()
    assert struct.unpack_from('<3I', image) == (0xfeedfacf, 0x100000c, 0x80000002)
    for trap in (0xc948, 0xc92c, 0xc51c):
        assert struct.unpack_from('<I', image, trap)[0] == 0xd4200020
    assert connect(image, 0, 0, 0) == (0xc948, ['crash'])
    for rc in (0xe00002c7, 0):
        assert connect(image, 99, rc, 0) == (0xc92c, ['open', 'release', 'crash'])
    assert connect(image, 99, 0, 123) == (0x2b78, ['open', 'release'])

    # PMU init branch 1: customer build (non-internal diag) skips -wdt_no_pmu / EDT no-pmu,
    # queries IOPMUPrimary, and traps at 0xc51c when no PMU service exists.
    end_pc, no_pmu, pmu_svc, paths, _, events = check_pmu_init(image, internal_diag=False, service_port=0)
    assert paths == [] and no_pmu == 0 and pmu_svc == 0
    assert any(e[0] == 'set_property_match' for e in events)
    assert any(e[0] == 'get_service' for e in events)
    assert end_pc == BASE + 0xc51c and ('brk1', 0xc51c) in events

    # PMU init branch 2: customer build with valid IOPMUPrimary service saves port at 0x244b0.
    end_pc, no_pmu, pmu_svc, paths, _, events = check_pmu_init(image, internal_diag=False, service_port=77)
    assert end_pc == STACK + 0x100 and paths == [] and no_pmu == 0 and pmu_svc == 77

    # PMU init branch 3: internal diagnostics + -wdt_no_pmu in boot-args sets gNoPmu=1 and skips lookup.
    end_pc, no_pmu, pmu_svc, paths, _, events = check_pmu_init(
        image, internal_diag=True, boot_args=b'foo -wdt_no_pmu bar'
    )
    assert end_pc == STACK + 0x100 and no_pmu == 1 and paths == []
    assert not any(e[0] == 'get_service' for e in events)

    # PMU init branch 4: internal diagnostics + IODeviceTree:/arm-io/wdt no-pmu sets gNoPmu=1 and skips lookup.
    end_pc, no_pmu, pmu_svc, paths, props, events = check_pmu_init(
        image, internal_diag=True, boot_args=b'', entry_obj=0x5000, prop_val=b'\x01'
    )
    assert end_pc == STACK + 0x100 and no_pmu == 1
    assert paths == [b'IODeviceTree:/arm-io/wdt']
    assert ('release', 0x5000) in props
    assert not any(e[0] == 'get_service' for e in events)

    # BootStage 0xb0c0: gNoPmu=1 skips; gNoPmu=0 sets IOPMUBootStage=0xfe and tolerates error.
    calls_skip, stage_skip = check_boot_stage(image, no_pmu=1, pmu_svc=0, set_rc=0)
    assert not any(c[0] == 'set_prop' for c in calls_skip) and stage_skip == 0
    calls_set, stage_set = check_boot_stage(image, no_pmu=0, pmu_svc=77, set_rc=0xe00002c7)
    assert ('nsnumber', 0xfe) in calls_set
    assert ('set_prop', 77, BASE + 0x191b8, HEAP + 0x400) in calls_set
    assert stage_set == 1

    # Selector 0 (0x2bd8, kIOWatchdogDaemonCheckEnabled)
    calls0, out0, trap0 = check_selector(image, 0x2bd8, rc=0, out_val=0)
    assert calls0 == [(77, 0, 1)] and out0 == 0 and trap0 is None
    calls0_1, out0_1, trap0_1 = check_selector(image, 0x2bd8, rc=0, out_val=1)
    assert calls0_1 == [(77, 0, 1)] and out0_1 == 1 and trap0_1 is None
    _, _, trap0_err = check_selector(image, 0x2bd8, rc=0xe00002c1)
    assert trap0_err == 0xc94c

    # Selector 1 (0x2c90, kIOWatchdogDaemonCheckin)
    calls1, _, trap1 = check_selector(image, 0x2c90, rc=0)
    assert calls1 == [(77, 1, 0), ('log',)] and trap1 is None
    _, _, trap1_err = check_selector(image, 0x2c90, rc=0xe00002c1)
    assert trap1_err == 0xc9b4

    print('PASS: 26C5035r watchdogd connect, PMU init, BootStage, and selectors 0/1 (simulated IOKit)')

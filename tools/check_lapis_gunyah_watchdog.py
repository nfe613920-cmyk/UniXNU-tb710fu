#!/usr/bin/env python3
"""Check lapis Gunyah watchdog DT, gh_virt_wdt SMC/errno mapping, and qcom_wdt_core lifecycle."""
from pathlib import Path
import struct
import subprocess
import sys
import tarfile

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import (UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_SP,
                                 UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2,
                                 UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X8)

HRET_ERRNO_MAP = {
    0: 0,
    -1: -95,
    -2: -95,
    10: -12,
    30: -13,
    31: -16,
    32: -16,
    40: -5,
    41: -5,
    50: -13,
    60: -5,
    61: -5,
    99: -22,
}

R_AARCH64_JUMP26 = 282
R_AARCH64_CALL26 = 283
R_AARCH64_ADR_PREL_PG_HI21 = 275
R_AARCH64_ADD_ABS_LO12_NC = 277
R_AARCH64_LDST32_ABS_LO12_NC = 285
R_AARCH64_LDST64_ABS_LO12_NC = 286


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
    return member('gh_virt_wdt.ko'), member('qcom_wdt_core.ko')


def _parse_elf64(ko_bytes):
    assert ko_bytes[:4] == b'\x7fELF' and ko_bytes[4] == 2
    e_shoff = struct.unpack_from('<Q', ko_bytes, 40)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from('<HHH', ko_bytes, 58)
    raw_secs = []
    for i in range(e_shnum):
        sh = struct.unpack_from('<IIQQQQIIQQ', ko_bytes, e_shoff + i * e_shentsize)
        raw_secs.append({
            'idx': i, 'name_off': sh[0], 'type': sh[1], 'flags': sh[2],
            'addr': sh[3], 'off': sh[4], 'size': sh[5], 'link': sh[6],
            'info': sh[7], 'align': sh[8], 'entsize': sh[9],
        })
    shstr = ko_bytes[raw_secs[e_shstrndx]['off']:raw_secs[e_shstrndx]['off'] + raw_secs[e_shstrndx]['size']]
    for s in raw_secs:
        end = shstr.index(b'\0', s['name_off'])
        s['name'] = shstr[s['name_off']:end].decode('utf-8', 'replace')
        s['data'] = b'\0' * s['size'] if s['type'] == 8 else ko_bytes[s['off']:s['off'] + s['size']]

    symtab = next(s for s in raw_secs if s['type'] == 2)
    strtab = raw_secs[symtab['link']]['data']
    syms = []
    for pos in range(0, symtab['size'], symtab['entsize']):
        st_name, st_info, st_other, st_shndx, st_value, st_size = struct.unpack_from(
            '<IBBHQQ', symtab['data'], pos
        )
        end = strtab.index(b'\0', st_name) if st_name < len(strtab) else st_name
        syms.append({
            'name': strtab[st_name:end].decode('utf-8', 'replace'),
            'shndx': st_shndx, 'value': st_value, 'size': st_size,
        })
    return raw_secs, syms


def load_reloc_ko(ko_bytes, base_addr=0x100000):
    secs, syms = _parse_elf64(ko_bytes)
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    cursor = base_addr
    sec_addr = {}
    for s in secs:
        if s['flags'] & 0x2 and s['size'] > 0:  # SHF_ALLOC
            align = max(4096, s['align'])
            cursor = (cursor + align - 1) & ~(align - 1)
            map_sz = (s['size'] + 4095) & ~4095
            cpu.mem_map(cursor, map_sz)
            cpu.mem_write(cursor, s['data'])
            sec_addr[s['idx']] = cursor
            cursor += map_sz

    # Allocate external symbol stubs & data slots on separate pages
    cursor = (cursor + 0xfff) & ~0xfff
    ext_base = cursor
    undef_names = sorted({sym['name'] for sym in syms if sym['shndx'] == 0 and sym['name']})
    ext_size = ((len(undef_names) * 16) + 0xfff) & ~0xfff
    if ext_size:
        cpu.mem_map(ext_base, ext_size)
    ext_addr = {}
    ext_by_addr = {}
    for idx, name in enumerate(undef_names):
        a = ext_base + idx * 16
        cpu.mem_write(a, struct.pack('<I', 0xd65f03c0))
        ext_addr[name] = a
        ext_by_addr[a] = name

    def sym_va(sym):
        if sym['shndx'] == 0:
            return ext_addr[sym['name']]
        if sym['shndx'] in sec_addr:
            return sec_addr[sym['shndx']] + sym['value']
        return 0

    # Apply RELA relocations for .text (and .ref.text if present)
    for s in secs:
        if s['type'] != 4:  # SHT_RELA
            continue
        target_sec = s['info']
        if target_sec not in sec_addr:
            continue
        target_name = secs[target_sec]['name']
        if target_name not in ('.text', '.ref.text'):
            continue
        tbase = sec_addr[target_sec]
        for pos in range(0, s['size'], s['entsize']):
            r_offset, r_info, r_addend = struct.unpack_from('<QQq', s['data'], pos)
            r_type = r_info & 0xffffffff
            r_sym = r_info >> 32
            place = tbase + r_offset
            val = sym_va(syms[r_sym]) + r_addend
            insn = struct.unpack('<I', cpu.mem_read(place, 4))[0]
            if r_type in (R_AARCH64_CALL26, R_AARCH64_JUMP26):
                imm26 = ((val - place) >> 2) & 0x3ffffff
                insn = (insn & ~0x3ffffff) | imm26
            elif r_type == R_AARCH64_ADR_PREL_PG_HI21:
                delta = (val >> 12) - (place >> 12)
                insn = (insn & ~0x60ffffe0) | ((delta & 0x3) << 29) | (((delta >> 2) & 0x7ffff) << 5)
            elif r_type == R_AARCH64_ADD_ABS_LO12_NC:
                insn = (insn & ~0x3ffc00) | ((val & 0xfff) << 10)
            elif r_type == R_AARCH64_LDST32_ABS_LO12_NC:
                insn = (insn & ~0x3ffc00) | (((val & 0xfff) >> 2) << 10)
            elif r_type == R_AARCH64_LDST64_ABS_LO12_NC:
                insn = (insn & ~0x3ffc00) | (((val & 0xfff) >> 3) << 10)
            else:
                continue
            cpu.mem_write(place, struct.pack('<I', insn))

    sym_map = {sym['name']: sym_va(sym) for sym in syms if sym['name'] and sym['shndx'] in sec_addr}
    return cpu, sym_map, ext_addr, ext_by_addr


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


def check_gh_virt_wdt_replay(driver):
    def run_fn(name, args, *, enabled, smc_resp=(0, 0, 0)):
        cpu, syms, _, ext_by_addr = load_reloc_ko(driver)
        wdog = 0x400000
        ret_addr = 0x500000
        cpu.mem_map(wdog, 0x4000)
        cpu.mem_map(ret_addr, 0x4000)
        cpu.mem_write(wdog + 0x8, struct.pack('<Q', wdog + 0x1000))  # dev ptr
        cpu.mem_write(wdog + 0xd0, bytes([enabled]))
        cpu.reg_write(UC_ARM64_REG_SP, ret_addr + 0x2000)
        cpu.reg_write(UC_ARM64_REG_LR, ret_addr)
        for i, v in enumerate(args):
            cpu.reg_write((UC_ARM64_REG_X0, UC_ARM64_REG_X1)[i], v)
        smc_count = [0]
        logged = []

        def hook(u, pc, size, data):
            if pc == ret_addr:
                u.emu_stop()
                return
            if pc in ext_by_addr:
                logged.append((
                    ext_by_addr[pc],
                    u.reg_read(UC_ARM64_REG_X0),
                    u.reg_read(UC_ARM64_REG_X1),
                    u.reg_read(UC_ARM64_REG_X2),
                    u.reg_read(UC_ARM64_REG_X3),
                    u.reg_read(UC_ARM64_REG_X4),
                ))
                u.reg_write(UC_ARM64_REG_X0, 0)
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
                return
            insn = struct.unpack('<I', u.mem_read(pc, 4))[0]
            if insn == 0xd4000003:  # smc #0
                smc_count[0] += 1
                u.reg_write(UC_ARM64_REG_X0, smc_resp[0] & 0xffffffffffffffff)
                u.reg_write(UC_ARM64_REG_X1, smc_resp[1] & 0xffffffffffffffff)
                u.reg_write(UC_ARM64_REG_X2, smc_resp[2] & 0xffffffffffffffff)
                u.reg_write(UC_ARM64_REG_PC, pc + 4)

        cpu.hook_add(UC_HOOK_CODE, hook)
        cpu.emu_start(syms[name], ret_addr, count=256)
        assert cpu.reg_read(UC_ARM64_REG_PC) == ret_addr, (name, hex(cpu.reg_read(UC_ARM64_REG_PC)))
        ret = struct.unpack('<i', struct.pack('<I', cpu.reg_read(UC_ARM64_REG_X0) & 0xffffffff))[0]
        return ret, smc_count[0], logged

    for fn in ('gh_set_wdt_bark', 'gh_set_wdt_bite', 'gh_enable_wdt', 'gh_disable_wdt', 'gh_reset_wdt'):
        for hret, expected_errno in HRET_ERRNO_MAP.items():
            if fn in ('gh_set_wdt_bark', 'gh_set_wdt_bite'):
                args, enabled = (12000, 0x400000), 1
            elif fn == 'gh_enable_wdt':
                args, enabled = (3, 0x400000), 0
            else:
                args, enabled = (0x400000,), 1
            ret, cnt, _ = run_fn(fn, args, enabled=enabled, smc_resp=(hret, 0, 0))
            assert cnt == 1 and ret == expected_errno, (fn, hret, ret, expected_errno)

    # Redundant enable / disable state guards skip SMC
    ret, cnt, _ = run_fn('gh_enable_wdt', (3, 0x400000), enabled=1)
    assert ret == 0 and cnt == 0
    ret, cnt, _ = run_fn('gh_disable_wdt', (0x400000,), enabled=0)
    assert ret == 0 and cnt == 0

    # Status decode: X1[0]=ctl, X1[31]=expired, X2=time_since_pet
    ret, cnt, logged = run_fn('gh_show_wdt_status', (0x400000,), enabled=1, smc_resp=(0, 0x80000001, 4321))
    assert ret == 0 and cnt == 1
    assert any(e[0] == '_dev_err' and (e[3], e[4], e[5]) == (1, 4321, 1) for e in logged), logged


def check_qcom_wdt_core_replay(ko_bytes):
    def setup_core(*, enable_rc=0, suspend_state=3, panic_timeout=0):
        cpu, syms, ext_addr, ext_by_addr = load_reloc_ko(ko_bytes)
        pdev = 0x400000
        wdog = 0x410000
        ops_tbl = 0x420000
        ops_code = 0x430000
        ret_addr = 0x500000
        canary = 0x600000
        name_addr = 0x408000
        for addr, sz in [(pdev, 0x10000), (wdog, 0x10000), (ops_tbl, 0x4000),
                         (ops_code, 0x4000), (ret_addr, 0x4000), (canary, 0x4000)]:
            cpu.mem_map(addr, sz)
        cpu.mem_write(name_addr, b'gh-watchdog\0')
        cpu.mem_write(canary + 0x638, struct.pack('<Q', 0xdeadbeefcafebabe))
        if 'nr_cpu_ids' in ext_addr:
            cpu.mem_write(ext_addr['nr_cpu_ids'], struct.pack('<I', 8))
        if 'pm_suspend_target_state' in ext_addr:
            cpu.mem_write(ext_addr['pm_suspend_target_state'], struct.pack('<I', suspend_state))
        if 'panic_timeout' in ext_addr:
            cpu.mem_write(ext_addr['panic_timeout'], struct.pack('<I', panic_timeout))
        if 'jiffies' in ext_addr:
            cpu.mem_write(ext_addr['jiffies'], struct.pack('<Q', 1000))

        ops_defs = [
            ('set_bark', 0xb766cd43, 0x00, True),
            ('set_bite', 0xb766cd43, 0x08, True),
            ('reset',    0x8967d37c, 0x10, False),
            ('enable',   0xb766cd43, 0x18, True),
            ('disable',  0x8967d37c, 0x20, False),
        ]
        ops_entry = {}
        for idx, (op_name, kcfi_hash, slot_off, has_val) in enumerate(ops_defs):
            a = ops_code + idx * 16
            cpu.mem_write(a, struct.pack('<I', kcfi_hash))
            cpu.mem_write(a + 4, struct.pack('<I', 0xd65f03c0))
            ops_entry[a + 4] = (op_name, has_val)
            cpu.mem_write(ops_tbl + slot_off, struct.pack('<Q', a + 4))

        cpu.mem_write(wdog + 0x10, struct.pack('<Q', ops_tbl))
        ops_calls = []
        kernel_calls = []

        def hook(u, pc, size, data):
            if pc == ret_addr:
                u.emu_stop()
                return
            insn = struct.unpack('<I', u.mem_read(pc, 4))[0]
            if insn == 0xd5384108:  # mrs x8, sp_el0 (stack canary)
                u.reg_write(UC_ARM64_REG_X8, canary)
                u.reg_write(UC_ARM64_REG_PC, pc + 4)
                return
            if pc in ops_entry:
                op_name, has_val = ops_entry[pc]
                if has_val:
                    ops_calls.append((op_name, u.reg_read(UC_ARM64_REG_X0) & 0xffffffff))
                else:
                    ops_calls.append((op_name,))
                rc = (enable_rc & 0xffffffff) if op_name == 'enable' else 0
                u.reg_write(UC_ARM64_REG_X0, rc)
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))
                return
            if pc in ext_by_addr:
                kname = ext_by_addr[pc]
                kernel_calls.append(kname)
                x0 = u.reg_read(UC_ARM64_REG_X0)
                res = 0
                if kname == 'platform_get_irq':
                    res = 32
                elif kname == 'irq_check_status_bit':
                    res = 0  # SPI, not per-CPU PPI
                elif kname == 'kthread_create_on_node':
                    res = 0x409000
                elif kname == '__msecs_to_jiffies':
                    res = x0
                elif kname == 'sched_clock':
                    res = 123456
                elif kname == 'memset':
                    n = u.reg_read(UC_ARM64_REG_X2)
                    u.mem_write(x0, bytes([u.reg_read(UC_ARM64_REG_X1) & 0xff]) * n)
                    res = x0
                u.reg_write(UC_ARM64_REG_X0, res)
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_LR))

        cpu.hook_add(UC_HOOK_CODE, hook)
        return cpu, syms, pdev, wdog, name_addr, ret_addr, ops_calls, kernel_calls

    def run_entry(cpu, entry, ret_addr, *args):
        cpu.reg_write(UC_ARM64_REG_SP, ret_addr + 0x2000)
        cpu.reg_write(UC_ARM64_REG_LR, ret_addr)
        for i, v in enumerate(args):
            cpu.reg_write((UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2)[i], v)
        cpu.emu_start(entry, ret_addr, count=1000)
        assert cpu.reg_read(UC_ARM64_REG_PC) == ret_addr, hex(cpu.reg_read(UC_ARM64_REG_PC))
        return struct.unpack('<i', struct.pack('<I', cpu.reg_read(UC_ARM64_REG_X0) & 0xffffffff))[0]

    # 1. qcom_wdt_register success: verifies hardcoded factory defaults & init order
    cpu, syms, pdev, wdog, name_addr, ret_addr, ops_calls, _ = setup_core()
    rc = run_entry(cpu, syms['qcom_wdt_register'], ret_addr, pdev, wdog, name_addr)
    assert rc == 0
    assert struct.unpack('<I', cpu.mem_read(wdog + 0x18, 4))[0] == 9360
    assert struct.unpack('<I', cpu.mem_read(wdog + 0x1c, 4))[0] == 11000
    assert cpu.mem_read(wdog + 0x26, 1) == b'\x01'  # wakeup_irq_enable
    assert cpu.mem_read(wdog + 0xd0, 1) == b'\x01'  # enabled
    assert ops_calls == [('set_bark', 11000), ('set_bite', 14000), ('enable', 3), ('reset',)], ops_calls

    # 2. qcom_wdt_register rollback when enable returns -95 (-EOPNOTSUPP)
    cpu, syms, pdev, wdog, name_addr, ret_addr, ops_calls, kcalls = setup_core(enable_rc=-95)
    rc = run_entry(cpu, syms['qcom_wdt_register'], ret_addr, pdev, wdog, name_addr)
    assert rc == -95 and cpu.mem_read(wdog + 0xd0, 1) == b'\x00'
    assert ops_calls == [('set_bark', 11000), ('set_bite', 14000), ('enable', 3)], ops_calls
    assert {'atomic_notifier_chain_unregister', 'del_timer_sync', 'kthread_stop'}.issubset(kcalls)

    # 3. qcom_wdt_pet_suspend: PM_SUSPEND_MEM (3) pets then disables; non-MEM (0) only pets
    for state, exp_ops, exp_en in [
        (3, [('reset',), ('disable',)], b'\x00'),
        (0, [('reset',)], b'\x01'),
    ]:
        cpu, syms, pdev, wdog, name_addr, ret_addr, ops_calls, _ = setup_core(suspend_state=state)
        assert run_entry(cpu, syms['qcom_wdt_register'], ret_addr, pdev, wdog, name_addr) == 0
        dev_ptr = pdev + 0x10
        cpu.mem_write(dev_ptr + 0x98, struct.pack('<Q', wdog))
        ops_calls.clear()
        assert run_entry(cpu, syms['qcom_wdt_pet_suspend'], ret_addr, dev_ptr) == 0
        assert ops_calls == exp_ops, (state, ops_calls)
        assert cpu.mem_read(wdog + 0xd0, 1) == exp_en

    # 4. qcom_wdt_pet_resume after PM_SUSPEND_MEM (3): reprograms bark/bite, enables, pets
    cpu, syms, pdev, wdog, name_addr, ret_addr, ops_calls, _ = setup_core(suspend_state=3)
    assert run_entry(cpu, syms['qcom_wdt_register'], ret_addr, pdev, wdog, name_addr) == 0
    dev_ptr = pdev + 0x10
    cpu.mem_write(dev_ptr + 0x98, struct.pack('<Q', wdog))
    assert run_entry(cpu, syms['qcom_wdt_pet_suspend'], ret_addr, dev_ptr) == 0
    ops_calls.clear()
    assert run_entry(cpu, syms['qcom_wdt_pet_resume'], ret_addr, dev_ptr) == 0
    assert ops_calls == [('set_bark', 11000), ('set_bite', 14000), ('enable', 3), ('reset',)], ops_calls
    assert cpu.mem_read(wdog + 0xd0, 1) == b'\x01'

    # 5. qcom_wdt_panic_handler: panic_timeout=0 disables; panic_timeout=5 resets + sets 15000 ms
    for pto, exp_ops in [
        (0, [('disable',)]),
        (5, [('reset',), ('set_bark', 15000), ('set_bite', 15000)]),
    ]:
        cpu, syms, pdev, wdog, name_addr, ret_addr, ops_calls, _ = setup_core(panic_timeout=pto)
        assert run_entry(cpu, syms['qcom_wdt_register'], ret_addr, pdev, wdog, name_addr) == 0
        ops_calls.clear()
        assert run_entry(cpu, syms['qcom_wdt_panic_handler'], ret_addr, wdog + 0x70, 0, 0) == 0
        assert ops_calls == exp_ops, (pto, ops_calls)


if __name__ == '__main__':
    dump = Path(sys.argv[1])
    check_tree(dump)
    gh_ko, qcom_ko = read_driver(dump)
    check_calls(gh_ko)
    check_gh_virt_wdt_replay(gh_ko)
    check_qcom_wdt_core_replay(qcom_ko)
    print('PASS: lapis Gunyah DT, gh_virt_wdt SMC/errno/status, and qcom_wdt_core defaults/lifecycle')

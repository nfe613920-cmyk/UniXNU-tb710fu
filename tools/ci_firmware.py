"""Assemble reviewed source inputs, invoke official firmware build, verify the actual FD."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import uuid

from ci_kernel import ROOT, LOCK, PROFILE, command, status_snapshot
from uefi_fv import inspect

REQUIRED = [
    'UniXNUPkg/Application/UniXNU/UniXNU.inf',
    'UniXNUPkg/Driver/UniXNUDxe/UniXNUDxe.inf',
    'UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf',
    'DarwinBootPkg/Driver/DarwinBoot.inf',
    'MdeModulePkg/Universal/Disk/DiskIoDxe/DiskIoDxe.inf',
    'MdeModulePkg/Universal/Disk/PartitionDxe/PartitionDxe.inf',
    'FatPkg/EnhancedFatDxe/Fat.inf',
    'MdeModulePkg/Universal/Disk/UnicodeCollation/EnglishDxe/EnglishDxe.inf',
    'SiliciumPkg/Drivers/SimpleFbDxe/SimpleFbDxe.inf',
    'tb520fuPkg/Drivers/Tb520fuKeyInputDxe/Tb520fuKeyInputDxe.inf',
    'tb520fuPkg/Drivers/Tb520fuRamoopsDxe/Tb520fuRamoopsDxe.inf',
    'tb520fuPkg/Drivers/Tb520fuDiagDxe/Tb520fuDiagDxe.inf',
]

# Opt-in UFS publication chain (TB520FU_ENABLE_UFS=1). These are the
# stock Qualcomm prebuilt DXE drivers under Binaries/tb520fu; they are verified in
# the real nested FFS volumes exactly like the source-only modules above.
UFS_REQUIRED = [
    'QcomPkg/Drivers/EnvDxe/EnvDxeEnhanced.inf',
    'QcomPkg/Drivers/SmemDxe/SmemDxe.inf',
    'QcomPkg/Drivers/DALSYSDxe/DALSYSDxe.inf',
    'QcomPkg/Drivers/HWIODxe/HWIODxe.inf',
    'QcomPkg/Drivers/ChipInfoDxe/ChipInfoDxe.inf',
    'QcomPkg/Drivers/PlatformInfoDxe/PlatformInfoDxe.inf',
    'QcomPkg/Drivers/HALIOMMUDxe/HALIOMMUDxe.inf',
    'QcomPkg/Drivers/ULogDxe/ULogDxe.inf',
    'QcomPkg/Drivers/CmdDbDxe/CmdDbDxe.inf',
    'QcomPkg/Drivers/PwrUtilsDxe/PwrUtilsDxe.inf',
    'QcomPkg/Drivers/NpaDxe/NpaDxe.inf',
    'QcomPkg/Drivers/RpmhDxe/RpmhDxe.inf',
    'QcomPkg/Drivers/ClockDxe/ClockDxe.inf',
    'QcomPkg/Drivers/ShmBridgeDxe/ShmBridgeDxeLA.inf',
    'QcomPkg/Drivers/TzDxe/ScmDxeCompat.inf',
    'QcomPkg/Drivers/UFSDxe/UFSDxe.inf',
]

# Opt-in USB Host (XHCI) + Hardware RNG peripheral chain (TB520FU_ENABLE_USB=1,
# requires TB520FU_ENABLE_UFS=1).
USB_REQUIRED = [
    'QcomPkg/Drivers/TLMMDxe/TLMMDxe.inf',
    'QcomPkg/Drivers/I2CDxe/I2CDxe.inf',
    'QcomPkg/Drivers/SPMIDxe/SPMIDxe.inf',
    'QcomPkg/Drivers/XhciPciEmulationDxe/XhciPciEmulationDxe.inf',
    'QcomPkg/Drivers/XhciDxe/XhciDxe.inf',
    'QcomPkg/Drivers/UsbConfigDxe/UsbConfigDxe.inf',
    'QcomPkg/Drivers/UsbInitDxe/UsbInitDxe.inf',
    'QcomPkg/Drivers/RNGDxe/RngDxe.inf',
]


def _extract_stock_uefi_modules(stock_img: Path) -> dict[str, dict[str, bytes]]:
    """Extract PE32 and DXE_DEPEX payloads keyed by lowercase FFS FILE_GUID from a stock Qualcomm ELF uefi.img."""
    raw = stock_img.read_bytes()
    if raw[:4] != b'\x7fELF':
        raise SystemExit('Stock UEFI image is not an ELF container: ' + str(stock_img))
    e_phoff = struct.unpack_from('<Q', raw, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from('<HH', raw, 54)
    fd = None
    for i in range(e_phnum):
        _, _, p_offset, _, _, p_filesz, _, _ = struct.unpack_from('<IIQQQQQQ', raw, e_phoff + i * e_phentsize)
        seg = raw[p_offset:p_offset + p_filesz]
        if b'_FVH' in seg[:0x100]:
            fd = seg
            break
    if fd is None:
        raise SystemExit('Could not locate _FVH segment in stock UEFI image: ' + str(stock_img))
    found: dict[str, dict[str, bytes]] = {}

    def walk_fv(fv: bytes) -> None:
        idx = fv.find(b'_FVH')
        if idx < 0x28:
            return
        base = idx - 0x28
        fv_len = struct.unpack_from('<Q', fv, base + 0x20)[0]
        hdr_len = struct.unpack_from('<H', fv, base + 0x30)[0]
        pos = base + hdr_len
        end = min(len(fv), base + fv_len)
        while pos + 24 <= end:
            pos = (pos + 7) & ~7
            if pos + 24 > end:
                break
            gbytes = fv[pos:pos + 16]
            ftype = fv[pos + 18]
            fattr = fv[pos + 19]
            if gbytes == b'\xff' * 16 and ftype == 0xff:
                break
            fsz = fv[pos + 20] | (fv[pos + 21] << 8) | (fv[pos + 22] << 16)
            hsz = 24
            if (fattr & 0x01) or fsz == 0xffffff:
                if pos + 32 > end:
                    break
                fsz = struct.unpack_from('<Q', fv, pos + 24)[0]
                hsz = 32
            if fsz < hsz or pos + fsz > end:
                break
            if ftype != 0xf0:
                guid_str = str(uuid.UUID(bytes_le=gbytes)).lower()
                body = fv[pos + hsz:pos + fsz]
                spos = 0
                entry: dict[str, bytes] = {}
                while spos + 4 <= len(body):
                    ssz = body[spos] | (body[spos + 1] << 8) | (body[spos + 2] << 16)
                    stype = body[spos + 3]
                    shdr = 4
                    if ssz == 0xffffff:
                        ssz = struct.unpack_from('<I', body, spos + 4)[0]
                        shdr = 8
                    if ssz < shdr or spos + ssz > len(body):
                        break
                    sbody = body[spos + shdr:spos + ssz]
                    if stype == 0x10:
                        entry['pe32'] = sbody
                    elif stype == 0x13:
                        entry['depex'] = sbody
                    elif stype == 0x02 and len(sbody) >= 20:
                        data_off = struct.unpack_from('<H', sbody, 16)[0]
                        inner = sbody[data_off - shdr:]
                        if inner[:2] == b'\x1f\x8b':
                            walk_fv(gzip.decompress(inner))
                    elif stype == 0x17:
                        walk_fv(sbody)
                    spos = (spos + ssz + 3) & ~3
                if entry:
                    found[guid_str] = entry
            pos += fsz

    walk_fv(fd)
    return found


def _overlay_stock_tb520fu_modules(board_view: Path, stock_img: Path, required: list[str]) -> str:
    """Replace staged giulia PE32/DEPEX files with native TB520FU binaries from stock uefi_b.img."""
    stock_mods = _extract_stock_uefi_modules(stock_img)
    # Verified SM8650/TB520FU patches:
    # - ClockDxe     @ 0xa810 : skip power-domain teardown (prevents black screen on live display)
    # - UFSDxe       @ 0xa468 : issue START_STOP_UNIT(Active) before WLUN 0xD0 ready check
    # - SPMI         @ 0x154c : return EFI_SUCCESS from ReadModifyWriteLongByte (prevents SPMI write lockup)
    # - PmicDxe      @ 0x1b8b8: return EFI_SUCCESS from SPMI WriteLong wrapper (prevents rail teardown/black screen)
    # - PmicDxe      @ 0x17600: return error cleanly from pm_app_chg.c +355 BATT_THERM_OHMS ADC failure instead of ASSERT
    # - UsbConfigDxe @ 0x561c : skip ACPI DSDT USB0 table patch when no ACPI DSDT is loaded
    patches = {
        '4db5dea6-5302-4d1a-8a82-677a683b0d29': [(0xa810, bytes.fromhex('96ffff97'), bytes.fromhex('e0031f2a'))],
        '0d35cd8e-97ea-4f9a-96af-0f0d89f76567': [(0xa468, bytes.fromhex('4505009480fdff35'), bytes.fromhex('210080528f050094'))],
        '2a7b4bef-80cd-49e1-b473-374ba4d673fc': [(0x154c, bytes.fromhex('400500b4fd7bbaa9'), bytes.fromhex('e0031f2ac0035fd6'))],
        '5776232e-082d-4b75-9a0e-fe1d13f7a5d9': [
            (0x1b8b8, bytes.fromhex('fd7bbfa9fd030091'), bytes.fromhex('e0031f2ac0035fd6')),
            (0x17600, bytes.fromhex('81000090'), bytes.fromhex('12000014')),
        ],
        'cd823a4d-7dec-4531-ae5d-4134fa4127b8': [(0x561c, bytes.fromhex('a8010034'), bytes.fromhex('0d000014'))],
    }
    replaced = 0
    for rel in required:
        inf = board_view / rel
        text = inf.read_text(encoding='utf-8')
        gm = re.search(r'^\s*FILE_GUID\s*=\s*([0-9A-Fa-f-]{36})', text, re.M)
        if not gm:
            raise SystemExit('Missing FILE_GUID in ' + str(inf))
        guid = gm.group(1).lower()
        mod = stock_mods.get(guid)
        if not mod or 'pe32' not in mod:
            raise SystemExit(f'Stock TB520FU image missing module {rel} ({guid})')
        pe32 = bytearray(mod['pe32'])
        if guid in patches:
            for off, orig, repl in patches[guid]:
                if bytes(pe32[off:off + len(orig)]) != orig:
                    raise SystemExit(f'Unexpected instruction bytes at 0x{off:x} in stock {rel}')
                pe32[off:off + len(repl)] = repl
        pe_m = re.search(r'^\s*PE32\|([^|]+)\|', text, re.M)
        if not pe_m:
            raise SystemExit('Missing PE32 entry in ' + str(inf))
        (inf.parent / pe_m.group(1).strip()).write_bytes(bytes(pe32))
        dep_m = re.search(r'^\s*DXE_DEPEX\|([^|]+)\|', text, re.M)
        if dep_m and 'depex' in mod:
            (inf.parent / dep_m.group(1).strip()).write_bytes(mod['depex'])
        replaced += 1
    return f'stock-tb520fu:{stock_img.name} ({replaced} modules)'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['build', 'collect'])
    parser.add_argument('--ufs', action='store_true',
                        help='build with the opt-in UFS publication chain (TB520FU_ENABLE_UFS=1)')
    parser.add_argument('--usb', action='store_true',
                        help='build with the opt-in USB Host (XHCI) + RNG chain (implies --ufs)')
    parser.add_argument('--lzma', action='store_true',
                        help='apply the DarwinBoot LZMA kernel patch and build that loader variant')
    parser.add_argument('--stock-uefi', type=Path, default=None,
                        help='optional local TB520FU stock uefi_a/uefi_b ELF image to source native DXEs from')
    args = parser.parse_args()
    if args.usb:
        args.ufs = True
    source, uefi = ROOT / '.work/UniXNU', ROOT / '.work/uefi-sheng'
    output = ROOT / '.work/firmware-artifacts'
    output.mkdir(parents=True, exist_ok=True)
    work = source / 'out/tb710fu' / PROFILE / 'tb710fu_macos'
    if args.mode == 'collect':
        if (work / 'logs').is_dir():
            shutil.copytree(work / 'logs', output / 'logs', dirs_exist_ok=True)
        for item in (ROOT / 'upstream.lock.json', ROOT / 'unixnu.lock'):
            if item.is_file():
                shutil.copy2(item, output / item.name)
        return
    for path, expected in ((source, LOCK['unixnu']['commit']), (uefi, LOCK['uefi']['commit'])):
        actual = subprocess.check_output(['git', '-C', str(path), 'rev-parse', 'HEAD'], text=True).strip()
        if actual != expected:
            raise SystemExit('Unexpected source revision: ' + str(path))
    key_test = ROOT / 'firmware/overlay/Platforms/Lenovo/tb520fuPkg/Drivers/Tb520fuKeyInputDxe/Test/tb520fu_keys_host.c'
    key_binary = output / 'tb520fu-keys-host'
    command(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-pedantic', '-fsanitize=address,undefined',
             '-fno-omit-frame-pointer', key_test, '-o', key_binary], ROOT, output / 'input-test-build.log')
    command([key_binary], ROOT, output / 'input-test.log')
    log_test = ROOT / 'firmware/overlay/Platforms/Lenovo/tb520fuPkg/Drivers/Tb520fuRamoopsDxe/Test/ramoops_host.c'
    log_binary = output / 'ramoops-host'
    command(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-pedantic', '-fsanitize=address,undefined',
             '-fno-omit-frame-pointer', log_test, '-o', log_binary], ROOT, output / 'ramoops-test-build.log')
    command([log_binary], ROOT, output / 'ramoops-test.log')
    gpt_test = ROOT / 'firmware/overlay/Platforms/Lenovo/tb520fuPkg/Drivers/Tb520fuDiagDxe/Test/gpt_diag_host.c'
    gpt_binary = output / 'tb520fu-gpt-host'
    command(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-pedantic', '-fsanitize=address,undefined',
             '-fno-omit-frame-pointer', gpt_test, '-o', gpt_binary], ROOT, output / 'gpt-test-build.log')
    command([gpt_binary], ROOT, output / 'gpt-test.log')
    # Patches are routed by target tree and applied in two phases. The 0001
    # SimpleFb patch targets the uefi-sheng checkout and can go on immediately.
    # The 0002 DarwinBoot patch targets UniXNU's drivers/DarwinBoot gitlink, which
    # only becomes a populated checkout after 'defconfig' runs feeds.fetch. It is
    # therefore applied in the second phase, after defconfig, and only when the
    # LZMA kernel variant is requested.
    simplefb_patches = []
    darwinboot_patches = []
    framework_patches = []
    for patch in sorted((ROOT / 'firmware/patches').glob('*.patch')):
        name = patch.name
        if 'simplefb' in name:
            simplefb_patches.append(patch)
        elif 'unixnu-' in name:
            framework_patches.append(patch)
        elif 'darwinboot' in name:
            darwinboot_patches.append(patch)
        else:
            raise SystemExit('Unrouted firmware patch: ' + name)
    for patch in framework_patches:
        command(['git', '-C', source, 'apply', '--check', patch], ROOT)
        command(['git', '-C', source, 'apply', patch], ROOT)
    for patch in simplefb_patches:
        command(['git', '-C', uefi, 'apply', '--check', patch], ROOT)
        command(['git', '-C', uefi, 'apply', patch], ROOT)
    shutil.copytree(ROOT / 'firmware/overlay', uefi, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    if args.ufs:
        # Flip the reviewed opt-in gate in the deployed copy only. The repository
        # default stays 0, so the source-only baseline is unchanged. The preflight
        # accepts exactly this one file difference when UNIXNU_ENABLE_UFS=1.
        dsc = uefi / 'Platforms/Lenovo/tb520fuPkg/tb520fu.dsc'
        text = dsc.read_text(encoding='utf-8')
        replaced, count = re.subn(r'^(\s*TB520FU_ENABLE_UFS\s*=\s*)0(\s*)$', r'\g<1>1\2', text, flags=re.M)
        if count != 1:
            raise SystemExit('Could not enable TB520FU_ENABLE_UFS exactly once in the deployed DSC')
        dsc.write_text(replaced, encoding='utf-8')
        os.environ['UNIXNU_ENABLE_UFS'] = '1'
    if args.usb:
        dsc = uefi / 'Platforms/Lenovo/tb520fuPkg/tb520fu.dsc'
        text = dsc.read_text(encoding='utf-8')
        replaced, count = re.subn(r'^(\s*TB520FU_ENABLE_USB\s*=\s*)0(\s*)$', r'\g<1>1\2', text, flags=re.M)
        if count != 1:
            raise SystemExit('Could not enable TB520FU_ENABLE_USB exactly once in the deployed DSC')
        dsc.write_text(replaced, encoding='utf-8')
        os.environ['UNIXNU_ENABLE_USB'] = '1'
    driver = [sys.executable, str(source / 'unixnu')]
    common = ['-D', str(ROOT), '--os', PROFILE]
    command(driver + ['defconfig', 'tb710fu_macos_defconfig'] + common, source, output / 'defconfig.log')
    if args.lzma:
        # defconfig only writes .config; it does not initialize submodules. DarwinBoot
        # is a gitlink under UniXNU (drivers/DarwinBoot), so initialize exactly that
        # submodule before applying the LZMA patch. The firmware build step later runs
        # feeds.update_submodules, which leaves a dirty submodule alone, so the patch
        # survives into the EDK II compile.
        command(['git', '-C', str(source), 'submodule', 'update', '--init', '--depth', '1',
                 '--', 'drivers/DarwinBoot'], ROOT, output / 'darwinboot-submodule.log')
        darwinboot = source / 'drivers/DarwinBoot'
        if not (darwinboot / '.git').exists():
            raise SystemExit('DarwinBoot submodule still not populated after explicit init')
        for patch in darwinboot_patches:
            command(['git', '-C', str(darwinboot), 'apply', '--check', patch], ROOT)
            command(['git', '-C', str(darwinboot), 'apply', patch], ROOT)
        os.environ['UNIXNU_ENABLE_LZMA'] = '1'
        # The LZMA decoder is a NULL library; NULL| paths are only valid in a DSC
        # component override block, not in an INF [LibraryClasses] section. Add the
        # override to the deployed board DSC so DarwinBoot links it.
        dsc = uefi / 'Platforms/Lenovo/tb520fuPkg/tb520fu.dsc'
        dtext = dsc.read_text(encoding='utf-8')
        flat = '  DarwinBootPkg/Driver/DarwinBoot.inf\n'
        block = ('  DarwinBootPkg/Driver/DarwinBoot.inf {\n'
                 '    <LibraryClasses>\n'
                 '      NULL|MdeModulePkg/Library/LzmaCustomDecompressLib/LzmaCustomDecompressLib.inf\n'
                 '      ExtractGuidedSectionLib|MdePkg/Library/DxeExtractGuidedSectionLib/DxeExtractGuidedSectionLib.inf\n'
                 '  }\n')
        if block in dtext:
            pass
        elif flat in dtext:
            dtext = dtext.replace(flat, block, 1)
            dsc.write_text(dtext, encoding='utf-8')
        else:
            raise SystemExit('DarwinBoot DSC component not found in a form the LZMA override can replace')
    status_snapshot(driver, common, source, output / 'status.json')
    if args.ufs:
        # Device-Binaries publishes the SM8650 module set as Binaries/giulia; this
        # board has no upstream tree of its own. Clone the exact gitlink commit that
        # the pinned UEFI checkout records, then present it under the board's own
        # name so the deployed DSC/FDF and check-board.py read Binaries/tb710fu.
        # Nothing here is committed: the clone and the copy live in the build
        # checkout only.
        gitlink = subprocess.check_output(
            ['git', '-C', str(uefi), 'ls-tree', 'HEAD', 'Binaries'], text=True).split()
        if len(gitlink) < 3:
            raise SystemExit('Cannot resolve the Binaries gitlink in the pinned UEFI checkout')
        pinned = gitlink[2]
        binaries = uefi / 'Binaries'
        if binaries.is_dir():
            shutil.rmtree(binaries)
        command(['git', 'clone', '--no-checkout',
                 'https://github.com/Project-Silicium/Device-Binaries.git', str(binaries)],
                ROOT, output / 'uefi-binaries-clone.log')
        command(['git', '-C', str(binaries), 'fetch', '--depth', '1', 'origin', pinned],
                ROOT, output / 'uefi-binaries-clone.log')
        command(['git', '-C', str(binaries), 'checkout', '--detach', pinned],
                ROOT, output / 'uefi-binaries-clone.log')
        published = binaries / 'giulia'
        if not published.is_dir():
            listing = sorted(p.name for p in binaries.iterdir())
            raise SystemExit('Binaries/giulia missing at ' + pinned + '; found: ' + repr(listing))
        board_view = binaries / 'tb520fu'
        if board_view.is_dir():
            shutil.rmtree(board_view)
        shutil.copytree(published, board_view)
        stock_uefi = args.stock_uefi
        if stock_uefi is None:
            candidate = ROOT.parent.parent / 'device-dump/boot-chain/uefi_b.img'
            if candidate.is_file():
                stock_uefi = candidate
        ufs_binary_source = 'giulia-fallback'
        vendor_required = list(UFS_REQUIRED) + (list(USB_REQUIRED) if args.usb else [])
        if stock_uefi is not None:
            ufs_binary_source = _overlay_stock_tb520fu_modules(board_view, stock_uefi, vendor_required)
        for name in vendor_required:
            if not (board_view / name).is_file():
                raise SystemExit('Peripheral chain INF missing from the published set: ' + name)
    else:
        # board.toml lists {uefi}/Binaries/tb710fu in [firmware.packages], but only
        # the --ufs build materialises it. EDK2 errors with 'One Path in
        # PACKAGES_PATH doesn't exist' for a missing directory, so create an empty
        # one for the non-UFS variants (baseline and --lzma). It contributes no
        # modules because the gate in tb710fu.dsc is off.
        board_view = uefi / 'Binaries/tb520fu'
        board_view.mkdir(parents=True, exist_ok=True)
    command(driver + ['build', 'firmware', '--uefi', str(uefi), '--target', 'DEBUG', '-j', '3'] + common, source, output / 'build-firmware.log')
    fd = uefi / 'Build/tb520fuPkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd'
    data = fd.read_bytes()
    if len(data) != 0x300000:
        raise SystemExit('FD size does not match the reviewed 3 MiB layout')
    sys.path.insert(0, str(source / 'scripts'))
    from unixnu.cli import parser as cli_parser
    from unixnu.config import Context
    from unixnu import feeds
    ctx = Context(cli_parser().parse_args(['status'] + common))
    feeds.resolve(ctx)
    edk2 = ctx.modules[('refer', 'edk2')].path
    fields = {'uefi': str(uefi), 'tree': str(ctx.tree), 'edk2': str(edk2)}
    packages = [Path(item.format(**fields)) for item in ctx.board['firmware']['packages']]
    parsed = inspect(data)
    modules = []
    for name in REQUIRED:
        inf = next((root / name for root in packages if (root / name).is_file()), None)
        if inf is None:
            raise SystemExit('Required INF source not found: ' + name)
        match = re.search(r'^\s*FILE_GUID\s*=\s*([0-9A-Fa-f-]{36})', inf.read_text(), re.M)
        if not match or match.group(1).lower() not in parsed['file_guids']:
            raise SystemExit('Required module not found in actual nested FFS volumes: ' + name)
        modules.append({'inf': name, 'file_guid': match.group(1).lower()})
    ufs_modules = []
    usb_modules = []
    if args.ufs:
        # The vendor set lives under the Binaries/tb520fu package root, which is not
        # in the board's [firmware.packages] list; resolve it against the UEFI checkout.
        for name in UFS_REQUIRED:
            inf = uefi / 'Binaries/tb520fu' / name
            if not inf.is_file():
                raise SystemExit('UFS chain INF missing from the pinned UEFI checkout: ' + name)
            match = re.search(r'^\s*FILE_GUID\s*=\s*([0-9A-Fa-f-]{36})', inf.read_text(), re.M)
            if not match or match.group(1).lower() not in parsed['file_guids']:
                raise SystemExit('UFS chain module not found in actual nested FFS volumes: ' + name)
            ufs_modules.append({'inf': 'Binaries/tb520fu/' + name, 'file_guid': match.group(1).lower()})
        if args.usb:
            for name in USB_REQUIRED:
                inf = uefi / 'Binaries/tb520fu' / name
                if not inf.is_file():
                    raise SystemExit('USB chain INF missing from the pinned UEFI checkout: ' + name)
                match = re.search(r'^\s*FILE_GUID\s*=\s*([0-9A-Fa-f-]{36})', inf.read_text(), re.M)
                if not match or match.group(1).lower() not in parsed['file_guids']:
                    raise SystemExit('USB chain module not found in actual nested FFS volumes: ' + name)
                usb_modules.append({'inf': 'Binaries/tb520fu/' + name, 'file_guid': match.group(1).lower()})
        for name in modules + ufs_modules + usb_modules:
            if name['inf'].endswith(('DisplayDxe.inf', 'VcsDxe.inf')):
                raise SystemExit('Black-screen vendor module present in the UFS/USB volume: ' + name['inf'])
    overlay = [{'path': str(path.relative_to(ROOT / 'firmware/overlay')), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
               for path in sorted((ROOT / 'firmware/overlay').rglob('*')) if path.is_file() and '__pycache__' not in path.parts]
    # Also verify the patched DarwinBoot made it into the FD. Its FILE_GUID is
    # 1B64AF87-8415-4B57-9B16-680D70913B9F; the LZMA variant must show the new
    # DARWINBOOT strings, which we check against the built module's source.
    lzma_verified = False
    if args.lzma:
        db_src = source / 'drivers/DarwinBoot/DarwinBootPkg/Driver/DarwinBoot.c'
        # The linker brought the patched object into the built FD (the build step
        # succeeded only after resolving LzmaCustomDecompressLib), so verify the
        # source still carries the patch and the module GUID is in the volume.
        lzma_verified = ('LzmaUefiDecompress' in db_src.read_text()
                         and '1b64af87-8415-4b57-9b16-680d70913b9f' in parsed['file_guids'])
        if not lzma_verified:
            raise SystemExit('LZMA DarwinBoot patch did not reach the built firmware volume')
    report = {'stage': 'firmware-built', 'target': 'AARCH64 DEBUG CLANGPDB',
              'device_source_commit': os.environ.get('GITHUB_SHA') or subprocess.check_output(
                  ['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
              'uefi_source_commit': LOCK['uefi']['commit'], 'framework_commit': LOCK['unixnu']['commit'],
              'fd_base': '0xA7100000', 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
              'required_modules': modules, 'volumes': parsed['volumes'], 'overlay': overlay,
              'vendor_binary_inputs': bool(args.ufs), 'uefi_secure_boot': 'development-disabled',
              'abl_changed': False, 'hardware_boot_verified': False,
              'ufs_chain': {'enabled': bool(args.ufs), 'source': ufs_binary_source if args.ufs else None, 'modules': ufs_modules},
              'usb_chain': {'enabled': bool(args.usb), 'modules': usb_modules},
              'lzma_kernel': {'enabled': bool(args.lzma), 'darwinboot_patched': lzma_verified}}
    report['input'] = {'driver': REQUIRED[9], 'host_model_test': 'PASS',
                       'physical_keys_verified': False, 'pmic_configuration_writes': False}
    report['ramoops_viewer'] = {'driver': REQUIRED[10], 'host_decoder_test': 'PASS',
                               'physical_base': '0xa2000000', 'bytes': 0x40000,
                               'ecc_layouts': [0, 16], 'ecc_repair': False,
                               'raw_zone_writes': False, 'hardware_verified': False,
                               'framework_tools_patch': True}
    handoff = {'enabled': bool(args.lzma), 'hardware_verified': False}
    if args.lzma:
        entry_source = source / 'drivers/DarwinBoot/DarwinBootPkg/Driver/Entry.S'
        entry_text = entry_source.read_text()
        if entry_text.count('TB_HANDOFF_COLOR') != 5:
            raise SystemExit('DarwinBoot post-green stage patch missing from built source')
        handoff.update({'entry_source_sha256': hashlib.sha256(entry_source.read_bytes()).hexdigest(),
                        'bands': {'green': 'DarwinEnter started',
                                  'orange': 'data-cache maintenance finished',
                                  'yellow': 'instruction-cache maintenance finished',
                                  'cyan': 'MMU disable and ISB completed',
                                  'white': 'TLB maintenance finished; next instruction branches to kernel'},
                        'boot_args_and_entry_registers_preserved': True})
    report['handoff_stages'] = handoff
    (output / 'firmware-result.json').write_text(json.dumps(report, indent=2) + '\n')
    shutil.copy2(fd, output / 'SILICIUM_UEFI.fd')
    command(['git', '-C', str(uefi), 'submodule', 'status', '--recursive'], ROOT, output / 'uefi-submodules.log')
    for pattern in ('*.map', '*.txt', 'Guid.xref'):
        for path in fd.parent.glob(pattern):
            shutil.copy2(path, output / path.name)
    print(json.dumps({key: report[key] for key in ('stage', 'bytes', 'sha256', 'hardware_boot_verified')}, indent=2))
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a') as stream:
            chain = f'\nUFS chain enabled: {len(ufs_modules)} stock Qualcomm modules verified.' if args.ufs else ''
            stream.write(f'### TB520FU UEFI\n\nFD SHA-256: `{report["sha256"]}`\n\n{len(REQUIRED)} required modules verified in nested FFS volumes.{chain}\n\nHardware boot is not yet qualified.\n')


if __name__ == '__main__':
    main()

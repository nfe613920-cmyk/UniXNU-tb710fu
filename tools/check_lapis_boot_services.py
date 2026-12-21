#!/usr/bin/env python3
"""Check the release launchd policy and ArmDTPlatform calendar against the packed kernel."""
import datetime
import lzma
from pathlib import Path
import plistlib
import re
import runpy
import struct
import subprocess
import sys
import tempfile
import tomllib


def check_policy(board, kernel):
    config = tomllib.loads((board / 'release/release01/unixnu.toml').read_text())
    args = next(e['args'] for e in config['entry'] if e['id'] == config['boot']['default']).split()
    assert 'disable-watchdogd=1' in args
    assert not any(a.startswith('deny-exec=') for a in args)
    assert 'exec-stand-in=/private/var/ngpu/bin/lapis-absentd' in args
    assert b'/usr/libexec/mobileactivationd,/usr/libexec/cryptexd\0' in kernel
    assert not any(arg.startswith('disable-jobs=') for arg in args)
    start = kernel.index(b'<key>com.apple.watchdogd</key>')
    entries = kernel[start:kernel.index(b'\0', start)]
    jobs = plistlib.loads(b'<plist version="1.0"><dict>' + entries + b'</dict></plist>')
    assert jobs['com.apple.watchdogd'] and 'com.apple.mobileactivationd' not in jobs
    assert not {'com.apple.apsd', 'com.apple.timed', 'com.apple.accountsd', 'com.apple.akd'} & jobs.keys()
    assert b'org.unixnu.lapis.boot-jobs' not in kernel
    assert b'/usr/libexec/watchdogd\0' in kernel
    print('PASS: packed launchd policy and daemon paths')


def check_listener(build):
    # The image builder checks FAT readback. Check the executable inside the addon.
    scripts = Path(__file__).resolve().parents[1] / 'scripts'
    sys.path.insert(0, str(scripts))
    from metal_signature import cdhash
    entries = runpy.run_path(str(scripts / 'tb520fu-metal-addon.py'))['entries']
    images = build / 'images'
    (listener,) = [item for name, item in entries((images / 'power-wifi.addon').read_bytes())
                   if name == 'bin/lapis-absentd']
    mode, data, _ = listener
    assert mode == 0o755 and data == (build / 'lapis-absentd').read_bytes()
    assert struct.unpack_from('<4I', data) == (0xfeedfacf, 0x100000c, 0x80000002, 2)
    digest = cdhash(data)
    cache = (images / 'tc-audio.bin').read_bytes()
    modules, start, end = struct.unpack_from('<III', cache)
    assert start == 4 + modules * 4
    version, _, count = struct.unpack_from('<I16sI', cache, start)
    records = list(struct.iter_unpack('<20s4s', cache[start + 24:end]))
    assert version == 2 and count == len(records) and records == sorted(records)
    assert records.count((digest, bytes([2, 0, 0, 0]))) == 1
    offsets = [*struct.unpack_from(f'<{modules}I', cache, 4), len(cache)]
    for a, b in zip(offsets, offsets[1:]):
        version, _, count = struct.unpack_from('<I16sI', cache, a)
        assert version == 2 and b - a == 24 * (count + 1)
    print('PASS: signed arm64e listener, executable mode and trust cache', digest.hex())


def check_dispatch(build, board):
    source, = board.glob('.work/UniXNU/out/*/*/*/tree/.cache/xnu-work/bsd/kern/kern_exec.c')
    code = source.read_text()
    start = code.index('static bool\nnative_exec_denied(')
    selector = code[start:code.index('\n}', start) + 2]
    harness = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#define MAXPATHLEN 1024
#define zalloc(zone) malloc(MAXPATHLEN)
#define zfree(zone, p) free(p)
struct vnode { const char *path; };
static int vn_getpath(struct vnode *vp, char *p, int *len) {
    assert(strlen(vp->path) < (size_t)*len);
    strcpy(p, vp->path);
    return 0;
}
static int lapis_disable_watchdogd;
static const char native_deny_exec[] = "/usr/libexec/mobileactivationd,/usr/libexec/cryptexd";
""" + selector + r"""
int main(void) {
    struct vnode watchdog = {"/usr/libexec/watchdogd"};
    struct vnode mobile = {"/usr/libexec/mobileactivationd"};
    struct vnode cryptex = {"/usr/libexec/cryptexd"};
    struct vnode other = {"/usr/libexec/watchdogd-helper"};
    struct vnode listener = {"/private/var/ngpu/bin/lapis-absentd"};
    assert(!native_exec_denied(&watchdog, true));
    lapis_disable_watchdogd = 1;
    assert(native_exec_denied(&watchdog, true));
    assert(!native_exec_denied(&watchdog, false));
    assert(native_exec_denied(&mobile, true));
    assert(native_exec_denied(&cryptex, true));
    assert(!native_exec_denied(&other, true));
    assert(!native_exec_denied(&listener, true));
}
"""
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        exe = Path(tmp) / 'dispatch'
        subprocess.run(['clang', '-std=c11', '-x', 'c', '-', '-o', exe],
                       input=harness, text=True, check=True)
        subprocess.run([exe], check=True)
    print('PASS: XNU service selection, switch and watchdog fallback')


def check_clock(build, board, kernel):
    binary, = board.glob('.work/UniXNU/out/*/*/*/tree/build/xnu/ios-obj/*/mach.development.bcm2837.unstripped')
    stamp = re.search(rb'Darwin Kernel Version [^;\x00]+;', binary.read_bytes()).group()
    assert stamp in kernel
    date = stamp.decode().split(': ', 1)[1]
    epoch = int(datetime.datetime.strptime(date, '%a %b %d %H:%M:%S UTC %Y;')
                .replace(tzinfo=datetime.timezone.utc).timestamp())
    source = (board / '.work/UniXNU/drivers/ArmDTPlatform/ArmDTPlatform.cpp').read_text()
    clock = source[source.index('namespace {\n// "Darwin Kernel Version'):source.index('void\nArmDTPlatform::setGMTTimeOfDay')]
    harness = """
#include <cassert>
#include <cstdint>
class ArmDTPlatform { public: long getGMTTimeOfDay(); };
static uint64_t armdt_platform_clock_floor;
static int (*volatile gClockRead)(uint64_t *);
static uint64_t rtc;
static int readClock(uint64_t *out) { *out = rtc; return 0; }
""" + f'const char version[] = "{stamp.decode()}";\n' + clock + """
int main() {
    ArmDTPlatform platform;
    assert(platform.getGMTTimeOfDay() == BUILD_EPOCH);
    gClockRead = readClock;
    rtc = BUILD_EPOCH - 3600;
    assert(platform.getGMTTimeOfDay() == BUILD_EPOCH);
    rtc = BUILD_EPOCH + 3600;
    assert(platform.getGMTTimeOfDay() == BUILD_EPOCH + 3600);
}
"""
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        exe = Path(tmp) / 'boot-clock'
        subprocess.run(['clang++', '-std=c++17', '-x', 'c++', f'-DBUILD_EPOCH={epoch}', '-', '-o', exe],
                       input=harness, text=True, check=True)
        subprocess.run([exe], check=True)
    print('PASS: calendar floor', date, 'later RTC wins')


if __name__ == '__main__':
    build = Path(sys.argv[1]).resolve()
    board = build / 'work/board'
    kernel = lzma.decompress((build / 'images/kernel.lzma').read_bytes())
    check_policy(board, kernel)
    check_listener(build)
    check_dispatch(build, board)
    check_clock(build, board, kernel)

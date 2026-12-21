#!/usr/bin/env python3
"""Check the release launchd policy and ArmDTPlatform calendar against the packed kernel."""
import datetime
import lzma
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile
import tomllib


def check_policy(board, kernel):
    config = tomllib.loads((board / 'release/release01/unixnu.toml').read_text())
    args = next(e['args'] for e in config['entry'] if e['id'] == config['boot']['default']).split()
    assert 'disable-watchdogd=1' in args
    assert [a for a in args if a.startswith('deny-exec=')] == ['deny-exec=none']
    assert not any(a.startswith(('exec-stand-in=', 'disable-jobs=')) for a in args)
    expected = dict.fromkeys(('com.apple.watchdogd', 'com.apple.mobileactivationd',
                              'com.apple.security.cryptexd', 'com.apple.lskdd',
                              'com.apple.CSCSupportd', 'com.apple.mdmclient.daemon.runatboot'), True)
    assert plistlib.dumps(expected, fmt=plistlib.FMT_BINARY) in kernel
    assert b'org.unixnu.lapis.boot-jobs' not in kernel
    assert b'/usr/libexec/watchdogd\0' not in kernel
    assert b'kernel watchdogd exit guard armed' in kernel
    print('PASS: binary launchd policy, no service substitution, watchdog exit guard')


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
    check_clock(build, board, kernel)

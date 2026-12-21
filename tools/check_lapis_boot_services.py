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
    assert not any(a.startswith('deny-exec=') for a in args)
    assert 'exec-stand-in=/private/var/ngpu/bin/lapis-absentd' in args
    assert b'/usr/libexec/mobileactivationd,/usr/libexec/cryptexd\0' in kernel
    assert not any(arg.startswith('disable-jobs=') for arg in args)
    start = kernel.index(b'<key>com.apple.watchdogd</key>')
    entries = kernel[start:kernel.index(b'\0', start)]
    jobs = plistlib.loads(b'<plist version="1.0"><dict>' + entries + b'</dict></plist>')
    assert jobs['com.apple.watchdogd'] and 'com.apple.mobileactivationd' not in jobs
    assert not {'com.apple.apsd', 'com.apple.timed', 'com.apple.accountsd', 'com.apple.akd'} & jobs.keys()
    label = b'org.unixnu.lapis.boot-jobs'
    start = kernel.rindex(b'<?xml', 0, kernel.index(b'<string>' + label + b'</string>'))
    job = plistlib.loads(kernel[start:kernel.index(b'\0', start)])
    assert job['RunAtLoad'] and job['ProgramArguments'][:2] == ['/bin/sh', '-c']
    script = job['ProgramArguments'][2]
    assert script == (board / 'package/lapis-boot-jobs.sh').read_text()
    assert b'/Library/LaunchDaemons/' + label + b'.plist' in kernel
    check_jobs(script)
    print('PASS: packed launchd policy, job scope and post-import launchctl scenarios')


def check_jobs(script):
    # Exercise the packaged policy with recorded launchctl states.
    mock = r"""
launchctl() {
    case "$1" in
    print-disabled) echo "$disabled_list" ;;
    print)
        case "$2" in
        system/com.apple.watchdogd) state=$watchdog ;;
        system/com.apple.mobileactivationd) state=$activation ;;
        *) exit 2 ;;
        esac
        [ -n "$state" ] || return 1
        printf 'state = %s\n' "$state" ;;
    *) echo "$1 $2" ;;
    esac
}
"""
    script = script.replace('/bin/launchctl', 'launchctl').replace('/bin/sleep', ':')
    script = script.replace('/bin/rm ', ': ')
    mobile = 'system/com.apple.mobileactivationd'
    watchdog = 'system/com.apple.watchdogd'
    both = '"com.apple.watchdogd" => disabled\n"com.apple.mobileactivationd" => disabled'
    pending = 'spawn scheduled'
    for overrides, a, w, expected in [
        ('', pending + '\nproperties = force-enabled', pending,
         ['disable ' + watchdog, 'bootout ' + watchdog]),
        (both, '', '', []),
        (both, 'not running', 'running', []),
        (both, 'running', 'waiting\npid = 91', []),
    ]:
        result = subprocess.run(['/bin/sh', '-c', mock + script], text=True, check=True,
                                env=dict(disabled_list=overrides, activation=a, watchdog=w),
                                stdout=subprocess.PIPE)
        assert result.stdout.splitlines() == expected, result.stdout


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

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


def check_writer(build, board, expected):
    # Exercise the same selection and bounded writes as the pre-launchd hook.
    header, = board.glob('.work/UniXNU/out/*/*/*/tree/build/tb710fu-source-storage/lapis-launchd.h')
    source = (board / 'package/BootWatchdogPolicy.c').read_text()
    constants = source[source.index('static const char policy_head'):source.index('static void\nclean_stale')]
    append = source[source.index('volatile int tb710fu_watchdog_policy_status'):
                    source.index('int\nnative_boot_watchdog_policy_apply')]
    body = source[source.index('    int error = 0;\n    char xml'):]
    select = body[:body.index('    int32_t result = 0;')]
    write_loop = body[body.index('    for (size_t sent = 0; sent < policy_len;'):
                      body.index('    struct fchown_args owner')]
    harness = """
#include <errno.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include "lapis-launchd.h"
struct write_args { int fd; char *cbuf; size_t nbyte; };
typedef long user_ssize_t;
#define copyout(src, dst, n) (memcpy(dst, src, n), 0)
#define write(p, wr, n) (*(n) = fwrite((wr)->cbuf, 1, (wr)->nbyte, stdout), 0)
""" + constants + append + """
int main(int argc, char **argv) {
    char scratch[1024];
    int fd = 1, enabled = 1;
    const char *jobs = argv[1];
""" + select + write_loop + """
done:
    return error;
}
"""
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        exe = Path(tmp) / 'policy'
        subprocess.run(['clang', '-I', header.parent, '-x', 'c', '-', '-o', exe],
                       input=harness, text=True, check=True)
        assert subprocess.check_output([exe, '']) == plistlib.dumps(expected, fmt=plistlib.FMT_BINARY)
        extended = subprocess.check_output([exe, 'org.unixnu.extra'])
        assert plistlib.loads(extended) == {**expected, 'org.unixnu.extra': True}
    print('PASS: complete binary policy writes and disable-jobs extension')


def check_runtime_job(kernel, labels):
    pos = kernel.index(b'<string>org.unixnu.lapis.policy</string>')
    start = kernel.rindex(b'<?xml', 0, pos)
    job = plistlib.loads(kernel[start:kernel.index(b'</plist>', pos) + 8])
    args = job['ProgramArguments']
    assert job['RunAtLoad'] and args[:2] == ['/bin/sh', '-c']
    assert args[3:] == ['lapis-policy', *labels]
    script = args[2].replace('/bin/launchctl', 'mockctl').replace('/usr/bin/logger', 'echo')
    script = script.replace('/bin/rm', ':').replace('/bin/sleep', ':')
    mock = r"""
mockctl() {
    case $1 in
    print-disabled) [ "$disabled" = yes ] && echo "\"$label\" => disabled"; return 0 ;;
    disable) disabled=yes; echo "disable $2"; return 0 ;;
    print) [ "$absent" = yes ] && return 1; echo "state = $state" ;;
    bootout) echo "bootout $2"; [ "$refused" = yes ] && return 1; absent=yes; return 0 ;;
    esac
}
"""
    for state, absent, disabled, refused, rc, unload in (
            ('spawn scheduled', 'no', 'no', 'no', 0, True),
            ('waiting', 'no', 'yes', 'yes', 1, True),
            ('running', 'no', 'no', 'no', 1, False),
            ('not running', 'yes', 'yes', 'no', 0, False)):
        env = dict(state=state, absent=absent, disabled=disabled, refused=refused)
        proc = subprocess.run(['/bin/sh', '-c', mock + script, args[3], labels[0]],
                              text=True, stdout=subprocess.PIPE, env=env)
        assert proc.returncode == rc, proc.stdout
        assert ('disable system/' + labels[0] in proc.stdout) == (disabled == 'no'), proc.stdout
        assert ('bootout system/' + labels[0] in proc.stdout) == unload, proc.stdout
        assert 'override=disabled job=' + ('loaded' if rc else 'absent') in proc.stdout, proc.stdout
    print('PASS: packed launchd job, scheduled, refused, live and absent services')


def check_policy(build, board, kernel):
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
    # Other prelinked components have their own system executable lists.
    obj, = board.glob('.work/UniXNU/out/*/*/*/tree/build/xnu/ios-obj/*/bsd/DEVELOPMENT/kern_exec.o')
    dispatch = obj.read_bytes()
    assert b'exec-stand-in\0' in dispatch
    assert b'/usr/libexec/watchdogd' not in dispatch
    assert b'watchdogd critical exit suppressed' in kernel
    check_writer(build, board, expected)
    check_runtime_job(kernel, list(expected)[:3])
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
    check_policy(build, board, kernel)
    check_clock(build, board, kernel)

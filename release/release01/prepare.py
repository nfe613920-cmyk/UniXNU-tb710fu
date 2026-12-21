"""Assemble RELEASE01 from local Git objects and read-only build inputs."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib


def git(repo, *args):
    return subprocess.check_output(['git', '-C', repo, *args], text=True).strip()


def checkout(source, target, revision):
    print(f'{target.name} {revision}')
    subprocess.run(['git', 'clone', '-q', '--shared', '--no-checkout', source, target], check=True)
    git(target, 'checkout', '-q', '--detach', revision)


def submodules(source, target):
    for line in git(target, 'ls-files', '--stage').splitlines():
        if line.startswith('160000 '):
            _, revision, _, path = line.split(maxsplit=3)
            checkout(source / path, target / path, revision)
    git(target, 'submodule', 'init', '--quiet')


def build_addons(cache, board, dest, stage):
    tools = cache / 'out/nm-tools'
    work = dest / 'metal'
    work.mkdir()
    mesa = work / 'mesa-src'
    checkout(cache / 'out/upstream/mesa', mesa, '85fda3b36405bcaea8bffc64aa4f2651dc90770d')
    cargo = work / 'cargo'
    for part in ('cache', 'index'):
        shutil.copytree(tools / 'cargo/registry' / part, cargo / 'registry' / part)
    env = dict(os.environ, RUSTUP_HOME=str(tools / 'rustup'), CARGO_HOME=str(cargo),
               CARGO_NET_OFFLINE='true', LD64=str(tools / 'darwin/bin/ld'),
               PATH=f"{tools}/venv/bin:{tools}/sign/bin:{os.environ['PATH']}")
    # UniXNU scripts/absent-service/build.py, using the same Linux tools as the HAL.
    agent = dest / 'lapis-absentd'
    subprocess.run(['clang', '--ld-path=' + env['LD64'], '-target', 'arm64e-apple-macos27.0',
                    '-isysroot', env['SDKROOT'], '-Os', '-Wall', '-Wextra', '-Werror', '-fblocks',
                    '-framework', 'CoreFoundation', '-o', agent,
                    board / '.work/UniXNU/scripts/absent-service/absentd.c'], env=env, check=True)
    subprocess.run(['rcodesign', 'sign', '-C', '/dev/null', '--binary-identifier',
                    'org.unixnu.absentd', agent], env=env, check=True)
    audio = dest / 'audio'
    subprocess.run(['python3', 'scripts/build-tb710fu-audio-hal.py', audio],
                   cwd=board, env=env, check=True)
    gpu = work / 'addon'
    subprocess.run(['python3', 'scripts/build-tb710fu-native-metal-v2.py',
                    '--mesa-src', mesa, '--mesa-build', work / 'mesa-build',
                    '--work', work / 'build', '--out', gpu], cwd=board, env=env, check=True)
    subprocess.run(['python3', 'scripts/tb520fu-metal-addon.py',
                    cache / '.work/lapis/release01', gpu / 'gpuaddon.bin', audio / 'Tb710fuAudio.driver', agent, stage],
                   cwd=board, env=env, check=True)


def prepare(deps, dest, panic_hold):
    source = Path(__file__).resolve().parents[2]
    cache = deps / 'work/UniXNU-tb520fu'
    inputs = cache / '.work'
    board = dest / 'work/board'
    checkout(source, board, git(source, 'rev-parse', 'HEAD'))
    submodules(cache, board)
    pins = json.loads((board / 'upstream.lock.json').read_text())
    feeds = tomllib.loads((board / 'unixnu.lock').read_text())['source']
    patches = board / 'patches/release01'
    if panic_hold:
        core = board / 'patches/xnu/core'
        shutil.copyfile(patches / 'panic-hold.patch', core / 'panic-hold.patch')
        with (core / 'series').open('a') as series:
            series.write('panic-hold.patch\n')
    work = board / '.work'
    fw = work / 'uefi-sheng'
    unixnu = work / 'UniXNU'
    checkout(inputs / 'uefi-sheng', fw, pins['uefi']['commit'])
    git(fw, 'apply', board / 'firmware/patches/0001-simplefb-validate-region-and-propagate-gop-errors.patch',
        patches / 'uefi-sec.patch')
    shutil.copytree(board / 'uefi/tb520fuPkg', fw / 'Platforms/Lenovo/tb520fuPkg')
    for path in ('Common/Mu', 'Common/Mu_OEM_Sample', 'Silicium-ACPI', 'Binaries',
                 'Silicon/Silicium/OpensslPkg/Library/OpensslLib/openssl'):
        (fw / path).rmdir()
        (fw / path).symlink_to(inputs / 'uefi-sheng' / path)

    checkout(inputs / 'UniXNU', unixnu, pins['unixnu']['commit'])
    submodules(inputs / 'UniXNU', unixnu)
    git(unixnu, 'apply', patches / 'unixnu-boot.patch', patches / 'unixnu-xnu.patch')
    git(unixnu, 'apply', patches / 'unixnu-swapin.patch')
    git(unixnu, 'apply', patches / 'unixnu-ubsan.patch')
    git(unixnu, 'apply', '--directory=scripts/linux', board / 'tools/linux/tb520fu/cc-kext.patch')
    git(unixnu / 'drivers/DarwinBoot', 'apply', patches / 'DarwinBoot.patch')
    git(unixnu / 'drivers/ArmDTPlatform', 'apply', patches / 'ArmDTPlatform-utc.patch')
    checkout(inputs / 'Adreno740', work / 'Adreno740', 'fabdf173f4de125f4e5d09c961539658694e95f6')
    git(work / 'Adreno740', 'apply', patches / 'Adreno740.patch')
    git(work / 'Adreno740', 'apply', patches / 'Adreno740-smmu.patch')

    out = unixnu / 'out'
    (out / 'feeds').mkdir(parents=True)
    ports = {'ArmCpu-55c46b3e': 'Tb710fuArmCpu', 'ShengUfs-9dc8c54d': 'ShengUfsPort'}
    for feed in (inputs / 'UniXNU/out/feeds').iterdir():
        target = out / 'feeds' / feed.name
        if feed.name in ports:
            checkout(feed, target, feeds[ports[feed.name]]['commit'])
            if feed.name == 'ArmCpu-55c46b3e':
                git(target, 'apply', patches / 'ArmCpu.patch')
        else:
            target.symlink_to(feed)

    profile = Path('tb710fu') / pins['os_profile'] / 'tb710fu_macos'
    resolved = out / profile
    (work / 'resolved-work.txt').write_text(str(resolved) + '\n')
    conf = resolved / 'edk2-conf'
    conf.mkdir(parents=True)
    for name in ('build_rule', 'tools_def', 'target'):
        shutil.copyfile(out / 'feeds/mu_basecore-8f10084c/BaseTools/Conf' / (name + '.template'),
                        conf / (name + '.txt'))
    tools = resolved / 'toolchain'
    tools.mkdir()
    for name in ('clang', 'lld-link', 'llvm-lib', 'llvm-rc'):
        (tools / name).symlink_to(shutil.which(name))

    old = inputs / 'UniXNU/out' / profile / 'tree/.cache'
    new = resolved / 'tree/.cache'
    (new / 'linux').mkdir(parents=True)
    for name in ('Libc', 'llvm-project'):
        (new / 'linux' / name).symlink_to(old / 'linux' / name)
    shutil.copytree(old / 'sources', new / 'sources', symlinks=True)
    # Keep prepare-xnu-source.py's upstream blob verification for offline headers.
    manifest = new / 'sources/xnu-trustcache-8796.101.5.json'
    headers = json.loads(manifest.read_text())
    for header in headers:
        header['download_url'] = (old / 'xnu-work/EXTERNAL_HEADERS/TrustCache' / header['name']).as_uri()
    manifest.write_text(json.dumps(headers))

    for path in ('linux-tools', 'otg-binaries-cache', 'UniXNU/out/ipsw', 'lapis/sim'):
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        (work / path).symlink_to(inputs / path)
    (dest / 'device-dump').symlink_to(deps / 'device-dump')
    stage = work / 'lapis/release01'
    shutil.copytree(board / 'release/release01', stage)
    identity = board / 'tools/lapis_identity'
    library = dest / 'nvram.so'
    subprocess.run(['clang', '-std=c11', '-shared', '-fPIC', identity / 'nvram.c', '-o', library], check=True)
    subprocess.run([sys.executable, board / 'tools/lapis_adt_identity.py',
                    inputs / 'lapis/release01/lapis_8g9.adt', deps / 'identity/lapis/IDENTITY.BIN',
                    'stage', library, stage / 'lapis_8g9.adt'], check=True)
    for name in ('base-payload.fat', 'data192.dbr'):
        (stage / name).symlink_to(inputs / 'lapis/release01' / name)
    build_addons(cache, board, dest, stage)
    (dest / 'images').symlink_to(stage)
    return stage


if __name__ == '__main__':
    stage = prepare(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:] == ['--panic-hold'])
    subprocess.run(['./build-uefi.sh'], cwd=stage, check=True)
    subprocess.run(['./build-kernel.sh'], cwd=stage, check=True)
    subprocess.run([sys.executable, '-u', 'pack-release.py'], cwd=stage, check=True)

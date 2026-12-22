#!/usr/bin/env python3
"""Run the OnePlus platform-keystore suite against the lapis driver."""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
REV = '190aa67ffd3069f0e4b33e0123f2e9b8c246e615'


def check(repo):
    def fixture(name):
        return subprocess.check_output(
            ['git', '-C', repo, 'show', f'{REV}:drivers/common/platform/tests/{name}'], text=True)

    driver = ROOT / 'package/Tb710fuKeyStore.cpp'
    with tempfile.TemporaryDirectory(dir=ROOT / 'out') as tmp:
        work = Path(tmp)
        tests = work / 'tests'
        tests.mkdir()
        shutil.copyfile(driver.with_name('NativeKeyStoreRefKey.h'), work / 'NativeKeyStoreRefKey.h')
        shutil.copyfile(driver, work / 'KeyStoreStandIn.cpp')
        (tests / 'ShadowHashSamples.h').write_text(fixture('ShadowHashSamples.h'))
        (tests / 'KeyStoreHostFixture.h').write_text(fixture('KeyStoreHostFixture.h') +
            '\nconstexpr IOReturn kIOReturnUnsupported = static_cast<IOReturn>(0xe00002c7);\n')
        for name in re.findall(r'^#include <([^>]+/[^>]+)>', driver.read_text(), re.M):
            header = work / 'host' / name
            header.parent.mkdir(parents=True, exist_ok=True)
            header.write_text('#include "KeyStoreHostFixture.h"\n')

        # The OnePlus negative-selector loop covers 43 alongside unknown selectors.
        suite = fixture('keystore.cpp')
        assertion = 'assert(secd->externalMethod(sel, &x) == kAksError);'
        assert suite.count(assertion) == 1 and '36u, 43u, 73u' in suite
        suite = suite.replace(assertion, 'assert(secd->externalMethod(sel, &x) == '
                             '(sel == 43 ? kIOReturnBadArgument : kAksError));')
        suite = suite.replace('#include "ShadowHashSamples.h"', '#include "ShadowHashSamples.h"\n#include "lapis_refkey.h"')
        shutil.copyfile(ROOT / 'tests/lapis_refkey.h', tests / 'lapis_refkey.h')
        # Match the system-keychain and implicit configuration reads used by macOS.
        marker = '    // Round-trip boundary lengths'
        assert suite.count(marker) == 1
        suite = suite.replace(marker, """
    {
        // macOS 26C5035r ctkd has access-keychain-keys, like secd.
        MockTask ctkd{false, {"com.apple.keystore.access-keychain-keys",
                              "com.apple.keystore.class.wku", "com.apple.keystore.sik.access"}};
        IOUserClient *token = openAs(service, ctkd, 501);
        testTokenClient(token, btState);
        token->release();
        gCurrentUid = 0;
        testSelector43(secd);
        int64_t gp = 0, systemGp = 0;
        assert(getGracePeriod(secd, 0, systemGp) == kIOReturnSuccess);
        assert(getGracePeriod(secd, -6, gp) == kIOReturnSuccess && gp == systemGp);
        for (int64_t bag : {-4, -5, -7})
            assert(getGracePeriod(secd, bag, gp) == kIOReturnNotFound);
        assert(setConfig(secd, -6, configDer({})) == kIOReturnNotFound);
        uint8_t buf[64]{};
        IOExternalMethodArguments implicit{nullptr, 0, nullptr, 0, buf, sizeof(buf)};
        assert(secd->externalMethod(31, &implicit) == kIOReturnSuccess);
        std::map<std::string, int64_t> fields;
        assert(decodeDerState(buf, implicit.structureOutputSize, fields));
        assert(fields.at("gp") == systemGp);
        implicit.scalarInputCount = 1;
        assert(secd->externalMethod(31, &implicit) == kIOReturnBadArgument);
    }
""" + marker)
        for marker, calls in (
            ('    // 5. applekeystored', """
    auto decrypt501 = testUserRefKey(secd501, secd502);
    std::vector<uint8_t> recovered501;
"""),
            ('        IOExternalMethodArguments blocked{uIn501', """
        assert(callRefKey(secd501, decrypt501, recovered501, false, -2) != kIOReturnSuccess);
        assert(callRefKey(secd501, decrypt501, recovered501, false, -501) != kIOReturnSuccess);
"""),
            ('        // Pre-reboot secd501 blob', """
        assert(callRefKey(secd501r, decrypt501, recovered501, false, -2) == kIOReturnSuccess);
        assert(recovered501 == derOctet({1, 2, 3}));
""")):
            assert suite.count(marker) == 1
            suite = suite.replace(marker, calls + marker)
        (tests / 'keystore.cpp').write_text(suite)
        subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-pthread',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        '-Ihost', '-Itests', 'tests/keystore.cpp', '-lcrypto', '-o', 'keystore'],
                       cwd=work, check=True)
        subprocess.run(['./keystore'], cwd=work, check=True)
    print('PASS: OnePlus platform-keystore, UniXNU selector 43 class 10 device/session/user bags, lock and reload, ctkd permissions, ASan and UBSan')


if __name__ == '__main__':
    check(Path(sys.argv[1]))

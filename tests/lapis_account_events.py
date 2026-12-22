#!/usr/bin/env python3
"""Exercise the compact-log filter with synthetic fields and known event shapes."""
from pathlib import Path
import subprocess

FILTER = Path(__file__).resolve().parents[1] / 'tools/lapis_account_events.awk'


def check():
    cases = [
        ('ctkd', '[com.apple.CryptoTokenKit:sepkey] (akd<private>) unable to generate key: error e00002c7(-536870201) ACL=secret', 'ctkd sepkey:akd:unsupported'),
        ('kernel', 'AppleKeyStore: selector 43 refused: non-symmetric key creation', 'kernel aks43:non-symmetric'),
        ('kernel', 'AppleKeyStore: selector 43 refused: unavailable bag', 'kernel aks43:bag'),
        ('akd', 'Failed to create reference key Code=-26275', 'akd reference-key:-26275'),
        ('secd', 'ks_encrypt_data (db): failed: Code=-25291', 'secd encrypt:-25291'),
        ('PasswordBreachAgent', 'SecItemCopyMatching failed with error code -50.', 'PasswordBreachAgent copy:-50'),
        ('PasswordBreachAgent', 'SecItemCopyMatching failed with error code -500.', None),
        ('PasswordBreachAgent', 'Could not create password bag.', 'PasswordBreachAgent password-bag:failed'),
        ('launchd', '[system/com.apple.mobileactivationd [670]:] Successfully spawned mobileactivationd[670] because ipc (mach)', 'mobileactivationd spawn:mach'),
        ('launchd', '[system/com.apple.watchdogd [3]:] exited SIGTRAP', 'watchdogd exit:SIGTRAP'),
        ('launchd', '[system/com.apple.security.cryptexd [4]:] exited OS_REASON_LIBSYSTEM', 'cryptexd exit:LIBSYSTEM'),
        ('launchd', '[system/com.apple.watchdogd.optin.registration] exited SIGTRAP', None),
        ('runningboardd', 'Assertion 179-426-1202', None),
        ('log', 'predicate: SecItemCopyMatching failed with error code -50.', None),
    ]
    time = '2026-12-22 08:02:19.564'
    lines = ''.join(f'{time} E {proc}[1:a] {message} secret\n' for proc, message, _ in cases)
    result = subprocess.run(['awk', '-f', FILTER], input=lines, text=True, capture_output=True, check=True)
    assert result.stdout.splitlines() == [f'{time} {label}' for _, _, label in cases if label], result.stdout
    print('PASS: account and launchd compact-log events, code boundaries and redaction')


if __name__ == '__main__':
    check()

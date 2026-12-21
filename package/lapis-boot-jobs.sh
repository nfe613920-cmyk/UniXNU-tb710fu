#!/bin/sh
# SPDX-License-Identifier: BSD-2-Clause-Patent
# Adapted from yzddmr6/onepluspad-2pro-macos eafb14c, image/project-links.sh.
# launchd can import a job despite the pre-boot disabled.plist.
set -u
disabled=$(/bin/launchctl print-disabled system)
result=0
for job in com.apple.mobileactivationd com.apple.watchdogd; do
    target=system/$job
    case $disabled in
    *"\"$job\" => disabled"*) ;;
    *) /bin/launchctl disable "$target" || result=1 ;;
    esac
    state=$(/bin/launchctl print "$target" 2>/dev/null) || continue
    # A first launch may still be exiting. Never boot out a live watchdogd.
    case $state in
    *"state = running"*|*"pid = "*)
        /bin/sleep 2
        state=$(/bin/launchctl print "$target" 2>/dev/null) || continue ;;
    esac
    case $state in
    *"state = running"*|*"pid = "*) continue ;;
    *"state = spawn scheduled"*|*"state = not running"*|*"state = waiting"*)
        /bin/launchctl bootout "$target" || result=1 ;;
    esac
done
# The booting kernel installs this job. Do not leave it for a rollback kernel.
/bin/rm -f /Library/LaunchDaemons/org.unixnu.lapis.boot-jobs.plist || result=1
exit "$result"

#!/bin/sh
# SPDX-License-Identifier: BSD-2-Clause-Patent
# System overrides from OnePlus image/project-links.sh, applied after the startup wave.
set -u
/bin/rm -f /Library/LaunchDaemons/org.unixnu.lapis.policy.plist || exit 1
/bin/sleep 20
result=0
for label in "$@"; do
    target=system/$label
    case $(/bin/launchctl print-disabled system) in
    *"\"$label\" => disabled"*) ;;
    *) /bin/launchctl disable "$target" || result=1 ;;
    esac
    state=$(/bin/launchctl print "$target" 2>/dev/null) || continue
    # Never stop a running critical daemon.
    case $state in
    *"state = running"*|*"pid = "*) continue ;;
    *"state = spawn scheduled"*|*"state = waiting"*|*"state = not running"*)
        /bin/launchctl bootout "$target" || result=1 ;;
    esac
done
disabled=$(/bin/launchctl print-disabled system) || exit 1
for label in "$@"; do
    case $disabled in
    *"\"$label\" => disabled"*) override=disabled ;;
    *) override=missing; result=1 ;;
    esac
    if /bin/launchctl print "system/$label" >/dev/null 2>&1; then
        job=loaded
        result=1
    else
        job=absent
    fi
    /usr/bin/logger -t lapis-policy "$label override=$override job=$job"
done
exit "$result"

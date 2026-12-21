#!/bin/sh
# SPDX-License-Identifier: BSD-2-Clause-Patent
# System overrides from OnePlus image/project-links.sh, applied after the startup wave.
set -u
/bin/rm -f /Library/LaunchDaemons/org.unixnu.lapis.policy.plist || exit 1
/bin/sleep 20
# Overrides affect future imports. SIP protects the current system jobs.
disabled=$(/bin/launchctl print-disabled system) || exit 1
result=0
for label in "$@"; do
    target=system/$label
    case $disabled in
    *"\"$label\" => disabled"*) ;;
    *) /bin/launchctl disable "$target" || result=1 ;;
    esac
done
disabled=$(/bin/launchctl print-disabled system) || exit 1
for label in "$@"; do
    case $disabled in
    *"\"$label\" => disabled"*) override=disabled ;;
    *) override=missing; result=1 ;;
    esac
    state=$(/bin/launchctl print "system/$label" 2>&1)
    case $state in
    *"Could not find service"*) job=absent ;;
    *"force-enabled"*) job=force-enabled; result=1 ;;
    *"state = "*) job=loaded; result=1 ;;
    *) job=unknown; result=1 ;;
    esac
    /usr/bin/logger -t lapis-policy "$label override=$override job=$job"
done
exit "$result"

# SPDX-License-Identifier: BSD-2-Clause-Patent
# Read "log show --style compact" on the source system. Emit fixed labels only.
function event(kind) { print $1, $2, process, kind }
$1 !~ /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]$/ || $2 !~ /^[0-9:.]+$/ { next }
{
    process = $4
    sub(/\[.*/, "", process)
}
process == "launchd" {
    if (/com\.apple\.mobileactivationd([ :\]]|$)/) process = "mobileactivationd"
    else if (/com\.apple\.security\.cryptexd([ :\]]|$)/) process = "cryptexd"
    else if (/com\.apple\.watchdogd([ :\]]|$)/) process = "watchdogd"
    else next
    if (/Successfully spawned/) {
        if (/because ipc \(mach\)/) event("spawn:mach")
        else if (/because.*[Kk]eep[Aa]live/) event("spawn:keepalive")
        else if (/because.*[Ee]vent/) event("spawn:event")
        else event("spawn:other")
    }
    if (/SIGTRAP|Trace\/BPT trap/) event("exit:SIGTRAP")
    if (/OS_REASON_LIBSYSTEM/) event("exit:LIBSYSTEM")
    if (/Launch Constraint Violation/) event("exit:launch-constraint")
    next
}
process == "kernel" && /AppleKeyStore: selector 43 refused:/ {
    if (/non-symmetric key creation/) event("aks43:non-symmetric")
    else if (/unavailable bag/) event("aks43:bag")
    else if (/invalid request/) event("aks43:argument")
    else if (/unsupported operation or blob/) event("aks43:operation-or-blob")
}
process == "ctkd" && /sepkey.*unable to generate key: error e00002c7/ {
    event(/\(akd</ ? "sepkey:akd:unsupported" : "sepkey:other:unsupported")
}
process == "akd" && /Failed to create reference key/ && /Code=-26275([^0-9]|$)/ { event("reference-key:-26275") }
process == "secd" && /ks_encrypt_data/ && /Code=-25291([^0-9]|$)/ { event("encrypt:-25291") }
process == "PasswordBreachAgent" {
    if (/Failed to create canary keychain item/) event("canary:failed")
    if (/SecItemCopyMatching failed with error code -50([^0-9]|$)/) event("copy:-50")
    if (/Could not create password bag/) event("password-bag:failed")
}
process == "mobileactivationd" && /Failed to validate OIC/ { event("identity:OIC-failed") }
process == "watchdogd" && /IOWatchdog|IOWatchDogTimer/ && /[Ff]ail|not found/ { event("watchdog:backend-error") }
process == "cryptexd" && /Failed to copy grafted system cryptexes/ { event("graft:copy-failed") }

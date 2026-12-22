// SPDX-License-Identifier: BSD-2-Clause-Patent
// Origin-Ref: limingerf/UniXNU-tb710fu@58abced63c1b03c2fe5bbbafe2eabfa22ed2621d
// Reuses only the 5 verified 26C5035r IOWatchdog symbol VAs and 276 PAC vtable
// diversity discriminators. Does NOT reuse noop hardware slots and does NOT
// spoof IOPMUPrimary.
//
// TB520FU (lapis, SM8650) Gunyah virtual watchdog XNU arm64e backend.
// Default-off unless explicitly opted in via boot-arg `tb710fu-gh-wdt=1`.

#include "GunyahWatchdogCore.h"

#include <IOKit/IOLib.h>
#include <IOKit/IOService.h>
#include <kern/clock.h>
#include <libkern/OSKextLib.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSMetaClass.h>
#include <libkern/c++/OSSymbol.h>
#include <libkern/libkern.h>
#include <pexpert/pexpert.h>
#include <ptrauth.h>
#include <stdint.h>
#include <string.h>

namespace {

// Verified 26C5035r kernelcache virtual addresses (checked by check_lapis_watchdog_kernel.py).
constexpr uintptr_t kIOWatchdogMetaClassVA = 0xfffffff00cb11900ULL;
constexpr uintptr_t kIOWatchdogC2VA        = 0xfffffff008d0b604ULL;
constexpr uintptr_t kIOWatchdogNewVA       = 0xfffffff008d0b6acULL;
constexpr uintptr_t kIOWatchdogStartVA     = 0xfffffff008d0b6d8ULL;
constexpr uintptr_t kIOWatchdogGlobalVA    = 0xfffffff00cb11928ULL;

constexpr uint16_t kWatchdogMetaClassBaseDiversity = 0xcda1u;
constexpr unsigned kWatchdogVtableSlots = 276u;
constexpr unsigned kSlotEnableWatchdog  = 272u; // +0x880
constexpr unsigned kSlotDisableWatchdog = 273u; // +0x888
constexpr unsigned kSlotExtendWatchdog  = 274u; // +0x890

// Verified 26C5035r IOWatchdog field offsets (checked by check_lapis_watchdog_kernel.py).
constexpr size_t kOffSuspended        = 0x8fu;
constexpr size_t kOffUserspaceEnabled = 0xa8u;
constexpr size_t kOffCheckinReceived  = 0xabu;
constexpr size_t kOffDeadline         = 0xc8u;
constexpr size_t kOffDefangRefCount   = 0xe0u;

static const uint16_t kWatchdogVtableDiversity[kWatchdogVtableSlots] = {
    0x3771u, 0x56b7u, 0xbaa2u, 0x3607u, 0x2e4au, 0x3a87u, 0x89a9u, 0xfffcu, 0xfc74u, 0x5635u, 0xbe60u, 0x32e5u,
    0x9209u, 0xb518u, 0x565fu, 0xab6du, 0x8ee2u, 0x46e9u, 0xe986u, 0x7ec6u, 0xb1d4u, 0x4a6au, 0xedc5u, 0x0112u,
    0xb5b6u, 0x2429u, 0x69d8u, 0x682cu, 0x7886u, 0x1f38u, 0x3b4bu, 0xb785u, 0xe3f2u, 0x5a9bu, 0xfb88u, 0x9439u,
    0x69d2u, 0x3c13u, 0x7d04u, 0x5c68u, 0x6a10u, 0x7a2au, 0xaf75u, 0x137eu, 0x0655u, 0xb634u, 0xd8c1u, 0xf903u,
    0x7094u, 0x29d3u, 0x8344u, 0x4e01u, 0x0103u, 0x2aafu, 0xaa49u, 0x93adu, 0x1fd6u, 0xeab2u, 0x1e42u, 0xd6dfu,
    0x8d1bu, 0xfaa7u, 0x9bb1u, 0x6307u, 0xf467u, 0x4f9eu, 0xca63u, 0xb616u, 0xfc65u, 0xcd21u, 0xaeb2u, 0xb713u,
    0xa726u, 0x1e4bu, 0x8cadu, 0x6e18u, 0x7974u, 0x43aau, 0x12e9u, 0x4578u, 0x4275u, 0xff53u, 0x1814u, 0x122eu,
    0x13f6u, 0x1d35u, 0xacb1u, 0x7eb0u, 0x1262u, 0x82ebu, 0x164eu, 0x37a5u, 0xb659u, 0x6c51u, 0xa20fu, 0xb3b6u,
    0x6bcbu, 0x5a20u, 0x5062u, 0x00d7u, 0x7c85u, 0x8a26u, 0x3539u, 0x688bu, 0x1e60u, 0x1955u, 0x0689u, 0xc256u,
    0xa383u, 0xf021u, 0x1f0au, 0xb4bbu, 0x8ffcu, 0xb5b9u, 0x8764u, 0x5d96u, 0x80d9u, 0x0c9cu, 0x5d0au, 0xcbccu,
    0x617du, 0x848au, 0x2312u, 0x3540u, 0xc257u, 0x3025u, 0x9fc2u, 0x5038u, 0xc666u, 0x6cc3u, 0x550cu, 0xa19au,
    0xa51bu, 0x4577u, 0x573cu, 0x1a4eu, 0x6c3du, 0xb049u, 0xc4b2u, 0xa40cu, 0x2275u, 0xb5aeu, 0xa7deu, 0xae96u,
    0xc369u, 0x4963u, 0x0a6cu, 0xe6f4u, 0x728eu, 0x694fu, 0x70deu, 0x14c3u, 0x5672u, 0xb7e1u, 0x227du, 0xabfeu,
    0x6ceau, 0xd052u, 0x7594u, 0xc960u, 0xbb00u, 0x84cfu, 0xf137u, 0x7c4eu, 0xb8b1u, 0xdfbau, 0x56a1u, 0xa315u,
    0x851du, 0xa2f8u, 0xce49u, 0x11d5u, 0xe617u, 0x9643u, 0x63aeu, 0x1096u, 0x8cf3u, 0x13a6u, 0x5fa0u, 0x42b6u,
    0x15d7u, 0x721du, 0x51f7u, 0x0bd5u, 0x18ecu, 0x8603u, 0xcf30u, 0xc90du, 0x7d59u, 0x4897u, 0x3c68u, 0xb085u,
    0x4529u, 0x639fu, 0xccfbu, 0x55ebu, 0xe933u, 0xaec3u, 0x5ec5u, 0x5219u, 0xc6b2u, 0x8a43u, 0x4a20u, 0xd9f2u,
    0x981au, 0xa27fu, 0xc4f9u, 0x6b87u, 0x60a1u, 0x7e78u, 0x36aau, 0x86efu, 0x9be9u, 0x7318u, 0x93b7u, 0x638eu,
    0x61a6u, 0x9175u, 0x136bu, 0xdb58u, 0x4a31u, 0x0988u, 0x5393u, 0xabe0u, 0x0ad9u, 0x6c99u, 0xd52du, 0xe213u,
    0x308fu, 0xd78du, 0x3a1du, 0xa390u, 0x240bu, 0x1b89u, 0x8d3cu, 0x2652u, 0x7f14u, 0x0759u, 0x63c4u, 0x800fu,
    0x9cc2u, 0x02acu, 0x785fu, 0xcc6bu, 0x82cdu, 0x808eu, 0x37ceu, 0xa4c7u, 0xe8deu, 0xa343u, 0x4bc0u, 0xf8a6u,
    0xac7fu, 0x7974u, 0xea1bu, 0x4b35u, 0x9eb4u, 0x595au, 0x5b2bu, 0x699eu, 0x2b52u, 0xf40eu, 0x0ddbu, 0x0f88u,
    0x8700u, 0x36c3u, 0x058eu, 0xf16eu, 0x3a71u, 0xda1eu, 0x10b6u, 0x8654u, 0xe2f7u, 0x59b4u, 0x7d00u, 0xb78au,
};

using NewFn   = void *(*)(size_t);
using CtorFn  = void (*)(void *, const OSMetaClass *);
using StartFn = bool (*)(void *, IOService *, uint64_t, uint64_t);

// Pure POD zero-initialized state (no static C++ constructors).
alignas(16) uint64_t gWatchdogVtable[kWatchdogVtableSlots];
tb520fu::watchdog::GunyahWatchdogController gController;
volatile uint32_t gWatchdogSpin;
uint32_t gWatchdogStarted;
uint32_t gWatchdogActive;
uintptr_t gWatchdogSlide;
bool gWatchdogSlideKnown;
const OSMetaClass *gWatchdogMeta;
IOService *gWatchdogService;

// Non-sleeping spinlock safe in thread, IRQ, standby, and PE_halt_restart contexts.
inline void spinLock() noexcept
{
    while (__atomic_exchange_n(&gWatchdogSpin, 1u, __ATOMIC_ACQUIRE) != 0u) {
        __asm__ volatile("yield");
    }
}

inline void spinUnlock() noexcept
{
    __atomic_store_n(&gWatchdogSpin, 0u, __ATOMIC_RELEASE);
}

tb520fu::watchdog::SmcResult gunyahSmcCall(uint64_t x0, uint64_t x1, uint64_t x2, uint64_t x3, void *)
{
    register uint64_t r0 __asm__("x0") = x0;
    register uint64_t r1 __asm__("x1") = x1;
    register uint64_t r2 __asm__("x2") = x2;
    register uint64_t r3 __asm__("x3") = x3;
    __asm__ volatile("smc #0"
                     : "+r"(r0), "+r"(r1), "+r"(r2), "+r"(r3)
                     :
                     : "x4", "x5", "x6", "x7", "x8", "x9", "x10", "x11", "x12", "x13",
                       "x14", "x15", "x16", "x17", "memory");
    tb520fu::watchdog::SmcResult out{};
    out.a0 = static_cast<int64_t>(r0);
    out.a1 = r1;
    out.a2 = r2;
    out.a3 = r3;
    return out;
}

tb520fu::watchdog::UserspaceHealth readWatchdogHealth(const void *self)
{
    tb520fu::watchdog::UserspaceHealth h{};
    h.now = mach_absolute_time();
    if (!self) {
        return h;
    }
    const auto *base = static_cast<const uint8_t *>(self);
    h.suspended = base[kOffSuspended] != 0;
    h.monitoring_enabled = base[kOffUserspaceEnabled] != 0;
    h.checkin_received = base[kOffCheckinReceived] != 0;
    uint32_t defang = 0;
    memcpy(&defang, base + kOffDefangRefCount, sizeof(defang));
    h.defanged = defang != 0;
    uint64_t deadline = 0;
    memcpy(&deadline, base + kOffDeadline, sizeof(deadline));
    h.deadline = deadline;
    return h;
}

void watchdogEnableHook(void *self)
{
    (void)self;
    spinLock();
    const int32_t err = gController.enable();
    spinUnlock();
    if (err != 0) {
        printf("TB710FU Watchdog: Gunyah enable failed err=%d\n", err);
    }
}

void watchdogDisableHook(void *self)
{
    (void)self;
    spinLock();
    const int32_t err = gController.disable();
    spinUnlock();
    if (err != 0) {
        printf("TB710FU Watchdog: Gunyah disable failed err=%d\n", err);
    }
}

void watchdogExtendHook(void *self)
{
    const auto health = readWatchdogHealth(self);
    spinLock();
    const int32_t err = gController.extend(health);
    spinUnlock();
    if (err == tb520fu::watchdog::kErrTimedOut) {
        printf("TB710FU Watchdog: refused extend after userspace deadline expiry\n");
    } else if (err != 0) {
        printf("TB710FU Watchdog: Gunyah extend failed err=%d\n", err);
    }
}

const OSMetaClass *findMetaClass(const char *name)
{
    const OSSymbol *symbol = OSSymbol::withCString(name);
    if (!symbol) {
        return nullptr;
    }
    const OSMetaClass *meta = OSMetaClass::getMetaClassWithName(symbol);
    symbol->release();
    return meta;
}

bool resolveSlide()
{
    if (gWatchdogSlideKnown) {
        return gWatchdogMeta != nullptr;
    }
    gWatchdogSlideKnown = true;

    const OSMetaClass *meta = findMetaClass("IOWatchdog");
    if (!meta) {
        const OSReturn loadRc =
            OSKextLoadKextWithIdentifier("com.apple.driver.AppleARMWatchdogTimer");
        meta = findMetaClass("IOWatchdog");
        if (!meta) {
            printf("TB710FU Watchdog: metaclass IOWatchdog unavailable (kext load=0x%x)\n",
                   static_cast<unsigned int>(loadRc));
            return false;
        }
    }

    const uintptr_t actual = reinterpret_cast<uintptr_t>(meta);
    const uintptr_t slide = actual - kIOWatchdogMetaClassVA;
    if ((slide & 0x3fffULL) != 0) {
        printf("TB710FU Watchdog: implausible kernel slide 0x%lx\n",
               static_cast<unsigned long>(slide));
        return false;
    }

    gWatchdogSlide = slide;
    gWatchdogMeta = meta;
    return true;
}

template <typename Fn>
Fn rebaseFn(uintptr_t va)
{
    void *address = reinterpret_cast<void *>(va + gWatchdogSlide);
    return reinterpret_cast<Fn>(ptrauth_sign_unauthenticated(
        address, ptrauth_key_function_pointer, 0));
}

bool adoptWatchdogVtable(IOService *service)
{
    void *live = ptrauth_strip(*reinterpret_cast<void **>(service),
                               ptrauth_key_cxx_vtable_pointer);
    if (!live || (reinterpret_cast<uintptr_t>(live) >> 48) < 0x8000u) {
        printf("TB710FU Watchdog: live vtable pointer unusable\n");
        return false;
    }

    for (unsigned i = 0u; i < kWatchdogVtableSlots; ++i) {
        const uint64_t entry = static_cast<const uint64_t *>(live)[i];
        const void *raw = ptrauth_strip(
            reinterpret_cast<const void *>(static_cast<uintptr_t>(entry)),
            ptrauth_key_function_pointer);
        if (!entry || (reinterpret_cast<uintptr_t>(raw) >> 48) < 0x8000u) {
            printf("TB710FU Watchdog: vtable slot %u invalid\n", i);
            return false;
        }
        gWatchdogVtable[i] = static_cast<uint64_t>(reinterpret_cast<uintptr_t>(
            ptrauth_sign_unauthenticated(
                const_cast<void *>(raw),
                ptrauth_key_function_pointer,
                ptrauth_blend_discriminator(&gWatchdogVtable[i],
                                            kWatchdogVtableDiversity[i]))));
    }

    const struct {
        unsigned slot;
        void (*fn)(void *);
    } hooks[3] = {
        {kSlotEnableWatchdog,  &watchdogEnableHook},
        {kSlotDisableWatchdog, &watchdogDisableHook},
        {kSlotExtendWatchdog,  &watchdogExtendHook},
    };
    for (unsigned k = 0u; k < 3u; ++k) {
        const unsigned s = hooks[k].slot;
        void *raw = ptrauth_strip(reinterpret_cast<void *>(hooks[k].fn),
                                  ptrauth_key_function_pointer);
        gWatchdogVtable[s] = static_cast<uint64_t>(reinterpret_cast<uintptr_t>(
            ptrauth_sign_unauthenticated(
                raw,
                ptrauth_key_function_pointer,
                ptrauth_blend_discriminator(&gWatchdogVtable[s],
                                            kWatchdogVtableDiversity[s]))));
    }

    *reinterpret_cast<void **>(service) = ptrauth_sign_unauthenticated(
        static_cast<void *>(gWatchdogVtable),
        ptrauth_key_cxx_vtable_pointer,
        ptrauth_blend_discriminator(static_cast<void *>(service),
                                    kWatchdogMetaClassBaseDiversity));
    return true;
}

} // namespace

extern "C" void tb710fu_watchdog_start(void)
{
    uint32_t expected = 0u;
    if (!__atomic_compare_exchange_n(&gWatchdogStarted, &expected, 1u, false,
                                     __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        return;
    }

    unsigned int mode = 0u;
    if (!PE_parse_boot_argn("tb710fu-gh-wdt", &mode, sizeof(mode)) || mode != 1u) {
        return;
    }

    spinLock();
    gController.init(&gunyahSmcCall, nullptr);
    tb520fu::watchdog::StatusSnapshot snap{};
    const int32_t probeErr = gController.probe(&snap);
    spinUnlock();
    if (probeErr != 0) {
        printf("TB710FU Watchdog: Gunyah status probe failed hret=%lld err=%d\n",
               static_cast<long long>(snap.hret), probeErr);
        return;
    }

    if (!resolveSlide()) {
        return;
    }

    void *const *global = reinterpret_cast<void *const *>(kIOWatchdogGlobalVA + gWatchdogSlide);
    if (*global) {
        printf("TB710FU Watchdog: IOWatchdog already running\n");
        return;
    }

    const unsigned int classSize = gWatchdogMeta->getClassSize();
    if (classSize < 128u || classSize > 4096u) {
        printf("TB710FU Watchdog: implausible IOWatchdog size %u\n", classSize);
        return;
    }

    OSDictionary *matching = IOService::serviceMatching("IOResources");
    IOService *resources = matching
        ? IOService::waitForMatchingService(matching, 5000000000ULL)
        : nullptr;
    if (matching) {
        matching->release();
    }
    if (!resources) {
        printf("TB710FU Watchdog: no IOResources\n");
        return;
    }

    NewFn allocate = rebaseFn<NewFn>(kIOWatchdogNewVA);
    CtorFn construct = rebaseFn<CtorFn>(kIOWatchdogC2VA);
    StartFn start = rebaseFn<StartFn>(kIOWatchdogStartVA);

    void *storage = allocate(classSize);
    if (!storage) {
        printf("TB710FU Watchdog: allocation failed\n");
        resources->release();
        return;
    }

    construct(storage, gWatchdogMeta);
    IOService *service = reinterpret_cast<IOService *>(storage);
    if (!adoptWatchdogVtable(service) || !service->init() || !service->attach(resources)) {
        printf("TB710FU Watchdog: init/attach failed\n");
        service->release();
        resources->release();
        return;
    }

    gWatchdogService = service;
    if (!start(storage, resources, 0u, 0u)) {
        printf("TB710FU Watchdog: IOWatchdog::start failed\n");
        spinLock();
        (void)gController.disable();
        spinUnlock();
        gWatchdogService = nullptr;
        service->detach(resources);
        service->release();
        resources->release();
        return;
    }

    // Do NOT spoof IOPMUPrimary here; native IOWatchdog::newUserClient checks remain intact.
    service->registerService();
    __atomic_store_n(&gWatchdogActive, 1u, __ATOMIC_RELEASE);
    resources->release();
    printf("TB710FU Watchdog: Gunyah backend registered (boot_armed=%d expired=%d)\n",
           snap.ctl_enabled ? 1 : 0, snap.expired ? 1 : 0);
}

extern "C" void tb710fu_watchdog_standby_prepare(void)
{
    if (__atomic_load_n(&gWatchdogActive, __ATOMIC_ACQUIRE) == 0u) {
        return;
    }
    spinLock();
    (void)gController.suspend();
    spinUnlock();
}

extern "C" void tb710fu_watchdog_standby_restore(void)
{
    if (__atomic_load_n(&gWatchdogActive, __ATOMIC_ACQUIRE) == 0u) {
        return;
    }
    const auto health = readWatchdogHealth(gWatchdogService);
    spinLock();
    (void)gController.resume(health);
    spinUnlock();
}

extern "C" void tb710fu_watchdog_shutdown(void)
{
    if (__atomic_load_n(&gWatchdogActive, __ATOMIC_ACQUIRE) == 0u) {
        return;
    }
    spinLock();
    (void)gController.shutdown();
    spinUnlock();
}

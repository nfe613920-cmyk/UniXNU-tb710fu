// SPDX-License-Identifier: BSD-2-Clause-Patent
// Portable C++17 Gunyah virtual watchdog controller for TB520FU (lapis, SM8650).
// No libc, no IOKit, no global constructors, no heap allocations.
#pragma once

#include <stdint.h>

namespace tb520fu::watchdog {

inline constexpr uint64_t kSmcControl = 0x86000005u;
inline constexpr uint64_t kSmcStatus  = 0x86000006u;
inline constexpr uint64_t kSmcReset   = 0x86000007u;
inline constexpr uint64_t kSmcSetTime = 0x86000008u;

inline constexpr uint64_t kCtrlDisable = 2u;
inline constexpr uint64_t kCtrlEnable  = 3u;

inline constexpr uint64_t kTimeNoChange = 0xffffu;

inline constexpr uint32_t kFactoryPetMs       = 9360u;
inline constexpr uint32_t kFactoryBarkMs      = 11000u;
inline constexpr uint32_t kFactoryBiteMs      = 14000u;
inline constexpr uint32_t kFactoryBiteDeltaMs = 3000u;
inline constexpr uint32_t kMaxTimeoutMs       = 65534u;

inline constexpr int32_t kErrIo        = -5;
inline constexpr int32_t kErrNoMem     = -12;
inline constexpr int32_t kErrAcces     = -13;
inline constexpr int32_t kErrBusy      = -16;
inline constexpr int32_t kErrNoDev     = -19;
inline constexpr int32_t kErrInval     = -22;
inline constexpr int32_t kErrOpNotSupp = -95;
inline constexpr int32_t kErrShutdown  = -108;
inline constexpr int32_t kErrTimedOut  = -110;

constexpr int32_t hretToErrno(int64_t hret) noexcept
{
    if (hret == 0) {
        return 0;
    }
    if (hret == -1 || hret == -2) {
        return kErrOpNotSupp;
    }
    if (hret == 10) {
        return kErrNoMem;
    }
    if (hret == 30 || (hret >= 50 && hret <= 54)) {
        return kErrAcces;
    }
    if (hret == 31 || hret == 32) {
        return kErrBusy;
    }
    if (hret == 40 || hret == 41 || hret == 60 || hret == 61) {
        return kErrIo;
    }
    return kErrInval;
}

struct SmcResult {
    int64_t a0;
    uint64_t a1;
    uint64_t a2;
    uint64_t a3;
};

using SmcCallFn = SmcResult (*)(uint64_t x0, uint64_t x1, uint64_t x2, uint64_t x3, void *ctx);

enum class State : uint8_t {
    kUninitialized = 0,
    kUnavailable,
    kDisarmed,
    kArmed,
    kSuspended,
    kUserspaceTimedOut,
    kShutdown,
};

struct StatusSnapshot {
    int32_t err;
    int64_t hret;
    bool ctl_enabled;
    bool expired;
    uint64_t time_since_pet;
};

struct UserspaceHealth {
    bool monitoring_enabled;
    bool defanged;
    bool suspended;
    bool checkin_received;
    uint64_t now;
    uint64_t deadline;
};

constexpr bool isUserspaceHealthy(const UserspaceHealth &h) noexcept
{
    return !h.monitoring_enabled || h.defanged || h.suspended || h.now <= h.deadline;
}

struct GunyahWatchdogController {
    SmcCallFn smc_fn;
    void *smc_ctx;
    uint32_t bark_ms;
    uint32_t bite_ms;
    State state;
    bool resume_rearm;
    bool boot_armed;
    bool boot_expired;
    uint64_t boot_time_since_pet;
    uint64_t refused_extend_count;

    void init(SmcCallFn fn, void *ctx,
              uint32_t bark = kFactoryBarkMs,
              uint32_t bite = kFactoryBiteMs) noexcept
    {
        smc_fn = fn;
        smc_ctx = ctx;
        bark_ms = bark;
        bite_ms = bite;
        state = fn ? State::kDisarmed : State::kUnavailable;
        resume_rearm = false;
        boot_armed = false;
        boot_expired = false;
        boot_time_since_pet = 0;
        refused_extend_count = 0;
    }

    int32_t callControl(uint64_t ctrl) noexcept
    {
        if (!smc_fn) {
            return kErrNoDev;
        }
        const SmcResult r = smc_fn(kSmcControl, ctrl, 0, 0, smc_ctx);
        return hretToErrno(r.a0);
    }

    int32_t callReset() noexcept
    {
        if (!smc_fn) {
            return kErrNoDev;
        }
        const SmcResult r = smc_fn(kSmcReset, 0, 0, 0, smc_ctx);
        return hretToErrno(r.a0);
    }

    int32_t callSetBark(uint32_t ms) noexcept
    {
        if (!smc_fn) {
            return kErrNoDev;
        }
        const SmcResult r = smc_fn(kSmcSetTime, ms, kTimeNoChange, 0, smc_ctx);
        return hretToErrno(r.a0);
    }

    int32_t callSetBite(uint32_t ms) noexcept
    {
        if (!smc_fn) {
            return kErrNoDev;
        }
        const SmcResult r = smc_fn(kSmcSetTime, kTimeNoChange, ms, 0, smc_ctx);
        return hretToErrno(r.a0);
    }

    int32_t probe(StatusSnapshot *out) noexcept
    {
        StatusSnapshot snap{};
        if (!smc_fn) {
            snap.err = kErrNoDev;
            state = State::kUnavailable;
            if (out) {
                *out = snap;
            }
            return kErrNoDev;
        }
        const SmcResult r = smc_fn(kSmcStatus, 0, 0, 0, smc_ctx);
        const int32_t err = hretToErrno(r.a0);
        snap.err = err;
        snap.hret = r.a0;
        snap.ctl_enabled = (r.a1 & 1u) != 0u;
        snap.expired = (r.a1 & (1u << 31)) != 0u;
        snap.time_since_pet = r.a2;
        if (out) {
            *out = snap;
        }
        if (err != 0) {
            state = State::kUnavailable;
            return err;
        }
        boot_armed = snap.ctl_enabled;
        boot_expired = snap.expired;
        boot_time_since_pet = snap.time_since_pet;
        state = State::kDisarmed;
        return 0;
    }

    int32_t armSequence(uint32_t bark, uint32_t bite) noexcept
    {
        int32_t err = callSetBark(bark);
        if (err != 0) {
            return err;
        }
        err = callSetBite(bite);
        if (err != 0) {
            return err;
        }
        err = callControl(kCtrlEnable);
        if (err != 0) {
            return err;
        }
        err = callReset();
        if (err != 0) {
            (void)callControl(kCtrlDisable);
            state = State::kDisarmed;
            return err;
        }
        state = State::kArmed;
        return 0;
    }

    int32_t enable() noexcept
    {
        if (state == State::kUninitialized || state == State::kUnavailable) {
            return kErrNoDev;
        }
        if (state == State::kShutdown) {
            return kErrShutdown;
        }
        if (state == State::kUserspaceTimedOut) {
            return kErrTimedOut;
        }
        if (state == State::kArmed) {
            return 0;
        }
        if (bark_ms == 0 || bark_ms >= bite_ms || bite_ms > kMaxTimeoutMs) {
            return kErrInval;
        }
        return armSequence(bark_ms, bite_ms);
    }

    int32_t disable() noexcept
    {
        if (state != State::kArmed) {
            return 0;
        }
        const int32_t err = callControl(kCtrlDisable);
        if (err != 0) {
            return err;
        }
        state = State::kDisarmed;
        return 0;
    }

    int32_t extend(const UserspaceHealth &health) noexcept
    {
        if (state == State::kUserspaceTimedOut) {
            return kErrTimedOut;
        }
        if (state == State::kShutdown) {
            return kErrShutdown;
        }
        if (state != State::kArmed) {
            return kErrInval;
        }
        if (!isUserspaceHealthy(health)) {
            state = State::kUserspaceTimedOut;
            ++refused_extend_count;
            return kErrTimedOut;
        }
        return callReset();
    }

    int32_t suspend() noexcept
    {
        if (state == State::kArmed) {
            const int32_t rst = callReset();
            (void)rst;
            const int32_t dis = callControl(kCtrlDisable);
            if (dis != 0) {
                return dis;
            }
            resume_rearm = true;
            state = State::kSuspended;
            return 0;
        }
        if (state == State::kDisarmed) {
            resume_rearm = false;
            state = State::kSuspended;
            return 0;
        }
        resume_rearm = false;
        return 0;
    }

    int32_t resume(const UserspaceHealth &health) noexcept
    {
        if (state != State::kSuspended) {
            return 0;
        }
        if (!resume_rearm) {
            state = State::kDisarmed;
            return 0;
        }
        if (!isUserspaceHealthy(health)) {
            resume_rearm = false;
            state = State::kUserspaceTimedOut;
            return kErrTimedOut;
        }
        if (bark_ms == 0 || bark_ms >= bite_ms || bite_ms > kMaxTimeoutMs) {
            resume_rearm = false;
            state = State::kDisarmed;
            return kErrInval;
        }
        const int32_t err = armSequence(bark_ms, bite_ms);
        if (err != 0) {
            resume_rearm = false;
            return err;
        }
        resume_rearm = false;
        return 0;
    }

    int32_t shutdown() noexcept
    {
        int32_t err = 0;
        if (state == State::kArmed) {
            err = callControl(kCtrlDisable);
        }
        resume_rearm = false;
        state = State::kShutdown;
        return err;
    }

    int32_t panic(uint32_t panic_timeout_s) noexcept
    {
        if (state != State::kArmed) {
            return 0;
        }
        if (panic_timeout_s == 0) {
            const int32_t err = callControl(kCtrlDisable);
            if (err == 0) {
                state = State::kDisarmed;
            }
            return err;
        }
        uint64_t ms = static_cast<uint64_t>(panic_timeout_s) * 1000u + 10000u;
        if (ms > kMaxTimeoutMs) {
            ms = kMaxTimeoutMs;
        }
        const uint32_t ms32 = static_cast<uint32_t>(ms);
        int32_t err = callReset();
        if (err != 0) {
            return err;
        }
        err = callSetBark(ms32);
        if (err != 0) {
            return err;
        }
        return callSetBite(ms32);
    }
};

} // namespace tb520fu::watchdog

// Host C++17 ASan/UBSan unit tests for GunyahWatchdogCore.h.
#include "GunyahWatchdogCore.h"

#include <cassert>
#include <cstdio>
#include <vector>

namespace {

using namespace tb520fu::watchdog;

struct SmcCallRecord {
    uint64_t x0;
    uint64_t x1;
    uint64_t x2;
    uint64_t x3;
};

struct MockSmc {
    std::vector<SmcCallRecord> calls;
    int64_t next_hret = 0;
    uint64_t next_a1 = 0;
    uint64_t next_a2 = 0;
    int64_t reset_hret = 0;
    int fail_reset_on_call = -1;
    int call_count = 0;
};

SmcResult mockSmcFn(uint64_t x0, uint64_t x1, uint64_t x2, uint64_t x3, void *ctx)
{
    auto *m = static_cast<MockSmc *>(ctx);
    m->calls.push_back({x0, x1, x2, x3});
    ++m->call_count;

    SmcResult res{};
    res.a1 = m->next_a1;
    res.a2 = m->next_a2;
    if (x0 == kSmcReset) {
        if (m->fail_reset_on_call == m->call_count) {
            res.a0 = m->reset_hret;
            return res;
        }
        res.a0 = m->reset_hret;
        return res;
    }
    res.a0 = m->next_hret;
    return res;
}

UserspaceHealth healthy()
{
    return UserspaceHealth{true, false, false, true, 1000, 5000};
}

UserspaceHealth timedOut()
{
    return UserspaceHealth{true, false, false, false, 6000, 5000};
}

void testHretMapping()
{
    assert(hretToErrno(0) == 0);
    assert(hretToErrno(-1) == -95);
    assert(hretToErrno(-2) == -95);
    assert(hretToErrno(10) == -12);
    assert(hretToErrno(30) == -13);
    assert(hretToErrno(50) == -13);
    assert(hretToErrno(51) == -13);
    assert(hretToErrno(52) == -13);
    assert(hretToErrno(53) == -13);
    assert(hretToErrno(54) == -13);
    assert(hretToErrno(31) == -16);
    assert(hretToErrno(32) == -16);
    assert(hretToErrno(40) == -5);
    assert(hretToErrno(41) == -5);
    assert(hretToErrno(60) == -5);
    assert(hretToErrno(61) == -5);
    assert(hretToErrno(999) == -22);
}

void testProbeFailureFallback()
{
    MockSmc mock{};
    GunyahWatchdogController ctrl{};
    ctrl.init(&mockSmcFn, &mock);

    mock.next_hret = -1;
    StatusSnapshot snap{};
    assert(ctrl.probe(&snap) == -95);
    assert(ctrl.state == State::kUnavailable);
    const size_t calls_after_probe = mock.calls.size();
    assert(ctrl.enable() == kErrNoDev);
    assert(mock.calls.size() == calls_after_probe);

    mock.calls.clear();
    ctrl.init(&mockSmcFn, &mock);
    mock.next_hret = 30;
    assert(ctrl.probe(&snap) == -13);
    assert(ctrl.state == State::kUnavailable);
    assert(ctrl.enable() == kErrNoDev);
    assert(mock.calls.size() == 1);
}

void testBootOwnershipObservation()
{
    MockSmc mock{};
    GunyahWatchdogController ctrl{};
    ctrl.init(&mockSmcFn, &mock);

    mock.next_hret = 0;
    mock.next_a1 = 1u | (1u << 31);
    mock.next_a2 = 4321u;
    StatusSnapshot snap{};
    assert(ctrl.probe(&snap) == 0);
    assert(snap.ctl_enabled);
    assert(snap.expired);
    assert(snap.time_since_pet == 4321u);
    assert(ctrl.boot_armed);
    assert(ctrl.boot_expired);
    assert(ctrl.boot_time_since_pet == 4321u);
    assert(ctrl.state == State::kDisarmed);
    assert(mock.calls.size() == 1);
    assert(mock.calls[0].x0 == kSmcStatus);
}

void testEnableDisableRollbackAndValidation()
{
    MockSmc mock{};
    GunyahWatchdogController ctrl{};
    ctrl.init(&mockSmcFn, &mock, 0, kFactoryBiteMs);
    assert(ctrl.enable() == kErrInval);

    ctrl.init(&mockSmcFn, &mock, 14000, 14000);
    assert(ctrl.enable() == kErrInval);

    ctrl.init(&mockSmcFn, &mock, 1000, 0xffffu);
    assert(ctrl.enable() == kErrInval);

    ctrl.init(&mockSmcFn, &mock);
    mock.next_hret = 0;
    assert(ctrl.enable() == 0);
    assert(ctrl.state == State::kArmed);
    assert(mock.calls.size() == 4);
    assert(mock.calls[0].x0 == kSmcSetTime && mock.calls[0].x1 == 11000 && mock.calls[0].x2 == kTimeNoChange);
    assert(mock.calls[1].x0 == kSmcSetTime && mock.calls[1].x1 == kTimeNoChange && mock.calls[1].x2 == 14000);
    assert(mock.calls[2].x0 == kSmcControl && mock.calls[2].x1 == kCtrlEnable);
    assert(mock.calls[3].x0 == kSmcReset);

    // Duplicate enable emits no SMC.
    assert(ctrl.enable() == 0);
    assert(mock.calls.size() == 4);

    // Disable emits single disable SMC; duplicate disable emits none.
    assert(ctrl.disable() == 0);
    assert(ctrl.state == State::kDisarmed);
    assert(mock.calls.size() == 5);
    assert(mock.calls[4].x0 == kSmcControl && mock.calls[4].x1 == kCtrlDisable);
    assert(ctrl.disable() == 0);
    assert(mock.calls.size() == 5);

    // Reset failure triggers rollback disable and stays kDisarmed.
    mock.calls.clear();
    mock.reset_hret = 40;
    assert(ctrl.enable() == kErrIo);
    assert(ctrl.state == State::kDisarmed);
    assert(mock.calls.size() == 5);
    assert(mock.calls[4].x0 == kSmcControl && mock.calls[4].x1 == kCtrlDisable);
}

void testUserspaceHealthAndRefusal()
{
    MockSmc mock{};
    GunyahWatchdogController ctrl{};
    ctrl.init(&mockSmcFn, &mock);
    assert(ctrl.enable() == 0);
    mock.calls.clear();

    assert(ctrl.extend(healthy()) == 0);
    assert(mock.calls.size() == 1);
    assert(mock.calls[0].x0 == kSmcReset);

    mock.calls.clear();
    assert(ctrl.extend(timedOut()) == kErrTimedOut);
    assert(ctrl.state == State::kUserspaceTimedOut);
    assert(ctrl.refused_extend_count == 1);
    assert(mock.calls.empty());
    assert(ctrl.extend(healthy()) == kErrTimedOut);
    assert(mock.calls.empty());
}

void testStandbySuspendResume()
{
    MockSmc mock{};
    GunyahWatchdogController ctrl{};
    ctrl.init(&mockSmcFn, &mock);

    // Unarmed suspend emits zero SMC.
    assert(ctrl.suspend() == 0);
    assert(ctrl.state == State::kSuspended);
    assert(!ctrl.resume_rearm);
    assert(mock.calls.empty());
    assert(ctrl.resume(healthy()) == 0);
    assert(ctrl.state == State::kDisarmed);

    // Armed suspend: reset -> disable, resume: set_bark -> set_bite -> enable -> reset.
    assert(ctrl.enable() == 0);
    mock.calls.clear();
    assert(ctrl.suspend() == 0);
    assert(ctrl.state == State::kSuspended);
    assert(ctrl.resume_rearm);
    assert(mock.calls.size() == 2);
    assert(mock.calls[0].x0 == kSmcReset);
    assert(mock.calls[1].x0 == kSmcControl && mock.calls[1].x1 == kCtrlDisable);

    mock.calls.clear();
    assert(ctrl.resume(healthy()) == 0);
    assert(ctrl.state == State::kArmed);
    assert(mock.calls.size() == 4);

    // Timed-out resume refuses rearm.
    mock.calls.clear();
    assert(ctrl.suspend() == 0);
    mock.calls.clear();
    assert(ctrl.resume(timedOut()) == kErrTimedOut);
    assert(ctrl.state == State::kUserspaceTimedOut);
    assert(mock.calls.empty());

    // Resume reset failure rolls back disable.
    ctrl.init(&mockSmcFn, &mock);
    assert(ctrl.enable() == 0);
    assert(ctrl.suspend() == 0);
    mock.calls.clear();
    mock.reset_hret = -1;
    assert(ctrl.resume(healthy()) == kErrOpNotSupp);
    assert(ctrl.state == State::kDisarmed);
    assert(mock.calls.size() == 5);
    assert(mock.calls[4].x0 == kSmcControl && mock.calls[4].x1 == kCtrlDisable);
}

void testShutdown()
{
    MockSmc mock{};
    GunyahWatchdogController ctrl{};
    ctrl.init(&mockSmcFn, &mock);
    assert(ctrl.enable() == 0);
    mock.calls.clear();

    assert(ctrl.shutdown() == 0);
    assert(ctrl.state == State::kShutdown);
    assert(mock.calls.size() == 1);
    assert(mock.calls[0].x0 == kSmcControl && mock.calls[0].x1 == kCtrlDisable);
    assert(ctrl.enable() == kErrShutdown);
    assert(ctrl.extend(healthy()) == kErrShutdown);
}

void testPanic()
{
    MockSmc mock{};
    GunyahWatchdogController ctrl{};
    ctrl.init(&mockSmcFn, &mock);
    assert(ctrl.enable() == 0);
    mock.calls.clear();

    assert(ctrl.panic(5) == 0);
    assert(mock.calls.size() == 3);
    assert(mock.calls[0].x0 == kSmcReset);
    assert(mock.calls[1].x0 == kSmcSetTime && mock.calls[1].x1 == 15000u && mock.calls[1].x2 == kTimeNoChange);
    assert(mock.calls[2].x0 == kSmcSetTime && mock.calls[2].x1 == kTimeNoChange && mock.calls[2].x2 == 15000u);

    mock.calls.clear();
    assert(ctrl.panic(100) == 0);
    assert(mock.calls[1].x1 == kMaxTimeoutMs);
    assert(mock.calls[2].x2 == kMaxTimeoutMs);

    mock.calls.clear();
    assert(ctrl.panic(0) == 0);
    assert(ctrl.state == State::kDisarmed);
    assert(mock.calls.size() == 1);
    assert(mock.calls[0].x0 == kSmcControl && mock.calls[0].x1 == kCtrlDisable);
}

} // namespace

int main()
{
    testHretMapping();
    testProbeFailureFallback();
    testBootOwnershipObservation();
    testEnableDisableRollbackAndValidation();
    testUserspaceHealthAndRefusal();
    testStandbySuspendResume();
    testShutdown();
    testPanic();

    std::printf("PASS: tb520fu Gunyah watchdog state machine, error fallback, timeout refusal, standby, shutdown, and panic\n");
    return 0;
}

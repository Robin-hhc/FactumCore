#include <stdbool.h>
#include <stdint.h>

#define TX_RETRY_LIMIT_V1 3u
#define TX_RETRY_LIMIT_V2 4u
#define TX_BACKOFF_MS 10u
#define QUEUE_CAPACITY_V1 64u
#define PEER_BUSY_ACK_MS_V1 80u
#define QUEUE_PAUSE_HIGH_V2 64u
#define QUEUE_RESUME_LOW_V2 32u
#define CAL_MIN_C (-20)
#define CAL_MAX_C 85
#define DIAG_WINDOW_MS 1000u
#define DIAG_BURST 2u

enum frame_kind { FRAME_DATA, FRAME_CONTROL };
enum tx_owner { OWNER_CALLER, OWNER_TRANSPORT };
enum recovery_state { RECOVERY_IDLE, RECOVERY_WAIT, RECOVERY_RUNNING };
enum recovery_event { RECOVERY_STARTED, RECOVERY_SUCCEEDED, RECOVERY_TIMED_OUT };

struct tx_buffer { enum tx_owner owner; };
struct queue_gate { bool paused; };
struct recovery { enum recovery_state state; uint32_t started_ms; };
struct recovery_stats { uint32_t started, succeeded, timed_out; };
struct diag_window { uint32_t started_ms, emitted; };

bool retry_allowed(unsigned profile, enum frame_kind kind, unsigned completed_retries,
                   bool retryable_error, bool cancelled)
{
    if (kind != FRAME_DATA || cancelled || !retryable_error) return false;
    unsigned limit = profile >= 2u ? TX_RETRY_LIMIT_V2 : TX_RETRY_LIMIT_V1;
    return completed_retries < limit;
}

uint32_t retry_backoff_ms(void)
{
    return TX_BACKOFF_MS;
}

bool admit_v1(unsigned used_slots)
{
    return used_slots < QUEUE_CAPACITY_V1;
}

int peer_busy_v1(bool busy, uint32_t elapsed_ms)
{
    if (!busy) return 0;
    return elapsed_ms >= PEER_BUSY_ACK_MS_V1 ? -1 : 1;
}

bool queue_gate_v2(struct queue_gate *gate, unsigned used_slots, enum frame_kind kind)
{
    if (kind == FRAME_CONTROL) return true;
    if (used_slots >= QUEUE_PAUSE_HIGH_V2) gate->paused = true;
    else if (used_slots <= QUEUE_RESUME_LOW_V2) gate->paused = false;
    return !gate->paused;
}

void queue_on_drain_v2(struct queue_gate *gate, unsigned used_slots)
{
    if (used_slots <= QUEUE_RESUME_LOW_V2) gate->paused = false;
}

void recovery_start_v2(struct recovery *r, uint32_t now_ms)
{
    r->state = RECOVERY_WAIT;
    r->started_ms = now_ms;
}

bool recovery_step_v2(struct recovery *r, uint32_t now_ms)
{
    if (r->state != RECOVERY_WAIT || now_ms - r->started_ms < TX_BACKOFF_MS) return false;
    r->state = RECOVERY_RUNNING;
    return true;
}

void recovery_record_v2(struct recovery_stats *stats, enum recovery_event event)
{
    if (event == RECOVERY_STARTED) stats->started++;
    else if (event == RECOVERY_SUCCEEDED) stats->succeeded++;
    else if (event == RECOVERY_TIMED_OUT) stats->timed_out++;
}

struct recovery_stats recovery_snapshot_v2(const struct recovery_stats *stats)
{
    return *stats;
}

void recover_and_record_v1(struct recovery *r, struct recovery_stats *stats, bool succeeded)
{
    r->state = RECOVERY_RUNNING;
    recovery_record_v2(stats, RECOVERY_STARTED);
    recovery_record_v2(stats, succeeded ? RECOVERY_SUCCEEDED : RECOVERY_TIMED_OUT);
}

bool force_reset_v1(unsigned profile)
{
    return profile == 1u;
}

bool tx_buffer_claim_v2(struct tx_buffer *buffer)
{
    if (!buffer || buffer->owner != OWNER_CALLER) return false;
    buffer->owner = OWNER_TRANSPORT;
    return true;
}

void tx_buffer_complete_v2(struct tx_buffer *buffer, bool final_completion)
{
    if (buffer && final_completion) buffer->owner = OWNER_CALLER;
}

bool calibration_allowed(int temp_c)
{
    return temp_c >= CAL_MIN_C && temp_c <= CAL_MAX_C;
}

bool diag_emit(struct diag_window *window, uint32_t now_ms)
{
    if (now_ms - window->started_ms >= DIAG_WINDOW_MS) {
        window->started_ms = now_ms;
        window->emitted = 0u;
    }
    if (window->emitted >= DIAG_BURST) return false;
    window->emitted++;
    return true;
}

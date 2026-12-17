#ifndef A10_CHOICE_H
#define A10_CHOICE_H
#include <linux/types.h>
#define CHOICE_U64(X) X(ts_ns) X(selection_id) X(decision_id) X(slice_decision_id) X(decision_received_ns) X(decision_age_ns) X(effective_slice_ns) X(remaining_ns) X(timer_ns) X(requested_slice_ns) X(reference_slice_ns) X(reference_effective_slice_ns) X(reference_remaining_ns) X(reference_id) X(wait_cpu_ns) X(wait_io_ns)
#define CHOICE_I32(X) X(cpu) X(prev_tid) X(selected_tid) X(selected_queue) X(running_tid) X(running_queue) X(runnable_cpu) X(runnable_io) X(waiting_cpu) X(waiting_io) X(fresh_slice) X(decision_used) X(origin) X(slice_origin) X(reason) X(reference_queue) X(reference_selected_tid) X(reference_fresh_slice) X(reference_reason) X(reference_valid) X(changed_queue) X(changed_slice) X(switched) X(queue_from_decision) X(slice_from_decision) X(first_use)
struct choice_ctx {__u64 common;
#define U64(name) __u64 name;
CHOICE_U64(U64)
#undef U64
#define I32(name) __s32 name;
CHOICE_I32(I32)
#undef I32
};
struct choice_event {__u64 seq;struct choice_ctx data;};
_Static_assert(sizeof(struct choice_ctx)==240,"choice tracepoint ARM32 layout");
_Static_assert(__builtin_offsetof(struct choice_ctx,cpu)==136,"choice32 field offset");
_Static_assert(sizeof(struct choice_event)==248,"choice perf ABI");
#endif

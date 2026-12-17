#ifndef A10_TELEMETRY_H
#define A10_TELEMETRY_H
#include <linux/types.h>
struct a10_event { __u64 seq, ts_ns, wait_ns; __u32 kind, cpu, prev_tid, next_tid; __s32 prev_state; __u32 reserved; };
_Static_assert(sizeof(struct a10_event)==48,"event ABI size");
_Static_assert(__builtin_offsetof(struct a10_event,prev_state)==40,"event ABI prev_state");
#endif

#include <linux/bpf.h>
#include <bpf/bpf_helpers.h>
#include "telemetry.h"
struct { __uint(type,BPF_MAP_TYPE_PERF_EVENT_ARRAY); __uint(key_size,4); __uint(value_size,4); __uint(max_entries,2); } events SEC(".maps");
struct { __uint(type,BPF_MAP_TYPE_HASH); __uint(max_entries,32); __type(key,__u32); __type(value,__u64); } pending SEC(".maps");
struct { __uint(type,BPF_MAP_TYPE_HASH); __uint(max_entries,32); __type(key,__u32); __type(value,__u32); } watched SEC(".maps");
struct { __uint(type,BPF_MAP_TYPE_ARRAY); __uint(max_entries,2); __type(key,__u32); __type(value,__u32); } settings SEC(".maps");
struct { __uint(type,BPF_MAP_TYPE_PERCPU_ARRAY); __uint(max_entries,1); __type(key,__u32); __type(value,__u64); } sequence SEC(".maps");
struct { __uint(type,BPF_MAP_TYPE_PERCPU_ARRAY); __uint(max_entries,1); __type(key,__u32); __type(value,__u64); } output_failures SEC(".maps");
/* ARM32 tracefs offsets, not BPF compiler native-long layout. */
struct switch_ctx { __u64 common; char prev_comm[16]; __s32 prev_pid,prev_prio,prev_state; char next_comm[16]; __s32 next_pid,next_prio; };
struct wake_ctx { __u64 common; char comm[16]; __s32 pid,prio,target_cpu; };
_Static_assert(__builtin_offsetof(struct switch_ctx,next_pid)==52,"ARM32 sched_switch ABI");
_Static_assert(__builtin_offsetof(struct wake_ctx,pid)==24,"ARM32 sched_wakeup ABI");
static __always_inline void emit(void *ctx,struct a10_event *e) {
 __u32 zero=0; __u64 *s=bpf_map_lookup_elem(&sequence,&zero);
 if(s){*s+=1;e->seq=*s;}
 if(bpf_perf_event_output(ctx,&events,BPF_F_CURRENT_CPU,e,sizeof(*e))){__u64 *n=bpf_map_lookup_elem(&output_failures,&zero);if(n)*n+=1;}
}
SEC("tracepoint/sched/sched_wakeup") int on_wakeup(struct wake_ctx *ctx) {
 __u32 tid=ctx->pid; __u32 *role=bpf_map_lookup_elem(&watched,&tid);
 if(!role)return 0; __u64 now=bpf_ktime_get_ns();
 bpf_map_update_elem(&pending,&tid,&now,BPF_NOEXIST); return 0;
}
SEC("tracepoint/sched/sched_switch") int on_switch(struct switch_ctx *ctx) {
 __u32 one=1,cpu=bpf_get_smp_processor_id(); __u32 *target=bpf_map_lookup_elem(&settings,&one);
 if(!target||*target!=cpu)return 0;
 struct a10_event e={};e.kind=1;e.cpu=cpu;e.ts_ns=bpf_ktime_get_ns();e.prev_tid=ctx->prev_pid;e.next_tid=ctx->next_pid;e.prev_state=ctx->prev_state;emit(ctx,&e);
 __u32 tid=ctx->next_pid;__u64 *start=bpf_map_lookup_elem(&pending,&tid);
 if(start){e.wait_ns=e.ts_ns-*start;e.kind=2;bpf_map_delete_elem(&pending,&tid);emit(ctx,&e);}return 0;
}
char LICENSE[] SEC("license")="GPL";
#include "choice.h"
struct {__uint(type,BPF_MAP_TYPE_PERF_EVENT_ARRAY);__uint(key_size,4);__uint(value_size,4);__uint(max_entries,2);} choice_events SEC(".maps");
struct {__uint(type,BPF_MAP_TYPE_PERCPU_ARRAY);__uint(max_entries,1);__type(key,__u32);__type(value,__u64);} choice_seq SEC(".maps");
struct {__uint(type,BPF_MAP_TYPE_PERCPU_ARRAY);__uint(max_entries,1);__type(key,__u32);__type(value,__u64);} choice_failures SEC(".maps");
SEC("tracepoint/adaptive/scheduler_choice") int on_choice(struct choice_ctx *ctx){
 __u32 one=1,zero=0,cpu=bpf_get_smp_processor_id();__u32 *target=bpf_map_lookup_elem(&settings,&one);if(!target||cpu!=*target)return 0;
 volatile struct choice_event event={};
#define COPY_FIELD(name) event.data.name=ctx->name;
CHOICE_U64(COPY_FIELD)
CHOICE_I32(COPY_FIELD)
#undef COPY_FIELD
__u64 *s=bpf_map_lookup_elem(&choice_seq,&zero);if(s){*s+=1;event.seq=*s;}
 if(bpf_perf_event_output(ctx,&choice_events,BPF_F_CURRENT_CPU,(void*)&event,sizeof(event))){__u64 *n=bpf_map_lookup_elem(&choice_failures,&zero);if(n)*n+=1;}return 0;
}

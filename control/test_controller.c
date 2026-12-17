#define main controller_program_main
#include "controller.c"
#undef main
#include <assert.h>
int main(void){
 struct json j;uint64_t u;double d;int b;
 assert(!jparse(&j,"{\"generation\":\"18446744073709551615\",\"stale\":false,\"cpus\":[{\"q_cpu\":9}],\"q_cpu\":3}"));
 assert(!ju64(&j,"generation",&u)&&u==UINT64_MAX);
 assert(!jbool(&j,"stale",&b)&&b==0);
 assert(!jdouble(&j,"q_cpu",&d)&&d==3);
 assert(jparse(&j,"{\"stale\":true,}"));
 assert(jparse(&j,"{\"generation\":1} trailing"));
 assert(!jparse(&j,"{\"x\":null,\"n\":-1,\"bool\":\"not false\"}"));
 assert(jdouble(&j,"x",&d));assert(ju64(&j,"n",&u));assert(jbool(&j,"bool",&b));
 struct stats s={0};
 assert(!parse_stats("{\"ts_ns\":\"3000000000\",\"elapsed_ns\":\"1000000000\",\"workload_ts_ns\":\"2900000000\",\"workload_elapsed_ns\":\"900000000\",\"compute_units\":20,\"udp_wait_count\":5,\"udp_wait_p99_ns\":1500,\"window_valid\":true}",&s));
 assert(stats_enclosed(&s,3100000000ULL,1900000000ULL));
 assert(!stats_enclosed(&s,3100000000ULL,2100000000ULL));
 s.workload_elapsed=1100000000ULL;assert(!stats_enclosed(&s,3100000000ULL,1900000000ULL));s.workload_elapsed=900000000ULL;
 s.workload_ts=3200000000ULL;assert(!stats_fresh(&s,3100000000ULL));s.workload_ts=2900000000ULL;
 assert(!stats_fresh(&s,2900000000ULL));
 assert(!stats_fresh(&s,5000000000ULL));
 s.valid=0;assert(!stats_fresh(&s,3100000000ULL));s.valid=1;s.elapsed=4000000000ULL;assert(!stats_fresh(&s,3100000000ULL));
 assert(!parse_stats("{\"ts_ns\":\"3000000000\",\"elapsed_ns\":\"1000000000\",\"workload_ts_ns\":\"2900000000\",\"workload_elapsed_ns\":\"900000000\",\"compute_units\":20,\"udp_wait_count\":0,\"udp_wait_p99_ns\":null,\"window_valid\":true}",&s));
 assert(!stats_fresh(&s,3100000000ULL));
 assert(parse_stats("{\"ts_ns\":3,\"elapsed_ns\":1,\"workload_ts_ns\":\"2900000000\",\"workload_elapsed_ns\":\"900000000\",\"compute_units\":20,\"udp_wait_count\":5,\"udp_wait_p99_ns\":null,\"window_valid\":true}",&s));
 struct state k;
 assert(!parse_state("{\"generation\":123,\"wakeups\":0,\"q_cpu\":2,\"q_io\":1,\"wait_cpu_ns\":200,\"wait_io_ns\":10,\"slice_ns\":1000000,\"preferred_queue\":1,\"stale\":true,\"overrides\":5}",&k));
 assert(k.generation==123&&k.preferred==1&&k.stale&&k.overrides==5);
 assert(parse_state("{\"generation\":123,\"wakeups\":0,\"q_cpu\":-2,\"q_io\":1,\"wait_cpu_ns\":200,\"wait_io_ns\":10,\"slice_ns\":1000000,\"preferred_queue\":1,\"stale\":true}",&k));
 uint32_t seed=42,again=42;int order[NA],other[NA],counts[NA]={0};
 for(int round=0;round<20;round++){shuffle(order,&seed);shuffle(other,&again);int seen=0;for(int a=0;a<NA;a++){assert(order[a]==other[a]);seen|=1<<order[a];counts[order[a]]++;}assert(seen==(1<<NA)-1);}
 for(int a=0;a<NA;a++)assert(counts[a]==20);
 assert(!valid_run_id("x\"bad"));assert(valid_run_id("run-001_abc"));
 puts("controller unit checks passed: exact u64, JSON, loss/stale/mixed windows, balanced calibration");return 0;
}

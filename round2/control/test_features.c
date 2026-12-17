#include <assert.h>
#include <stdio.h>
#include "features.h"
int main(void){
 const char*zero="{\"ts_ns\":\"3000000000\",\"elapsed_ns\":\"1000000000\",\"workload_ts_ns\":\"2900000000\",\"workload_elapsed_ns\":\"1000000000\",\"compute_units_per_s\":40000,\"udp_wait_count\":0,\"udp_wait_p99_ns\":null,\"window_valid\":true,\"udp_packets_per_s\":4000,\"timing_sample_count\":100,\"udp_process_cpu_p99_ns\":20000,\"udp_process_wall_p99_ns\":30000,\"periodic_completed_delta\":100,\"periodic_misses_delta\":5,\"periodic_response_p99_ns\":1000000,\"memory_bytes_per_s\":268435456,\"memory_bytes_delta\":268435456}";
 assert(!strcmp(a10_objective_name(2),"udp_processing_wall_p99"));
 struct a10_stats stats;assert(!a10_parse_stats(zero,&stats));assert(!stats.n&&isnan(stats.p99)&&stats.timing_n==100);assert(a10_stats_fresh(&stats,3100000000ULL));assert(a10_objective(&stats)==2);assert(!a10_stats_fresh(&stats,6000000000ULL));
 struct a10_state s;assert(!a10_parse_state("{\"generation\":\"18446744073709551615\",\"wakeups\":1000,\"q_cpu\":2,\"q_io\":1,\"wait_cpu_ns\":1000000,\"wait_io_ns\":20000,\"preferred_queue\":1,\"slice_ns\":1000000,\"stale\":false,\"origin\":4,\"snapshot_ns\":3100000000}",&s));assert(s.generation==UINT64_MAX&&s.origin==4);
 struct a10_history h={0};a10_update_history(&h,&stats);assert(h.count==1&&h.pps==4000);a10_update_history(&h,&stats);assert(h.count==1);stats.ts+=1000000000;stats.n=100;stats.p99=10000;stats.pps=200;a10_update_history(&h,&stats);assert(h.count==2&&h.pps==2100);assert(a10_objective(&stats)==0);
 double x[V2_NF];a10_features(x,&s,&stats,&h,4100000000ULL,4000000000ULL,900,3);assert(x[0]==1&&x[1]==.25&&x[2]==.25&&x[7]==1&&x[8]==.25);assert(x[18]==1&&x[19]==1&&x[20]==1&&x[21]==1);assert(x[5]==.2);for(int j=0;j<V2_NF;j++)assert(isfinite(x[j]));
 stats.n=0;stats.timing_n=0;assert(a10_objective(&stats)==3);stats.periodic_n=0;assert(a10_objective(&stats)==1);stats.valid=0;assert(!a10_stats_fresh(&stats,4100000000ULL));
 struct a10_model fake={0};double c0[V2_NF]={.96},c1[V2_NF]={1.0},lat0[V2_NF]={.1},lat1[V2_NF]={.2};fake.heads[0][1]=(struct a10_head){.present=1,.linear=c0};fake.heads[1][1]=(struct a10_head){.present=1,.linear=c1};fake.heads[0][0]=(struct a10_head){.present=1,.linear=lat0};fake.heads[1][0]=(struct a10_head){.present=1,.linear=lat1};
 struct a10_choice chosen=a10_choose(&fake,x,0,.95);assert(chosen.action==0&&chosen.feasible);chosen=a10_choose(&fake,x,0,1.01);assert(chosen.action==1&&!chosen.feasible);chosen=a10_choose(&fake,x,2,.95);assert(chosen.action==1&&chosen.feasible&&!chosen.objective_available);
 puts("v2features:zero-wake masked,legacy prefix,EWMAtimestamp,objectives,missingheads andfeasibility PASS");return 0;
}

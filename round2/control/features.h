#ifndef A10_V2_FEATURES_H
#define A10_V2_FEATURES_H
#include "json.h"
#include "inference.h"
#define A10_NS 1000000000ULL
#define A10_MAX_AGE 1500000000ULL
struct a10_state {uint64_t generation,wakes,overrides,slice,received,snapshot;double q0,q1,w0,w1;int preferred,stale,origin;};
struct a10_stats {uint64_t ts,elapsed,workload_ts,workload_elapsed,n,timing_n,periodic_n,periodic_misses,memory_delta;double compute_rate,p99,pps,process_cpu,process_wall,periodic_response,memory_rate;int valid;};
struct a10_history {uint64_t ts;double pps,p99;unsigned count;};
static double a10_clamp(double x,double max){return x<0?0:x>max?max:x;}
static int a10_parse_state(const char*b,struct a10_state*s){
 struct json j;double p;uint64_t origin=0;memset(s,0,sizeof(*s));
 if(jparse(&j,b)||ju64(&j,"generation",&s->generation)||ju64(&j,"wakeups",&s->wakes)||jdouble(&j,"q_cpu",&s->q0)||jdouble(&j,"q_io",&s->q1)||jdouble(&j,"wait_cpu_ns",&s->w0)||jdouble(&j,"wait_io_ns",&s->w1)||ju64(&j,"slice_ns",&s->slice)||jdouble(&j,"preferred_queue",&p)||jbool(&j,"stale",&s->stale))return -1;
 s->preferred=(int)p;if(p!=s->preferred||s->preferred<0||s->preferred>1||s->q0<0||s->q1<0||s->w0<0||s->w1<0)return -1;
 (void)ju64(&j,"overrides",&s->overrides);(void)ju64(&j,"origin",&origin);s->origin=origin;
 (void)ju64(&j,"received_ns",&s->received);(void)ju64(&j,"snapshot_ns",&s->snapshot);return 0;
}
static int a10_parse_stats(const char*b,struct a10_stats*s){
 struct json j;memset(s,0,sizeof(*s));s->p99=s->process_cpu=s->process_wall=s->periodic_response=NAN;
 if(jparse(&j,b)||ju64(&j,"ts_ns",&s->ts)||ju64(&j,"elapsed_ns",&s->elapsed)||ju64(&j,"workload_ts_ns",&s->workload_ts)||ju64(&j,"workload_elapsed_ns",&s->workload_elapsed)||jdouble(&j,"compute_units_per_s",&s->compute_rate)||ju64(&j,"udp_wait_count",&s->n)||jbool(&j,"window_valid",&s->valid))return -1;
 if(!s->elapsed||!s->workload_elapsed||s->compute_rate<0)return -1;
 if(s->n&&(jdouble(&j,"udp_wait_p99_ns",&s->p99)||s->p99<0))return -1;
 (void)jdouble(&j,"udp_packets_per_s",&s->pps);(void)ju64(&j,"timing_sample_count",&s->timing_n);
 if(s->timing_n){if(jdouble(&j,"udp_process_cpu_p99_ns",&s->process_cpu)||jdouble(&j,"udp_process_wall_p99_ns",&s->process_wall)||s->process_cpu<0||s->process_wall<0)return -1;}
 (void)ju64(&j,"periodic_completed_delta",&s->periodic_n);(void)ju64(&j,"periodic_misses_delta",&s->periodic_misses);
 if(s->periodic_n)(void)jdouble(&j,"periodic_response_p99_ns",&s->periodic_response);
 (void)jdouble(&j,"memory_bytes_per_s",&s->memory_rate);(void)ju64(&j,"memory_bytes_delta",&s->memory_delta);
 return s->pps<0||s->memory_rate<0||s->periodic_misses>s->periodic_n?-1:0;
}
static int a10_stats_fresh(const struct a10_stats*s,uint64_t now){return s->valid&&s->ts<=now&&now-s->ts<=A10_MAX_AGE&&s->elapsed<=s->ts&&s->workload_ts<=now&&now-s->workload_ts<=A10_MAX_AGE&&s->workload_elapsed<=s->workload_ts;}
static void a10_update_history(struct a10_history*h,const struct a10_stats*s){
 if(h->ts==s->ts)return;h->pps=h->count?.5*h->pps+.5*s->pps:s->pps;
 if(s->n)h->p99=h->count?.5*h->p99+.5*s->p99:s->p99;
 h->ts=s->ts;h->count++;
}
static void a10_features(double x[V2_NF],const struct a10_state*s,const struct a10_stats*t,const struct a10_history*h,uint64_t now,uint64_t prev_ns,uint64_t prev_wakes,int prev_action){
 double rate=prev_ns&&now>prev_ns&&s->wakes>=prev_wakes?(s->wakes-prev_wakes)*1e9/(now-prev_ns):0;
 double wait=t->n?t->p99:0;
 double v[V2_NF]={1,a10_clamp(s->q0/8,4),a10_clamp(s->q1/4,4),a10_clamp(s->w0/20000000,4),a10_clamp(s->w1/20000000,4),a10_clamp(rate/5000,4),a10_clamp(wait/1000000,100),a10_prefer[prev_action],a10_slices[prev_action]/4000000.0,
 a10_clamp(t->pps/20000,4),t->timing_n?a10_clamp(t->process_cpu/1000000,100):0,t->periodic_n&&isfinite(t->periodic_response)?a10_clamp(t->periodic_response/20000000,100):0,t->periodic_n?a10_clamp((double)t->periodic_misses/t->periodic_n,1):0,a10_clamp(t->memory_rate/(256.0*1024*1024),8),a10_clamp(h->pps/20000,4),a10_clamp(h->p99/1000000,100),a10_clamp(t->compute_rate/48287.82338643334,4),t->ts&&now>=t->ts?a10_clamp((now-t->ts)/(double)A10_MAX_AGE,1):1,t->timing_n?1:0,t->periodic_n?1:0,t->memory_delta?1:0,h->count>=2?1:0};
 memcpy(x,v,sizeof(v));
}
static int a10_objective(const struct a10_stats*s){if(s->n>=20)return 0;if(s->timing_n)return 2;if(s->periodic_n)return 3;return 1;}
static const char*a10_objective_name(int h){static const char*n[V2_NH]={"udp_wake_p99","compute_throughput","udp_processing_wall_p99","periodic_miss_fraction"};return n[h];}
#endif

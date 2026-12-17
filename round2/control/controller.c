#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <signal.h>
#include <sched.h>
#include "features.h"
#include "../models/legacy_model.h"
#include "../models/model_bundle.h"
static volatile sig_atomic_t stopped;
static void stop_signal(int x){(void)x;stopped=1;}
static uint64_t now_ns(clockid_t id){struct timespec t;if(clock_gettime(id,&t)){perror("clock");exit(1);}return(uint64_t)t.tv_sec*A10_NS+t.tv_nsec;}
static int read_file(const char*p,char*b,size_t n){FILE*f=fopen(p,"r");if(!f)return-1;size_t k=fread(b,1,n-1,f);int bad=ferror(f);b[k]=0;fclose(f);return bad||!k||k==n-1?-1:0;}
static int write_control(const char*path,uint64_t gen,int a,int origin){FILE*f=fopen(path,"w");if(!f)return-1;int rc=fprintf(f,"%llu %d %llu 500 %d\n",(unsigned long long)gen,a10_prefer[a],(unsigned long long)a10_slices[a],origin);int close_rc=fclose(f);return rc<0||close_rc?-1:0;}
static int parse_uarg(const char*s,uint64_t*v){if(!*s||strspn(s,"0123456789")!=strlen(s))return-1;errno=0;char*e;*v=strtoull(s,&e,10);return errno||*e?-1:0;}
static int parse_darg(const char*s,double*v){char*e;errno=0;*v=strtod(s,&e);return errno||e==s||*e||!isfinite(*v)?-1:0;}
static const struct a10_model*model_by_name(const char*s){if(!strcmp(s,"linear"))return&a10_linear;if(!strcmp(s,"dt"))return&a10_dt;if(!strcmp(s,"gbt"))return&a10_gbt;return NULL;}
static struct a10_choice legacy_choose(const double x[V2_NF],double floor){struct a10_choice best={-1,0,1,INFINITY,0},fastest={0,0,1,0,-INFINITY};for(int a=0;a<6;a++){double l=0,t=0;for(int j=0;j<9;j++){l+=legacy_latency[a][j]*x[j];t+=legacy_throughput[a][j]*x[j];}if(t>fastest.ratio)fastest=(struct a10_choice){a,0,1,l,t};if(t>=floor&&l<best.objective)best=(struct a10_choice){a,1,1,l,t};}return best.action<0?fastest:best;}
static uint32_t explore_next(uint32_t*r){uint32_t x=*r?*r:0x6d2b79f5;x^=x<<13;x^=x>>17;x^=x<<5;return*r=x;}
static void explore_shuffle(int*order,uint32_t*r){for(int i=0;i<6;i++)order[i]=i;for(int i=5;i>0;i--){unsigned j=explore_next(r)%(i+1);int t=order[i];order[i]=order[j];order[j]=t;}}
static void print_double(double v){if(isfinite(v))printf("%.12g",v);else fputs("null",stdout);}
static void print_features(const double*x){fputc('[',stdout);for(int j=0;j<V2_NF;j++){if(j)fputc(',',stdout);print_double(x[j]);}fputc(']',stdout);}
static volatile double bench_sink;
static void benchmark_model(const char*run,const char*variant,const struct a10_model*model,double floor){const int batches=64,calls=1000;double gross=0,empty=0,x[V2_NF]={1,.5,.25,.1,.1,.2,.5,1,.25,.1,.1,.1,0,.1,.1,.5,1,0,1,1,1,1};for(int b=0;b<batches;b++){uint64_t c=now_ns(CLOCK_THREAD_CPUTIME_ID);for(int i=0;i<calls;i++){x[1]=(i%8)/8.0;struct a10_choice p=model?a10_choose(model,x,0,.95):legacy_choose(x,floor);bench_sink+=p.objective+p.ratio+p.action;}gross+=now_ns(CLOCK_THREAD_CPUTIME_ID)-c;c=now_ns(CLOCK_THREAD_CPUTIME_ID);for(int i=0;i<calls;i++){x[1]=(i%8)/8.0;bench_sink+=x[1];}empty+=now_ns(CLOCK_THREAD_CPUTIME_ID)-c;}printf("{\"v\":2,\"run_id\":\"%s\",\"source\":\"controller\",\"seq\":0,\"kind\":\"model_benchmark\",\"ts_ns\":\"%llu\",\"model\":\"%s\",\"model_hash\":\"%s\",\"inference_count\":%d,\"gross_cpu_ns_per_call\":%.12g,\"empty_loop_cpu_ns_per_call\":%.12g}\n",run,(unsigned long long)now_ns(CLOCK_MONOTONIC),variant,model?model->hash:LEGACY_MODEL_ID,batches*calls,gross/(batches*calls),empty/(batches*calls));}
int main(int argc,char**argv){
 const char*mode="fixed",*variant="legacy",*run="unspecified",*stats_path="/tmp/a10-v2/stats.json",*state_path="/sys/kernel/debug/adaptive/state",*decision_path="/sys/kernel/debug/adaptive/decision";double seconds=30,legacy_floor=0;int interval=100,cpu=0,fixed=3,error=0;uint64_t value;uint32_t seed=42;
 for(int i=1;i<argc;i++){if(i+1>=argc){fprintf(stderr,"missing value %s\n",argv[i]);return 2;}const char*k=argv[i],*v=argv[++i];if(!strcmp(k,"--mode"))mode=v;else if(!strcmp(k,"--model"))variant=v;else if(!strcmp(k,"--run-id"))run=v;else if(!strcmp(k,"--stats"))stats_path=v;else if(!strcmp(k,"--state"))state_path=v;else if(!strcmp(k,"--decision"))decision_path=v;else if(!strcmp(k,"--seconds"))error|=parse_darg(v,&seconds);else if(!strcmp(k,"--legacy-floor")||!strcmp(k,"--min-throughput"))error|=parse_darg(v,&legacy_floor);else if(!strcmp(k,"--cpu")){if(parse_uarg(v,&value)||value>=CPU_SETSIZE)error=1;else cpu=value;}else if(!strcmp(k,"--interval-ms")){if(parse_uarg(v,&value)||value<20||value>200)error=1;else interval=value;}else if(!strcmp(k,"--seed")){if(parse_uarg(v,&value)||value>UINT32_MAX)error=1;else seed=value;}else if(!strcmp(k,"--action")){if(parse_uarg(v,&value)||value>=6)error=1;else fixed=value;}else{fprintf(stderr,"unknown argument %s\n",k);return 2;}}
 if(error||seconds<=0||seconds>86400||!*run||strlen(run)>120||strspn(run,"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-.")!=strlen(run)||(strcmp(mode,"observe")&&strcmp(mode,"fixed")&&strcmp(mode,"adaptive")&&strcmp(mode,"benchmark")&&strcmp(mode,"explore"))){fprintf(stderr,"invalid arguments\n");return 2;}
 const struct a10_model*model=model_by_name(variant);int legacy=!strcmp(variant,"legacy");if(!legacy&&!model){fprintf(stderr,"invalid model variant\n");return 2;}
 if((!strcmp(mode,"adaptive")||!strcmp(mode,"benchmark"))&&((model&&!model->trained)||(legacy&&(!LEGACY_TRAINED||legacy_floor<=0)))){fprintf(stderr,"requested model not trained or legacy floor missing\n");return 2;}
 cpu_set_t mask;CPU_ZERO(&mask);CPU_SET(cpu,&mask);if(sched_setaffinity(0,sizeof(mask),&mask)){perror("affinity");return 1;}signal(SIGINT,stop_signal);signal(SIGTERM,stop_signal);setvbuf(stdout,0,_IOLBF,0);
 if(!strcmp(mode,"benchmark")){benchmark_model(run,variant,model,legacy_floor);return 0;}
 uint64_t begin=now_ns(CLOCK_MONOTONIC),last_ns=0,seq=0,generation=begin,prev_wakes=0,last_cpu=now_ns(CLOCK_THREAD_CPUTIME_ID),last_report=begin;int previous=fixed,explore_action=fixed,order[6],order_pos=6;int64_t last_explore_block=-1;uint32_t explore_rng=seed;struct a10_history history={0};
 printf("{\"v\":2,\"run_id\":\"%s\",\"source\":\"controller\",\"seq\":%llu,\"kind\":\"controller_start\",\"ts_ns\":\"%llu\",\"policy\":\"%s\",\"model\":\"%s\",\"model_hash\":\"%s\",\"feature_count\":22,\"legacy_floor\":%.12g,\"ratio_floor\":0.95,\"fixed_action\":%d,\"interval_ms\":%d,\"cpu\":%d}\n",run,(unsigned long long)seq++,(unsigned long long)begin,mode,variant,model?model->hash:LEGACY_MODEL_ID,legacy_floor,fixed,interval,cpu);
 int rc=0;while(!stopped&&now_ns(CLOCK_MONOTONIC)-begin<(uint64_t)(seconds*A10_NS)){
  char b[32768],m[16384];struct a10_state state,accepted={0};struct a10_stats stats={0};uint64_t read_start=now_ns(CLOCK_MONOTONIC);
  if(read_file(state_path,b,sizeof(b))||a10_parse_state(b,&state)){fprintf(stderr,"kernel state unavailable/invalid\n");rc=1;break;}
  uint64_t read_end=now_ns(CLOCK_MONOTONIC);int metrics=!read_file(stats_path,m,sizeof(m))&&!a10_parse_stats(m,&stats);uint64_t acquisition=now_ns(CLOCK_MONOTONIC);int fresh=metrics&&a10_stats_fresh(&stats,acquisition);
  if(fresh)a10_update_history(&history,&stats);double features[V2_NF];a10_features(features,&state,&stats,&history,acquisition,last_ns,prev_wakes,previous);
  int action=fixed,origin=0,objective=a10_objective(&stats);const char*source="fixed",*reason="none";struct a10_choice choice={fixed,0,0,NAN,NAN};uint64_t inference_cpu=0;
  if(!strcmp(mode,"explore")){
   uint64_t block=(acquisition-begin)/(3*A10_NS);
   while((uint64_t)(last_explore_block+1)<=block){if(order_pos>=6){explore_shuffle(order,&explore_rng);order_pos=0;}explore_action=order[order_pos++];last_explore_block++;}
   action=explore_action;origin=0;source="exploration";
  }
  if(!strcmp(mode,"adaptive")){
   if(!fresh||(legacy&&!stats.n)){origin=5;source="invalid_metrics_backup";reason=!fresh?"invalid_or_stale_metrics":"legacy_requires_nonempty_wake_window";}
   else{uint64_t c=now_ns(CLOCK_THREAD_CPUTIME_ID);choice=legacy?legacy_choose(features,legacy_floor):a10_choose(model,features,objective,.95);inference_cpu=now_ns(CLOCK_THREAD_CPUTIME_ID)-c;if(choice.action<0){origin=5;source="invalid_metrics_backup";reason="model_has_no_throughput_head";}else{action=choice.action;origin=legacy?1:model->origin;source="model";if(!choice.feasible)reason="no_predicted_feasible_action";else if(!choice.objective_available)reason="objective_head_unavailable";}}
  }
  uint64_t proposal=now_ns(CLOCK_MONOTONIC),ack=proposal;int accepted_ok=0;
  if(strcmp(mode,"observe")){
   if(generation<state.generation)generation=state.generation;if(generation==UINT64_MAX){rc=1;break;}generation++;
   if(write_control(decision_path,generation,action,origin)){perror("decision");rc=1;break;}
   accepted_ok=!read_file(state_path,b,sizeof(b))&&!a10_parse_state(b,&accepted)&&accepted.generation==generation&&accepted.preferred==a10_prefer[action]&&accepted.slice==a10_slices[action]&&accepted.origin==origin&&!accepted.stale;ack=now_ns(CLOCK_MONOTONIC);
  }
  uint64_t cpu_end=now_ns(CLOCK_THREAD_CPUTIME_ID),cpu_delta=cpu_end-last_cpu,wall=ack>last_report?ack-last_report:1;
  printf("{\"v\":2,\"run_id\":\"%s\",\"source\":\"controller\",\"seq\":%llu,\"kind\":\"%s\",\"ts_ns\":\"%llu\",\"policy\":\"%s\",\"model\":\"%s\",\"model_hash\":\"%s\",\"decision_source\":\"%s\",\"origin\":%d,\"fallback_reason\":\"%s\",\"objective\":\"%s\",\"action\":%d,\"preferred_queue\":%d,\"slice_ns\":%llu,\"decision_id\":\"%llu\",\"kernel_accepted\":%s,\"kernel_received_ns\":\"%llu\",\"kernel_ack_ns\":\"%llu\",\"q_cpu\":%.0f,\"q_io\":%.0f,\"model_cpu_ns\":%llu,\"controller_cpu_ns\":%llu,\"controller_interval_ns\":\"%llu\",\"metrics_valid\":%s,\"udp_wait_count\":%llu,\"timing_sample_count\":%llu,\"periodic_completed_delta\":%llu,\"feature_timestamps\":{\"kernel_read_start_ns\":\"%llu\",\"kernel_read_end_ns\":\"%llu\",\"kernel_snapshot_ns\":\"%llu\",\"stats_udp_end_ns\":\"%llu\",\"stats_workload_end_ns\":\"%llu\",\"history_end_ns\":\"%llu\",\"previous_decision_ns\":\"%llu\",\"features_available_ns\":\"%llu\"},\"predicted_objective\":",run,(unsigned long long)seq++,!strcmp(mode,"observe")?"controller_observation":"model_decision",(unsigned long long)proposal,mode,variant,model?model->hash:LEGACY_MODEL_ID,source,origin,reason,legacy?"udp_wake_p99_legacy_absolute_constraint":a10_objective_name(objective),action,a10_prefer[action],(unsigned long long)a10_slices[action],(unsigned long long)generation,accepted_ok?"true":"false",(unsigned long long)accepted.received,(unsigned long long)ack,state.q0,state.q1,(unsigned long long)inference_cpu,(unsigned long long)cpu_delta,(unsigned long long)wall,fresh?"true":"false",(unsigned long long)stats.n,(unsigned long long)stats.timing_n,(unsigned long long)stats.periodic_n,(unsigned long long)read_start,(unsigned long long)read_end,(unsigned long long)state.snapshot,(unsigned long long)stats.ts,(unsigned long long)stats.workload_ts,(unsigned long long)history.ts,(unsigned long long)last_ns,(unsigned long long)acquisition);
  print_double(choice.objective);printf(",\"ttl_ms\":500");printf(",\"objective_head\":%d",objective);printf(",\"predicted_objective_unit\":\"%s\",\"predicted_throughput_unit\":\"%s\",\"constraint_kind\":\"%s\",\"throughput_constraint_value\":%.12g,\"trained\":%s,\"active_model_feature_count\":%d",legacy?"ns":objective==0||objective==2?"ms":objective==3?"fraction":"negative_ratio",legacy?"compute_units_per_s":"ratio_to_matched_phase_EEVDF",legacy?"legacy_absolute_calibration_floor":"matched_phase_ratio_prediction",legacy?legacy_floor:.95,(legacy?LEGACY_TRAINED:model->trained)?"true":"false",legacy?9:20);printf(",\"exploration_seed\":%u,\"exploration_block_id\":%lld,\"action_hold_ns\":\"3000000000\"",seed,(long long)last_explore_block);fputs(",\"predicted_throughput\":",stdout);print_double(choice.ratio);printf(",\"predicted_feasible\":%s,\"features\":",choice.feasible?"true":"false");print_features(features);fputs("}\n",stdout);
  last_cpu=cpu_end;last_report=ack;last_ns=acquisition;prev_wakes=state.wakes;previous=action;
  if(strcmp(mode,"observe")&&!accepted_ok){fprintf(stderr,"kernel acknowledgement mismatch; stop renewal, TTL fallback remains active\n");rc=1;break;}
  uint64_t deadline=read_start+(uint64_t)interval*1000000;struct timespec t={.tv_sec=deadline/A10_NS,.tv_nsec=deadline%A10_NS};clock_nanosleep(CLOCK_MONOTONIC,TIMER_ABSTIME,&t,NULL);
 }
 return rc;
}

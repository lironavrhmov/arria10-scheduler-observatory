#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <errno.h>
#include <signal.h>
#include <sched.h>
#include "json.h"
#include "model.h"
#define NS 1000000000ULL
#define BLOCK_NS (3*NS)
#define STATS_MAX_AGE_NS (1500000000ULL)
static volatile sig_atomic_t stop;
static void halt(int s){(void)s;stop=1;}
static uint64_t ns(clockid_t c){struct timespec t;if(clock_gettime(c,&t)){perror("clock_gettime");exit(1);}return (uint64_t)t.tv_sec*NS+t.tv_nsec;}
static int readfile(const char*p,char*b,size_t n){FILE*f=fopen(p,"r");if(!f)return -1;size_t k=fread(b,1,n-1,f);int e=ferror(f);b[k]=0;fclose(f);return e||!k||k==n-1?-1:0;}
static double clamp(double x,double max){return x<0?0:x>max?max:x;}
static const int prefer[NA]={0,1,0,1,0,1};
static const uint64_t slices[NA]={250000,250000,1000000,1000000,4000000,4000000};
struct stats {uint64_t ts,elapsed,workload_ts,workload_elapsed;double units,p99;uint64_t n;int valid;};
struct state {uint64_t generation,wakes,overrides,slice;double q0,q1,w0,w1;int preferred,stale;};
struct prediction {int action,feasible;double latency,throughput;};
static int parse_state(const char*b,struct state*s){
 struct json j;double p;memset(s,0,sizeof(*s));
 if(jparse(&j,b)||ju64(&j,"generation",&s->generation)||ju64(&j,"wakeups",&s->wakes)||
    jdouble(&j,"q_cpu",&s->q0)||jdouble(&j,"q_io",&s->q1)||jdouble(&j,"wait_cpu_ns",&s->w0)||jdouble(&j,"wait_io_ns",&s->w1)||
    ju64(&j,"slice_ns",&s->slice)||jdouble(&j,"preferred_queue",&p)||jbool(&j,"stale",&s->stale))return -1;
 s->preferred=(int)p;if(p!=s->preferred||s->preferred<0||s->preferred>1||s->q0<0||s->q1<0||s->w0<0||s->w1<0)return -1;
 (void)ju64(&j,"overrides",&s->overrides);return 0;
}
static int parse_stats(const char*b,struct stats*s){
 struct json j;memset(s,0,sizeof(*s));
 if(jparse(&j,b)||ju64(&j,"ts_ns",&s->ts)||ju64(&j,"elapsed_ns",&s->elapsed)||
    ju64(&j,"workload_ts_ns",&s->workload_ts)||ju64(&j,"workload_elapsed_ns",&s->workload_elapsed)||
    jdouble(&j,"compute_units",&s->units)||ju64(&j,"udp_wait_count",&s->n)||jbool(&j,"window_valid",&s->valid))return -1;
 if(!s->elapsed||!s->workload_elapsed||s->units<0)return -1;
 if(s->n && (jdouble(&j,"udp_wait_p99_ns",&s->p99)||s->p99<0))return -1;
 return 0;
}
static int stats_fresh(const struct stats*s,uint64_t now){return s->valid&&s->n&&s->ts<=now&&now-s->ts<=STATS_MAX_AGE_NS&&s->elapsed<=s->ts&&s->workload_ts<=now&&now-s->workload_ts<=STATS_MAX_AGE_NS&&s->workload_elapsed<=s->workload_ts;}
static int stats_enclosed(const struct stats*s,uint64_t now,uint64_t begin){return stats_fresh(s,now)&&s->ts-s->elapsed>=begin&&s->workload_ts-s->workload_elapsed>=begin;}
static __attribute__((noinline)) struct prediction choose(const double x[NF],double floor){
 struct prediction best={.action=-1,.feasible=0,.latency=1e300,.throughput=0},fastest={.action=0,.feasible=0,.latency=0,.throughput=-1e300};
 for(int a=0;a<NA;a++){
  double l=0,t=0;for(int j=0;j<NF;j++){l+=model_latency[a][j]*x[j];t+=model_throughput[a][j]*x[j];}
  if(!isfinite(l)||!isfinite(t))continue;
  if(t>fastest.throughput)fastest=(struct prediction){a,0,l,t};
  if(t>=floor&&l<best.latency)best=(struct prediction){a,1,l,t};
 }
 return best.action<0?fastest:best;
}
static uint32_t rng_next(uint32_t*r){uint32_t x=*r?*r:0x6d2b79f5;x^=x<<13;x^=x>>17;x^=x<<5;return *r=x;}
static void shuffle(int a[NA],uint32_t*r){for(int i=0;i<NA;i++)a[i]=i;for(int i=NA-1;i>0;i--){unsigned j=rng_next(r)%(i+1);int t=a[i];a[i]=a[j];a[j]=t;}}
static int write_decision(const char*path,uint64_t gen,int a){FILE*f=fopen(path,"w");if(!f)return -1;int ok=fprintf(f,"%llu %d %llu 500\n",(unsigned long long)gen,prefer[a],(unsigned long long)slices[a]);int rc=fclose(f);return ok<0||rc?-1:0;}
static volatile double benchmark_sink;
static void benchmark(const char*run,double floor,uint64_t clock_min){
 const int blocks=64,calls=1000;double elapsed_sum=0,empty_sum=0;
 double x[NF]={1,.5,.25,.1,.1,.2,.5,1,.25};
 for(int b=0;b<blocks;b++){
  uint64_t c=ns(CLOCK_THREAD_CPUTIME_ID);
  for(int i=0;i<calls;i++){x[1]=(i%8)/8.0;struct prediction p=choose(x,floor);benchmark_sink+=p.latency+p.throughput+p.action;}
  elapsed_sum+=ns(CLOCK_THREAD_CPUTIME_ID)-c;
  c=ns(CLOCK_THREAD_CPUTIME_ID);
  for(int i=0;i<calls;i++){x[1]=(i%8)/8.0;benchmark_sink+=x[1];}
  empty_sum+=ns(CLOCK_THREAD_CPUTIME_ID)-c;
 }
 printf("{\"v\":1,\"run_id\":\"%s\",\"source\":\"controller\",\"seq\":0,\"kind\":\"model_benchmark\",\"ts_ns\":\"%llu\",\"model_hash\":\"%s\",\"trained\":true,\"inference_count\":%d,\"gross_cpu_ns_per_call\":%.9g,\"empty_loop_cpu_ns_per_call\":%.9g,\"clock_pair_cpu_ns_min\":%llu,\"coefficient_bytes\":%zu}\n",run,(unsigned long long)ns(CLOCK_MONOTONIC),A10_MODEL_ID,blocks*calls,elapsed_sum/(blocks*calls),empty_sum/(blocks*calls),(unsigned long long)clock_min,sizeof(model_latency)+sizeof(model_throughput));
}
static int valid_run_id(const char*s){return *s&&strlen(s)<128&&strspn(s,"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-.")==strlen(s);}
static int parse_uarg(const char*s,uint64_t*v){if(!*s||strspn(s,"0123456789")!=strlen(s))return -1;char*e;errno=0;*v=strtoull(s,&e,10);return errno||*e?-1:0;}
static int parse_darg(const char*s,double*v){char*e;errno=0;*v=strtod(s,&e);return errno||e==s||*e||!isfinite(*v)?-1:0;}
int main(int argc,char**argv){
 const char*mode="fixed",*run="unspecified",*stats_path="/tmp/adaptive-stats.json",*state_path="/sys/kernel/debug/adaptive/state",*decision_path="/sys/kernel/debug/adaptive/decision";
 double seconds=30,min_tp=0;uint64_t value;uint32_t seed=42;int interval=100,cpu=0;int argerr=0;
 for(int i=1;i<argc;i++){
  if(i+1>=argc){fprintf(stderr,"argument missing value: %s\n",argv[i]);return 2;}const char*k=argv[i],*v=argv[++i];
  if(!strcmp(k,"--mode"))mode=v;else if(!strcmp(k,"--run-id"))run=v;
  else if(!strcmp(k,"--seconds"))argerr|=parse_darg(v,&seconds);else if(!strcmp(k,"--min-throughput"))argerr|=parse_darg(v,&min_tp);
  else if(!strcmp(k,"--stats"))stats_path=v;else if(!strcmp(k,"--state"))state_path=v;else if(!strcmp(k,"--decision"))decision_path=v;
  else if(!strcmp(k,"--seed")){if(parse_uarg(v,&value)||value>UINT32_MAX)argerr=1;else seed=value;}
  else if(!strcmp(k,"--interval-ms")){if(parse_uarg(v,&value)||value>200)argerr=1;else interval=value;}
  else if(!strcmp(k,"--cpu")){if(parse_uarg(v,&value)||value>=CPU_SETSIZE)argerr=1;else cpu=value;}
  else {fprintf(stderr,"unknown argument %s\n",k);return 2;}
 }
 if(argerr||seconds<=0||seconds>86400||min_tp<0||interval<20||!valid_run_id(run)||
   (strcmp(mode,"fixed")&&strcmp(mode,"adaptive")&&strcmp(mode,"calibrate")&&strcmp(mode,"benchmark"))){fprintf(stderr,"invalid settings\n");return 2;}
 if((!strcmp(mode,"adaptive")||!strcmp(mode,"benchmark"))&&(!A10_MODEL_TRAINED||min_tp<=0)){fprintf(stderr,"adaptive requires trained board model and positive throughput floor\n");return 2;}
 cpu_set_t mask;CPU_ZERO(&mask);CPU_SET(cpu,&mask);if(sched_setaffinity(0,sizeof(mask),&mask)){perror("affinity");return 1;}
 signal(SIGINT,halt);signal(SIGTERM,halt);setvbuf(stdout,0,_IOLBF,0);
 uint64_t clock_min=UINT64_MAX;for(int i=0;i<100;i++){uint64_t c=ns(CLOCK_THREAD_CPUTIME_ID);uint64_t d=ns(CLOCK_THREAD_CPUTIME_ID)-c;if(d<clock_min)clock_min=d;}
 if(!strcmp(mode,"benchmark")){benchmark(run,min_tp,clock_min);return 0;}
 uint64_t start=ns(CLOCK_MONOTONIC),last=start,seq=0,gen=start,prev_wakes=0,epoch=UINT64_MAX,action_start=start,last_train_ts=0;
 uint64_t last_cpu=ns(CLOCK_THREAD_CPUTIME_ID);int action=3,order[NA],order_pos=NA;double prior_x[NF]={0};int have_prior=0;
 printf("{\"v\":1,\"run_id\":\"%s\",\"source\":\"controller\",\"seq\":%llu,\"kind\":\"controller_start\",\"ts_ns\":\"%llu\",\"policy\":\"%s\",\"clock_pair_cpu_ns_min\":%llu,\"model_hash\":\"%s\",\"trained\":%s,\"seed\":%u,\"interval_ms\":%d,\"calibration_block_ns\":\"%llu\",\"throughput_floor\":%.9g,\"cpu\":%d}\n",run,(unsigned long long)seq++,(unsigned long long)start,mode,(unsigned long long)clock_min,A10_MODEL_ID,A10_MODEL_TRAINED?"true":"false",seed,interval,(unsigned long long)BLOCK_NS,min_tp,cpu);
 int result=0;
 while(!stop&&ns(CLOCK_MONOTONIC)-start<(uint64_t)(seconds*NS)){
  uint64_t now=ns(CLOCK_MONOTONIC);char b[32768],m[8192];struct state s,accepted;struct stats st={0};
  if(readfile(state_path,b,sizeof(b))||parse_state(b,&s)){fprintf(stderr,"invalid kernel state: %s\n",state_path);result=1;break;}
  int metrics_ok=!readfile(stats_path,m,sizeof(m))&&!parse_stats(m,&st);
  double wake_rate=have_prior&&now>last&&s.wakes>=prev_wakes?(s.wakes-prev_wakes)*1e9/(now-last):0;
  double x[NF]={1,clamp(s.q0/8,4),clamp(s.q1/4,4),clamp(s.w0/20000000,4),clamp(s.w1/20000000,4),clamp(wake_rate/5000,4),clamp(st.p99/1000000,100),prefer[action],slices[action]/4000000.0};
  uint64_t new_epoch=(now-start)/BLOCK_NS;
  if(!strcmp(mode,"calibrate")&&new_epoch!=epoch){
   if(have_prior&&metrics_ok&&st.ts!=last_train_ts&&stats_enclosed(&st,now,action_start)){
    printf("{\"v\":1,\"run_id\":\"%s\",\"source\":\"controller\",\"seq\":%llu,\"kind\":\"training_observation\",\"ts_ns\":\"%llu\",\"origin\":\"board_calibration\",\"window_valid\":true,\"action\":%d,\"action_start_ns\":\"%llu\",\"window_end_ns\":\"%llu\",\"window_elapsed_ns\":\"%llu\",\"compute_window_end_ns\":\"%llu\",\"compute_window_elapsed_ns\":\"%llu\",\"features\":[",run,(unsigned long long)seq++,(unsigned long long)now,action,(unsigned long long)action_start,(unsigned long long)st.ts,(unsigned long long)st.elapsed,(unsigned long long)st.workload_ts,(unsigned long long)st.workload_elapsed);
    for(int j=0;j<NF;j++)printf("%s%.9g",j?",":"",prior_x[j]);
    printf("],\"latency_ns\":%.9g,\"throughput\":%.9g,\"udp_wait_count\":%llu}\n",st.p99,st.units*1e9/st.workload_elapsed,(unsigned long long)st.n);last_train_ts=st.ts;
   }
   if(order_pos>=NA){shuffle(order,&seed);order_pos=0;}action=order[order_pos++];memcpy(prior_x,x,sizeof(x));have_prior=1;epoch=new_epoch;action_start=now;
  }
  struct prediction pred={action,0,0,0};const char*reason="none";uint64_t infer_ns=0;
  if(!strcmp(mode,"adaptive")){
   if(!metrics_ok||!stats_fresh(&st,now)){action=3;reason="invalid_or_stale_metrics_fixed";}
   else {uint64_t c=ns(CLOCK_THREAD_CPUTIME_ID);pred=choose(x,min_tp);infer_ns=ns(CLOCK_THREAD_CPUTIME_ID)-c;action=pred.action;if(!pred.feasible)reason="no_predicted_feasible_action";}
  }
  if(gen<s.generation) gen=s.generation;
  if(gen==UINT64_MAX){fprintf(stderr,"generation exhausted\n");result=1;break;}gen++;
  if(write_decision(decision_path,gen,action)){perror(decision_path);result=1;break;}
  int accepted_ok=!readfile(state_path,b,sizeof(b))&&!parse_state(b,&accepted)&&accepted.generation==gen&&accepted.preferred==prefer[action]&&accepted.slice==slices[action]&&!accepted.stale;
  uint64_t end_cpu=ns(CLOCK_THREAD_CPUTIME_ID),cpu_delta=end_cpu-last_cpu,interval_ns=now>last?now-last:1;
  printf("{\"v\":1,\"run_id\":\"%s\",\"source\":\"controller\",\"seq\":%llu,\"kind\":\"model_decision\",\"ts_ns\":\"%llu\",\"policy\":\"%s\",\"decision_id\":\"%llu\",\"preferred_queue\":%d,\"slice_ns\":%llu,\"ttl_ms\":500,\"q_cpu\":%.0f,\"q_io\":%.0f,\"model_cpu_ns\":%llu,\"controller_cpu_ns\":%llu,\"controller_interval_ns\":\"%llu\",\"model_hash\":\"%s\",\"trained\":%s,\"fallback_reason\":\"%s\",\"kernel_accepted\":%s,\"kernel_generation_before\":\"%llu\",\"kernel_stale_before\":%s,\"overrides\":%llu,\"predicted_latency_ns\":%.9g,\"predicted_throughput\":%.9g,\"predicted_feasible\":%s,\"metrics_ts_ns\":\"%llu\"}\n",run,(unsigned long long)seq++,(unsigned long long)now,mode,(unsigned long long)gen,prefer[action],(unsigned long long)slices[action],s.q0,s.q1,(unsigned long long)infer_ns,(unsigned long long)cpu_delta,(unsigned long long)interval_ns,A10_MODEL_ID,A10_MODEL_TRAINED?"true":"false",reason,accepted_ok?"true":"false",(unsigned long long)s.generation,s.stale?"true":"false",(unsigned long long)s.overrides,pred.latency,pred.throughput,pred.feasible?"true":"false",(unsigned long long)st.ts);
  last=now;last_cpu=end_cpu;prev_wakes=s.wakes;have_prior=1;
  if(!accepted_ok){fprintf(stderr,"kernel decision acknowledgement mismatch; stopping renewal so kernel TTL fallback applies\n");result=1;break;}
  uint64_t deadline=now+(uint64_t)interval*1000000ULL;struct timespec target={.tv_sec=deadline/NS,.tv_nsec=deadline%NS};clock_nanosleep(CLOCK_MONOTONIC,TIMER_ABSTIME,&target,0);
 }
 return result;
}

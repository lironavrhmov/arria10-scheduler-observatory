#define _GNU_SOURCE
#include <bpf/bpf.h>
#include <bpf/libbpf.h>
#include <errno.h>
#include <inttypes.h>
#include <sched.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>
#include "telemetry.h"
#define CAPACITY 200000
static volatile sig_atomic_t stop;
static const char *run_id="unset",*policy="eevdf";
static uint64_t local_seq,last_seq[2],perf_lost,sequence_missing,overflow,waits[CAPACITY],nwait;
static uint64_t interval_start,last_total,last_workload_ts,old_lost,old_missing,old_overflow;
static int output_fd=-1;
static uint64_t now_ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
static void signal_stop(int n){(void)n;stop=1;}
static int logger(enum libbpf_print_level level,const char *fmt,va_list ap){if(level==LIBBPF_DEBUG)return 0;return vfprintf(stderr,fmt,ap);}
static void header(const char *source,const char *kind,uint64_t seq,uint64_t ts){printf("{\"v\":1,\"run_id\":\"%s\",\"source\":\"%s\",\"seq\":%"PRIu64",\"ts_ns\":\"%"PRIu64"\",\"kind\":\"%s\"",run_id,source,seq,ts,kind);if(strcmp(source,"bpf"))fputs(",\"cpu\":0",stdout);}
static void gap(const char *reason,int cpu,uint64_t count){header("collector","gap",++local_seq,now_ns());printf(",\"affected_cpu\":%d,\"reason\":\"%s\",\"count\":%"PRIu64"}\n",cpu,reason,count);}
static void receive(void *ctx,int cpu,void *data,__u32 size){(void)ctx;if(size<sizeof(struct a10_event)||size>sizeof(struct a10_event)+7){header("collector","gap",++local_seq,now_ns());printf(",\"reason\":\"bad_event_size\",\"affected_cpu\":%d,\"observed_bytes\":%u,\"expected_bytes\":%zu,\"count\":1}\n",cpu,size,sizeof(struct a10_event));overflow++;return;}struct a10_event e;memcpy(&e,data,sizeof(e));if(cpu<0||cpu>1||e.cpu!=(uint32_t)cpu){gap("bad_cpu",cpu,1);overflow++;return;}if(last_seq[cpu]&&e.seq!=last_seq[cpu]+1){uint64_t count=e.seq>last_seq[cpu]?e.seq-last_seq[cpu]-1:1;sequence_missing+=count;gap("bpf_sequence",cpu,count);}last_seq[cpu]=e.seq;
 if(e.kind==1){header("bpf","sched_switch",e.seq,e.ts_ns);printf(",\"cpu\":%d,\"prev_tid\":%u,\"next_tid\":%u,\"prev_state\":%d}\n",cpu,e.prev_tid,e.next_tid,e.prev_state);}
 else if(e.kind==2){header("bpf","udp_wait",e.seq,e.ts_ns);printf(",\"cpu\":%d,\"tid\":%u,\"wait_ns\":\"%"PRIu64"\"}\n",cpu,e.next_tid,(uint64_t)e.wait_ns);if(nwait<CAPACITY)waits[nwait++]=e.wait_ns;else overflow++;}
 else{gap("unknown_event",cpu,1);overflow++;}}
static void lost(void *ctx,int cpu,__u64 count){(void)ctx;perf_lost+=count;gap("perf_buffer_lost",cpu,count);}
static uint64_t number(const char *json,const char *key){char name[80];snprintf(name,sizeof(name),"\"%s\"",key);const char *p=strstr(json,name);if(!p)return 0;p=strchr(p,':');if(!p)return 0;for(p++;*p==' '||*p=='\"';p++);return strtoull(p,0,10);}
static int read_workload(char *json,size_t cap){FILE *f=fopen("/tmp/adaptive-workload.json","r");if(!f)return -1;size_t n=fread(json,1,cap-1,f);json[n]=0;fclose(f);return n?0:-1;}
static int compare(const void *a,const void *b){uint64_t x=*(const uint64_t*)a,y=*(const uint64_t*)b;return (x>y)-(x<y);}
static uint64_t output_errors(void){int cpus=libbpf_num_possible_cpus();if(cpus<1||cpus>64)return 0;uint64_t values[64]={0};uint32_t key=0;if(bpf_map_lookup_elem(output_fd,&key,values))return 0;uint64_t sum=0;for(int i=0;i<cpus;i++)sum+=values[i];return sum;}
static void summarize(uint64_t end){char workload[2048]={0};read_workload(workload,sizeof(workload));uint64_t total=number(workload,"compute_total"),wts=number(workload,"ts_ns"),pkts=number(workload,"udp_packets"),drops=number(workload,"udp_drops");uint64_t elapsed=end-interval_start,units=total>=last_total?total-last_total:0;int fresh=wts&&end>=wts&&end-wts<1000000000ull;uint64_t failures=output_errors(),losses=perf_lost+failures;int valid=fresh&&losses==old_lost&&sequence_missing==old_missing&&overflow==old_overflow;
 qsort(waits,nwait,sizeof(*waits),compare);char p50[40]="null",p99[40]="null";if(nwait){snprintf(p50,sizeof(p50),"%"PRIu64,waits[(nwait*50+99)/100-1]);snprintf(p99,sizeof(p99),"%"PRIu64,waits[(nwait*99+99)/100-1]);}
 char fields[2048];snprintf(fields,sizeof(fields),"\"elapsed_ns\":\"%"PRIu64"\",\"compute_units\":%"PRIu64",\"compute_units_per_s\":%.6f,\"workload_ts_ns\":\"%"PRIu64"\",\"workload_elapsed_ns\":\"%"PRIu64"\",\"udp_wait_p50_ns\":%s,\"udp_wait_p99_ns\":%s,\"udp_wait_count\":%"PRIu64",\"udp_packets\":%"PRIu64",\"udp_drops\":%"PRIu64",\"lost_events\":%"PRIu64",\"sequence_missing\":%"PRIu64",\"window_overflow\":%"PRIu64",\"window_valid\":%s",elapsed,units,wts>last_workload_ts?units*1e9/(wts-last_workload_ts):0,wts,wts>=last_workload_ts?wts-last_workload_ts:0,p50,p99,nwait,pkts,drops,losses,sequence_missing,overflow,valid?"true":"false");header("collector","sample",++local_seq,end);printf(",%s}\n",fields);FILE *f=fopen("/tmp/adaptive-stats.json.tmp","w");if(f){fprintf(f,"{\"ts_ns\":\"%"PRIu64"\",%s}\n",end,fields);if(!fclose(f))rename("/tmp/adaptive-stats.json.tmp","/tmp/adaptive-stats.json");}last_total=total;last_workload_ts=wts;interval_start=end;nwait=0;old_lost=losses;old_missing=sequence_missing;old_overflow=overflow;fflush(stdout);}
int main(int argc,char **argv){const char *object="trace.bpf.o";int cpu=1,udp_tid=0,seconds=60;for(int i=1;i<argc;i++){if(i+1<argc&&!strcmp(argv[i],"--object"))object=argv[++i];else if(i+1<argc&&!strcmp(argv[i],"--run-id"))run_id=argv[++i];else if(i+1<argc&&!strcmp(argv[i],"--policy"))policy=argv[++i];else if(i+1<argc&&!strcmp(argv[i],"--cpu"))cpu=atoi(argv[++i]);else if(i+1<argc&&!strcmp(argv[i],"--udp-tid"))udp_tid=atoi(argv[++i]);else if(i+1<argc&&!strcmp(argv[i],"--seconds"))seconds=atoi(argv[++i]);else{fprintf(stderr,"usage: %s --object OBJ --run-id ID --policy eevdf|fixed|adaptive --udp-tid TID [--seconds N]\n",argv[0]);return 2;}}
 for(const char *p=run_id;*p;p++)if(!((*p>='a'&&*p<='z')||(*p>='A'&&*p<='Z')||(*p>='0'&&*p<='9')||*p=='-'||*p=='_')){fprintf(stderr,"invalid run_id\n");return 2;}if(strcmp(policy,"eevdf")&&strcmp(policy,"fixed")&&strcmp(policy,"adaptive"))return 2;
 char workload[2048]={0};read_workload(workload,sizeof(workload));if(!udp_tid)udp_tid=number(workload,"udp_tid");if(udp_tid<=0||cpu<0||cpu>1||seconds<1){fprintf(stderr,"invalid settings or workload not ready\n");return 2;}
 cpu_set_t mask;CPU_ZERO(&mask);CPU_SET(0,&mask);if(sched_setaffinity(0,sizeof(mask),&mask)){perror("collector affinity");return 2;}
 struct rlimit limit={RLIM_INFINITY,RLIM_INFINITY};setrlimit(RLIMIT_MEMLOCK,&limit);libbpf_set_print(logger);signal(SIGINT,signal_stop);signal(SIGTERM,signal_stop);setvbuf(stdout,0,_IOFBF,65536);
 struct bpf_object *obj=bpf_object__open_file(object,0);if(libbpf_get_error(obj)){fprintf(stderr,"object open failed\n");return 2;}if(bpf_object__load(obj)){fprintf(stderr,"BPF load failed\n");return 2;}
 int settings=bpf_object__find_map_fd_by_name(obj,"settings");output_fd=bpf_object__find_map_fd_by_name(obj,"output_failures");uint32_t key=0,value=udp_tid;if(bpf_map_update_elem(settings,&key,&value,BPF_ANY))return 2;key=1;value=cpu;if(bpf_map_update_elem(settings,&key,&value,BPF_ANY))return 2;
 struct perf_buffer *buffer=perf_buffer__new(bpf_object__find_map_fd_by_name(obj,"events"),256,receive,lost,0,0);if(libbpf_get_error(buffer)){fprintf(stderr,"perf buffer create failed\n");return 2;}
 struct bpf_link *links[2]={0};int nlinks=0;struct bpf_program *program;bpf_object__for_each_program(program,obj){if(nlinks==2)return 2;links[nlinks]=bpf_program__attach(program);if(libbpf_get_error(links[nlinks])){fprintf(stderr,"attach failed\n");return 2;}nlinks++;}
 interval_start=now_ns();uint64_t deadline=interval_start+(uint64_t)seconds*1000000000;last_total=number(workload,"compute_total");last_workload_ts=number(workload,"ts_ns");header("collector","run_start",++local_seq,interval_start);printf(",\"policy\":\"%s\",\"experiment_cpu\":%d,\"udp_tid\":%d,\"window_ns\":\"1000000000\",\"measurement\":\"bpf_sched_wakeup_to_sched_switch\",\"clock\":\"CLOCK_MONOTONIC\",\"workers\":%u,\"udp_port\":9000}\n",policy,cpu,udp_tid,(unsigned)number(workload,"workers"));fflush(stdout);
 while(!stop&&now_ns()<deadline){int err=perf_buffer__poll(buffer,100);if(err<0&&err!=-EINTR){fprintf(stderr,"perf poll failed: %d\n",err);stop=1;}uint64_t now=now_ns();if(now-interval_start>=1000000000)summarize(now);}
 for(int i=0;i<nlinks;i++)bpf_link__destroy(links[i]);perf_buffer__poll(buffer,0);summarize(now_ns());header("collector","run_end",++local_seq,now_ns());printf(",\"lost_events\":%"PRIu64",\"sequence_missing\":%"PRIu64",\"window_overflow\":%"PRIu64"}\n",perf_lost+output_errors(),sequence_missing,overflow);fflush(stdout);perf_buffer__free(buffer);bpf_object__close(obj);return ferror(stdout)?2:0;}

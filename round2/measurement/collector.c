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
#include "choice.h"
#include "choice_wire.h"
#define PERF_BUFFER_PAGES 1024
#define CAPACITY 200000
static volatile sig_atomic_t stop;
static const char *run_id="unset",*policy="eevdf";
static uint64_t local_seq,last_seq[2],perf_lost,sequence_missing,overflow,waits[CAPACITY],nwait;
static uint64_t flush_checked_ns;
static unsigned flush_events;
static uint64_t interval_start,last_total,last_workload_ts,old_lost,old_missing,old_overflow;
static int output_fd=-1,choice_output_fd=-1,udp_tid_global,no_bpf,enable_choices;
static uint64_t choice_last_seq[2],choice_last_selection[2],old_user_lost,last_packets,last_drops,last_periodic,last_misses,last_memory,last_timing;
static uint64_t old_wall[32],old_cpu[32],old_periodic[32];
static uint64_t now_ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
static void flush_due(void){uint64_t now=now_ns();if(now-flush_checked_ns>=100000000){if(fflush(stdout)){stop=1;overflow++;}flush_checked_ns=now;}}
static void callback_flush(void){if((++flush_events&63)==0)flush_due();}
static void signal_stop(int n){(void)n;stop=1;}
static int logger(enum libbpf_print_level level,const char *fmt,va_list ap){if(level==LIBBPF_DEBUG)return 0;return vfprintf(stderr,fmt,ap);}
static void header(const char *source,const char *kind,uint64_t seq,uint64_t ts){printf("{\"v\":2,\"run_id\":\"%s\",\"source\":\"%s\",\"seq\":%"PRIu64",\"ts_ns\":\"%"PRIu64"\",\"kind\":\"%s\"",run_id,source,seq,ts,kind);if(strcmp(source,"bpf")&&strcmp(source,"scheduler"))fputs(",\"cpu\":0",stdout);}
static void gap(const char *reason,int cpu,uint64_t count){header("collector","gap",++local_seq,now_ns());printf(",\"affected_cpu\":%d,\"reason\":\"%s\",\"count\":%"PRIu64"}\n",cpu,reason,count);}
static void receive(void *ctx,int cpu,void *data,__u32 size){(void)ctx;callback_flush();if(size<sizeof(struct a10_event)||size>sizeof(struct a10_event)+7){header("collector","gap",++local_seq,now_ns());printf(",\"reason\":\"bad_event_size\",\"affected_cpu\":%d,\"observed_bytes\":%u,\"expected_bytes\":%zu,\"count\":1}\n",cpu,size,sizeof(struct a10_event));overflow++;return;}struct a10_event e;memcpy(&e,data,sizeof(e));if(cpu<0||cpu>1||e.cpu!=(uint32_t)cpu){gap("bad_cpu",cpu,1);overflow++;return;}if(last_seq[cpu]&&e.seq!=last_seq[cpu]+1){uint64_t count=e.seq>last_seq[cpu]?e.seq-last_seq[cpu]-1:1;sequence_missing+=count;gap("bpf_sequence",cpu,count);}last_seq[cpu]=e.seq;
 if(e.kind==1){header("bpf","sched_switch",e.seq,e.ts_ns);printf(",\"cpu\":%d,\"prev_tid\":%u,\"next_tid\":%u,\"prev_state\":%d}\n",cpu,e.prev_tid,e.next_tid,e.prev_state);}
 else if(e.kind==2){header("bpf",e.next_tid==(unsigned)udp_tid_global?"udp_wait":"task_wait",e.seq,e.ts_ns);printf(",\"cpu\":%d,\"tid\":%u,\"wait_ns\":\"%"PRIu64"\"}\n",cpu,e.next_tid,(uint64_t)e.wait_ns);if(e.next_tid==(unsigned)udp_tid_global){if(nwait<CAPACITY)waits[nwait++]=e.wait_ns;else overflow++;}}
 else{gap("unknown_event",cpu,1);overflow++;}}
static void lost(void *ctx,int cpu,__u64 count){(void)ctx;perf_lost+=count;gap("perf_buffer_lost",cpu,count);}
static uint64_t number(const char *json,const char *key){char name[80];snprintf(name,sizeof(name),"\"%s\"",key);const char *p=strstr(json,name);if(!p)return 0;p=strchr(p,':');if(!p)return 0;for(p++;*p==' '||*p=='\"';p++);return strtoull(p,0,10);}
static int read_workload(char *json,size_t cap){FILE *f=fopen("/tmp/a10-v2/workload.json","r");if(!f)return -1;size_t n=fread(json,1,cap-1,f);json[n]=0;fclose(f);return n?0:-1;}
static int compare(const void *a,const void *b){uint64_t x=*(const uint64_t*)a,y=*(const uint64_t*)b;return (x>y)-(x<y);}
static uint64_t map_output_errors(int fd){if(fd<0)return 0;int cpus=libbpf_num_possible_cpus();if(cpus<1||cpus>64)return 0;uint64_t values[64]={0};uint32_t key=0;if(bpf_map_lookup_elem(fd,&key,values))return 0;uint64_t sum=0;for(int i=0;i<cpus;i++)sum+=values[i];return sum;}

static uint64_t output_errors(void){return map_output_errors(output_fd)+map_output_errors(choice_output_fd);}
static void receive_choice(void *ctx,int cpu,void *data,__u32 size){(void)ctx;callback_flush();if(size<sizeof(struct choice_event)||size>sizeof(struct choice_event)+7){gap("choice_event_size",cpu,1);overflow++;return;}struct choice_event event;memcpy(&event,data,sizeof(event));if(cpu<0||cpu>1){overflow++;return;}if(choice_last_seq[cpu]&&event.seq!=choice_last_seq[cpu]+1){uint64_t missing=event.seq>choice_last_seq[cpu]?event.seq-choice_last_seq[cpu]-1:1;sequence_missing+=missing;gap("choice_sequence",cpu,missing);}choice_last_seq[cpu]=event.seq;if(choice_last_selection[cpu]&&event.data.selection_id!=choice_last_selection[cpu]+1){sequence_missing++;gap("kernel_selection_id",cpu,1);}choice_last_selection[cpu]=event.data.selection_id;char line[CHOICE_WIRE_CAPACITY];int n=choice_wire(line,sizeof(line),run_id,cpu,&event);if(n<0||(size_t)n>=sizeof(line)){overflow++;gap("choice_wire_overflow",cpu,1);return;}if(fwrite(line,1,n,stdout)!=(size_t)n){stop=1;overflow++;}}
static void parse_hist(const char *json,const char *name,uint64_t values[32]){char key[80];snprintf(key,sizeof(key),"\"%s\"",name);const char*p=strstr(json,key);if(!p)return;p=strchr(p,'[');if(!p)return;p++;for(int i=0;i<32;i++){char *end;values[i]=strtoull(p,&end,10);if(end==p)break;p=end;while(*p==' '||*p==',')p++;}}
static uint64_t hist_quantile(const uint64_t current[32],uint64_t previous[32],double q,uint64_t *n){uint64_t delta[32],sum=0;for(int i=0;i<32;i++){delta[i]=current[i]>=previous[i]?current[i]-previous[i]:0;sum+=delta[i];previous[i]=current[i];}*n=sum;if(!sum)return 0;uint64_t rank=(uint64_t)(sum*q);if(rank<sum*q)rank++;uint64_t count=0;for(int i=0;i<32;i++){count+=delta[i];if(count>=rank)return i==31?UINT64_MAX:((1ull<<(i+1))-1);}return 0;}
static uint64_t counter_delta(uint64_t current,uint64_t *previous){uint64_t value=current>=*previous?current-*previous:0;*previous=current;return value;}
static void summarize(uint64_t end){
 char workload[8192]={0};read_workload(workload,sizeof(workload));uint64_t total=number(workload,"compute_total"),wts=number(workload,"ts_ns"),pkts=number(workload,"udp_packets"),drops=number(workload,"udp_drops");uint64_t elapsed=end-interval_start,work_elapsed=wts>=last_workload_ts?wts-last_workload_ts:0,units=total>=last_total?total-last_total:0;
 uint64_t user_lost=number(workload,"user_event_lost");if(user_lost>old_user_lost)gap("userspace_capture_ring",1,user_lost-old_user_lost);int fresh=wts&&end>=wts&&end-wts<1000000000ull;uint64_t losses=perf_lost+output_errors();int valid=fresh&&work_elapsed&&user_lost==old_user_lost&&losses==old_lost&&sequence_missing==old_missing&&overflow==old_overflow;
 qsort(waits,nwait,sizeof(*waits),compare);char p50[40]="null",p99[40]="null";if(nwait){snprintf(p50,sizeof(p50),"%"PRIu64,waits[(nwait*50+99)/100-1]);snprintf(p99,sizeof(p99),"%"PRIu64,waits[(nwait*99+99)/100-1]);}
 uint64_t wall_hist[32]={0},cpu_hist[32]={0},periodic_hist[32]={0},wall_n,cpu_n,periodic_n;parse_hist(workload,"udp_wall_hist",wall_hist);parse_hist(workload,"udp_cpu_hist",cpu_hist);parse_hist(workload,"periodic_response_hist",periodic_hist);uint64_t wall99=hist_quantile(wall_hist,old_wall,.99,&wall_n),cpu99=hist_quantile(cpu_hist,old_cpu,.99,&cpu_n),periodic99=hist_quantile(periodic_hist,old_periodic,.99,&periodic_n);
 char wall_value[40]="null",cpu_value[40]="null",periodic_value[40]="null";if(wall_n)snprintf(wall_value,sizeof(wall_value),"%"PRIu64,wall99);if(cpu_n)snprintf(cpu_value,sizeof(cpu_value),"%"PRIu64,cpu99);if(periodic_n)snprintf(periodic_value,sizeof(periodic_value),"%"PRIu64,periodic99);
 uint64_t packet_delta=counter_delta(pkts,&last_packets),drop_delta=counter_delta(drops,&last_drops),periodic_delta=counter_delta(number(workload,"periodic_completed"),&last_periodic),miss_delta=counter_delta(number(workload,"periodic_misses"),&last_misses),memory_delta=counter_delta(number(workload,"memory_bytes"),&last_memory),sample_delta=counter_delta(number(workload,"timing_sample_count"),&last_timing);
 char fields[4096];snprintf(fields,sizeof(fields),"\"elapsed_ns\":\"%"PRIu64"\",\"workload_ts_ns\":\"%"PRIu64"\",\"workload_elapsed_ns\":\"%"PRIu64"\",\"compute_units\":%"PRIu64",\"compute_units_per_s\":%.9g,\"udp_wait_p50_ns\":%s,\"udp_wait_p99_ns\":%s,\"udp_wait_count\":%"PRIu64",\"wakeups_delta\":%"PRIu64",\"udp_packets\":%"PRIu64",\"udp_packets_delta\":%"PRIu64",\"udp_packets_per_s\":%.9g,\"udp_drops\":%"PRIu64",\"udp_drops_delta\":%"PRIu64",\"udp_socket_drops\":%"PRIu64",\"udp_process_wall_p99_ns\":%s,\"udp_process_cpu_p99_ns\":%s,\"timing_sample_count\":%"PRIu64",\"timing_sample_every\":%"PRIu64",\"timing_quantile_method\":\"log2_upper_bound\",\"periodic_completed_delta\":%"PRIu64",\"periodic_misses_delta\":%"PRIu64",\"periodic_response_p99_ns\":%s,\"memory_bytes_delta\":%"PRIu64",\"memory_bytes_per_s\":%.9g,\"lost_events\":%"PRIu64",\"sequence_missing\":%"PRIu64",\"window_overflow\":%"PRIu64",\"window_valid\":%s,\"bpf_enabled\":%s",elapsed,wts,work_elapsed,units,work_elapsed?units*1e9/work_elapsed:0,p50,p99,nwait,nwait,pkts,packet_delta,work_elapsed?packet_delta*1e9/work_elapsed:0,drops,drop_delta,number(workload,"udp_socket_drops"),wall_value,cpu_value,sample_delta,number(workload,"timing_sample_every"),periodic_delta,miss_delta,periodic_value,memory_delta,work_elapsed?memory_delta*1e9/work_elapsed:0,losses,sequence_missing,overflow,valid?"true":"false",no_bpf?"false":"true");
 header("collector","sample",++local_seq,end);printf(",%s,\"user_event_lost\":%"PRIu64"}\n",fields,user_lost);FILE*f=fopen("/tmp/a10-v2/stats.json.tmp","w");if(f){fprintf(f,"{\"v\":2,\"ts_ns\":\"%"PRIu64"\",%s}\n",end,fields);if(!fclose(f))rename("/tmp/a10-v2/stats.json.tmp","/tmp/a10-v2/stats.json");}last_total=total;last_workload_ts=wts;interval_start=end;nwait=0;old_lost=losses;old_missing=sequence_missing;old_overflow=overflow;old_user_lost=user_lost;fflush(stdout);
}
static int validate_choice_format(void){FILE*f=fopen("/sys/kernel/tracing/events/adaptive/scheduler_choice/format","r");if(!f){perror("choice format");return -1;}char line[512];int found=0,bad=0;while(fgets(line,sizeof(line),f)){
#define CHECK64(name) if(strstr(line," "#name";")){unsigned offset,size;char *p=strstr(line,"offset:");if(!p||sscanf(p,"offset:%u; size:%u;",&offset,&size)!=2||offset!=__builtin_offsetof(struct choice_ctx,name)||size!=8)bad=1;found++;}
CHOICE_U64(CHECK64)
#undef CHECK64
#define CHECK32(name) if(strstr(line," "#name";")){unsigned offset,size;char *p=strstr(line,"offset:");if(!p||sscanf(p,"offset:%u; size:%u;",&offset,&size)!=2||offset!=__builtin_offsetof(struct choice_ctx,name)||size!=4)bad=1;found++;}
CHOICE_I32(CHECK32)
#undef CHECK32
}fclose(f);if(bad||found!=42){fprintf(stderr,"scheduler_choice format mismatch: %d fields, bad=%d\n",found,bad);return -1;}return 0;}
int main(int argc,char **argv){const char*object="trace-v2.bpf.o";int cpu=1,udp_tid=0,seconds=60;for(int i=1;i<argc;i++){if(!strcmp(argv[i],"--choices"))enable_choices=1;else if(!strcmp(argv[i],"--no-bpf"))no_bpf=1;else if(i+1<argc&&!strcmp(argv[i],"--object"))object=argv[++i];else if(i+1<argc&&!strcmp(argv[i],"--run-id"))run_id=argv[++i];else if(i+1<argc&&!strcmp(argv[i],"--policy"))policy=argv[++i];else if(i+1<argc&&!strcmp(argv[i],"--cpu"))cpu=atoi(argv[++i]);else if(i+1<argc&&!strcmp(argv[i],"--udp-tid"))udp_tid=atoi(argv[++i]);else if(i+1<argc&&!strcmp(argv[i],"--seconds"))seconds=atoi(argv[++i]);else{fprintf(stderr,"unknown or incomplete option %s\n",argv[i]);return 2;}}
 if(strspn(run_id,"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")!=strlen(run_id)||cpu!=1||seconds<1||(no_bpf&&enable_choices))return 2;
 char workload[8192]={0};read_workload(workload,sizeof(workload));if(!udp_tid)udp_tid=number(workload,"udp_tid");if(udp_tid<=0){fprintf(stderr,"workload registry not ready\n");return 2;}udp_tid_global=udp_tid;
 cpu_set_t mask;CPU_ZERO(&mask);CPU_SET(0,&mask);if(sched_setaffinity(0,sizeof(mask),&mask)){perror("collector affinity");return 2;}struct rlimit limit={RLIM_INFINITY,RLIM_INFINITY};setrlimit(RLIMIT_MEMLOCK,&limit);libbpf_set_print(logger);signal(SIGINT,signal_stop);signal(SIGTERM,signal_stop);setvbuf(stdout,0,_IOFBF,65536);
 struct bpf_object *obj=0;struct perf_buffer*buffer=0,*choice_buffer=0;struct bpf_link*links[3]={0};int nlinks=0;
 if(!no_bpf){if(enable_choices&&validate_choice_format())return 2;obj=bpf_object__open_file(object,0);if(libbpf_get_error(obj)){fprintf(stderr,"object open failed\n");return 2;}struct bpf_program *program;bpf_object__for_each_program(program,obj){if(!strcmp(bpf_program__name(program),"on_choice")&&!enable_choices)bpf_program__set_autoload(program,false);}if(bpf_object__load(obj)){fprintf(stderr,"BPF load failed\n");return 2;}
 int settings=bpf_object__find_map_fd_by_name(obj,"settings");output_fd=bpf_object__find_map_fd_by_name(obj,"output_failures");choice_output_fd=enable_choices?bpf_object__find_map_fd_by_name(obj,"choice_failures"):-1;uint32_t key=0,value=udp_tid;bpf_map_update_elem(settings,&key,&value,BPF_ANY);key=1;value=cpu;if(bpf_map_update_elem(settings,&key,&value,BPF_ANY))return 2;
 int watched=bpf_object__find_map_fd_by_name(obj,"watched");const char*p=workload;int registered=0;while((p=strstr(p,"\"tid\""))){p=strchr(p,':');if(!p)break;key=strtoul(++p,0,10);value=1;if(key&&bpf_map_update_elem(watched,&key,&value,BPF_ANY)==0)registered++;}if(registered<3){fprintf(stderr,"incomplete watched registry: %d\n",registered);return 2;}
 buffer=perf_buffer__new(bpf_object__find_map_fd_by_name(obj,"events"),PERF_BUFFER_PAGES,receive,lost,0,0);if(libbpf_get_error(buffer)){fprintf(stderr,"perf buffer failed\n");return 2;}if(enable_choices){choice_buffer=perf_buffer__new(bpf_object__find_map_fd_by_name(obj,"choice_events"),PERF_BUFFER_PAGES,receive_choice,lost,0,0);if(libbpf_get_error(choice_buffer))return 2;}
 bpf_object__for_each_program(program,obj){if(!bpf_program__autoload(program))continue;if(nlinks>=3)return 2;links[nlinks]=bpf_program__attach(program);if(libbpf_get_error(links[nlinks])){fprintf(stderr,"BPF attach failed %s\n",bpf_program__name(program));return 2;}nlinks++;}}
 interval_start=now_ns();uint64_t deadline=interval_start+(uint64_t)seconds*1000000000;last_total=number(workload,"compute_total");last_workload_ts=number(workload,"ts_ns");last_packets=number(workload,"udp_packets");last_drops=number(workload,"udp_drops");last_memory=number(workload,"memory_bytes");last_periodic=number(workload,"periodic_completed");last_misses=number(workload,"periodic_misses");last_timing=number(workload,"timing_sample_count");parse_hist(workload,"udp_wall_hist",old_wall);parse_hist(workload,"udp_cpu_hist",old_cpu);parse_hist(workload,"periodic_response_hist",old_periodic);
 header("collector","run_start",++local_seq,interval_start);printf(",\"policy\":\"%s\",\"experiment_cpu\":1,\"udp_tid\":%d,\"bpf_enabled\":%s,\"choices_enabled\":%s,\"measurement\":\"bpf_sched_wakeup_to_sched_switch\",\"clock\":\"CLOCK_MONOTONIC\",\"perf_buffer_pages_per_cpu_map\":%d,\"choice_formatter\":\"base64_le248_v1\"}\n",policy,udp_tid,no_bpf?"false":"true",enable_choices?"true":"false",PERF_BUFFER_PAGES);fflush(stdout);
 flush_checked_ns=now_ns();while(!stop&&now_ns()<deadline){if(no_bpf)usleep(100000);else{int e=perf_buffer__poll(buffer,enable_choices?20:100);if(e<0&&e!=-EINTR){gap("perf_poll_error",0,1);break;}if(choice_buffer){e=perf_buffer__poll(choice_buffer,0);if(e<0&&e!=-EINTR){gap("choice_poll_error",0,1);break;}}}uint64_t now=now_ns();if(now-interval_start>=1000000000)summarize(now);flush_due();}
 for(int i=0;i<nlinks;i++)bpf_link__destroy(links[i]);if(buffer)perf_buffer__poll(buffer,0);if(choice_buffer)perf_buffer__poll(choice_buffer,0);summarize(now_ns());header("collector","run_end",++local_seq,now_ns());printf(",\"lost_events\":%"PRIu64",\"sequence_missing\":%"PRIu64",\"window_overflow\":%"PRIu64"}\n",perf_lost+output_errors(),sequence_missing,overflow);fflush(stdout);if(buffer)perf_buffer__free(buffer);if(choice_buffer)perf_buffer__free(choice_buffer);if(obj)bpf_object__close(obj);return ferror(stdout)?2:0;
}

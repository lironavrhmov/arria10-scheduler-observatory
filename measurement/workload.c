#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <inttypes.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>
#define MAX_WORKERS 8
static volatile sig_atomic_t stop;
static atomic_int go,ready;
static atomic_uint counts[MAX_WORKERS],packets,drops;
static int tids[MAX_WORKERS],udp_tid,workers=2,cpu=1,port=9000,seconds=60,enroll,sockfd;
static const char *start_file;
static uint64_t started_ns;
static uint64_t now_ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
static void signal_stop(int s){(void)s;stop=1;}
static void pin(int c){cpu_set_t set;CPU_ZERO(&set);CPU_SET(c,&set);int err=pthread_setaffinity_np(pthread_self(),sizeof(set),&set);if(err){errno=err;perror("affinity");exit(2);}}
static void register_thread(int tid,int q){if(!enroll)return;FILE *f=fopen("/sys/kernel/debug/adaptive/enroll","w");if(!f){perror("enroll open");exit(2);}int err=fprintf(f,"%d %d\n",tid,q)<0;if(fclose(f)||err){perror("enroll write");exit(2);}}
static void wait_go(void){atomic_fetch_add(&ready,1);while(!atomic_load(&go)&&!stop){struct timespec t={0,1000000};nanosleep(&t,0);}}
static void *compute(void *arg){int n=(int)(intptr_t)arg;pin(cpu);tids[n]=syscall(SYS_gettid);register_thread(tids[n],0);wait_go();uint32_t x=0x9e3779b9u+n;while(!stop){for(unsigned i=0;i<4096;i++){x^=x<<13;x^=x>>17;x^=x<<5;asm volatile("" : "+r"(x));}atomic_fetch_add_explicit(&counts[n],1,memory_order_relaxed);}return (void *)(uintptr_t)x;}
static void *receive_udp(void *arg){(void)arg;pin(cpu);udp_tid=syscall(SYS_gettid);register_thread(udp_tid,1);wait_go();unsigned char buf[2048];uint32_t last=0;int have_last=0;while(!stop){ssize_t n=recv(sockfd,buf,sizeof(buf),0);if(n<0){if(errno==EAGAIN||errno==EINTR)continue;perror("recv");stop=1;break;}if(n>=4){uint32_t seq;memcpy(&seq,buf,4);seq=ntohl(seq);if(have_last&&seq>last+1)atomic_fetch_add(&drops,seq-last-1);last=seq;have_last=1;}atomic_fetch_add_explicit(&packets,1,memory_order_relaxed);}return 0;}
static void status(void){FILE *f=fopen("/tmp/adaptive-workload.json.tmp","w");if(!f){perror("status");exit(2);}uint64_t total=0;for(int i=0;i<workers;i++)total+=atomic_load(&counts[i]);fprintf(f,"{\"ts_ns\":\"%"PRIu64"\",\"start_ns\":\"%"PRIu64"\",\"compute_total\":%"PRIu64",\"udp_packets\":%u,\"udp_drops\":%u,\"udp_tid\":%d,\"cpu\":%d,\"workers\":%d,\"running\":%s,\"cpu_tids\":[",now_ns(),started_ns,total,atomic_load(&packets),atomic_load(&drops),udp_tid,cpu,workers,(atomic_load(&go)&&!stop)?"true":"false");for(int i=0;i<workers;i++)fprintf(f,"%s%d",i?",":"",tids[i]);fputs("]}\n",f);if(fclose(f)||rename("/tmp/adaptive-workload.json.tmp","/tmp/adaptive-workload.json")){perror("status rename");exit(2);}}
int main(int argc,char **argv){for(int i=1;i<argc;i++){if(!strcmp(argv[i],"--enroll"))enroll=1;else if(i+1<argc&&!strcmp(argv[i],"--cpu"))cpu=atoi(argv[++i]);else if(i+1<argc&&!strcmp(argv[i],"--workers"))workers=atoi(argv[++i]);else if(i+1<argc&&!strcmp(argv[i],"--port"))port=atoi(argv[++i]);else if(i+1<argc&&!strcmp(argv[i],"--seconds"))seconds=atoi(argv[++i]);else if(i+1<argc&&!strcmp(argv[i],"--start-file"))start_file=argv[++i];else{fprintf(stderr,"usage: %s [--enroll] [--cpu 1] [--workers 2] [--port 9000] [--seconds 60] [--start-file PATH]\n",argv[0]);return 2;}}if(workers<1||workers>MAX_WORKERS||seconds<1||cpu<0||cpu>=CPU_SETSIZE)return 2;pin(0);signal(SIGINT,signal_stop);signal(SIGTERM,signal_stop);sockfd=socket(AF_INET,SOCK_DGRAM,0);if(sockfd<0){perror("socket");return 2;}int size=4*1024*1024;setsockopt(sockfd,SOL_SOCKET,SO_RCVBUF,&size,sizeof(size));struct timeval timeout={0,100000};setsockopt(sockfd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof(timeout));struct sockaddr_in addr={.sin_family=AF_INET,.sin_port=htons(port),.sin_addr.s_addr=htonl(INADDR_ANY)};if(bind(sockfd,(void *)&addr,sizeof(addr))){perror("bind");return 2;}pthread_t thread[MAX_WORKERS],udp;for(int i=0;i<workers;i++)if(pthread_create(&thread[i],0,compute,(void *)(intptr_t)i))return 2;if(pthread_create(&udp,0,receive_udp,0))return 2;while(atomic_load(&ready)<workers+1&&!stop)usleep(1000);status();while(start_file&&access(start_file,F_OK)&&!stop)usleep(1000);started_ns=now_ns();atomic_store(&go,1);uint64_t end=started_ns+(uint64_t)seconds*1000000000;while(!stop&&now_ns()<end){status();usleep(100000);}stop=1;for(int i=0;i<workers;i++)pthread_join(thread[i],0);pthread_join(udp,0);status();close(sockfd);return 0;}

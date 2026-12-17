#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <poll.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "../../control/json.h"
#ifndef SCHED_RESET_ON_FORK
#define SCHED_RESET_ON_FORK 0x40000000
#endif
#define SCHED_ADAPTIVE 8
#define ROOT "/sys/kernel/debug/adaptive/"

static volatile sig_atomic_t worker_pid;
static int failures, checks;
struct reply { uint64_t work, yields; int policy, fork_policy, error; };
struct state { uint64_t generation,q_cpu,q_io,wakeups,last_generation; int stale; };

static uint64_t now_ns(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t);
    return (uint64_t)t.tv_sec*1000000000ULL+t.tv_nsec;
}
static void pause_ms(unsigned int ms) {
    struct timespec t={.tv_sec=ms/1000,.tv_nsec=(long)(ms%1000)*1000000};
    while(nanosleep(&t,&t) && errno==EINTR) {}
}
static int pin_cpu(int cpu) {
    cpu_set_t mask; CPU_ZERO(&mask); CPU_SET(cpu,&mask);
    return sched_setaffinity(0,sizeof(mask),&mask);
}
static void hard_timeout(int sig) {
    (void)sig;
    if(worker_pid>0) kill(worker_pid,SIGKILL);
    const char msg[]="{\"kind\":\"runtime_probe_timeout\",\"pass\":false}\n";
    (void)write(STDOUT_FILENO,msg,sizeof(msg)-1);
    _exit(124);
}
static void check(const char *name,int pass,int64_t observed) {
    checks++; if(!pass)failures++;
    printf("{\"kind\":\"runtime_probe_check\",\"name\":\"%s\",\"pass\":%s,\"observed\":%"PRId64"}\n",name,pass?"true":"false",observed);
    fflush(stdout);
}
/* Returns zero or errno. Every operation uses a fresh debugfs file offset. */
static int write_control(const char *name,const char *text) {
    char path[160]; snprintf(path,sizeof(path),ROOT"%s",name);
    int fd=open(path,O_WRONLY|O_CLOEXEC); if(fd<0)return errno;
    size_t len=strlen(text); ssize_t n=write(fd,text,len);
    int e=n==(ssize_t)len?0:(n<0?errno:EIO); close(fd); return e;
}
static int enroll(pid_t tid,int queue) {
    char text[80]; snprintf(text,sizeof(text),"%ld %d\n",(long)tid,queue);
    return write_control("enroll",text);
}
static int read_state(struct state *s) {
    char text[8192]; int fd=open(ROOT"state",O_RDONLY|O_CLOEXEC);
    if(fd<0)return -1;
    ssize_t n=read(fd,text,sizeof(text)-1);close(fd);
    if(n<=0)return -1;text[n]=0;
    struct json j;
    if(jparse(&j,text) || ju64(&j,"generation",&s->generation) ||
       ju64(&j,"q_cpu",&s->q_cpu) || ju64(&j,"q_io",&s->q_io) ||
       ju64(&j,"wakeups",&s->wakeups) || ju64(&j,"last_generation",&s->last_generation) ||
       jbool(&j,"stale",&s->stale))return -1;
    return 0;
}
static int receive_reply(int fd,struct reply *r) {
    struct pollfd p={.fd=fd,.events=POLLIN};
    int result;do{result=poll(&p,1,3000);}while(result<0&&errno==EINTR);
    if(result!=1 || !(p.revents&POLLIN))return -1;
    ssize_t n;do{n=read(fd,r,sizeof(*r));}while(n<0&&errno==EINTR);
    return n==(ssize_t)sizeof(*r)?0:-1;
}
static int command(int fd,char op) { return write(fd,&op,1)==1?0:-1; }
static int base_policy(pid_t pid) {
    int policy=sched_getscheduler(pid);
    return policy<0?policy:policy&~SCHED_RESET_ON_FORK;
}
static void worker(int cmd,int output,pid_t parent) {
    (void)prctl(PR_SET_PDEATHSIG,SIGKILL);
    if(getppid()!=parent)_exit(125);
    signal(SIGALRM,SIG_DFL);alarm(10);
    struct reply r={0};r.error=pin_cpu(1)?errno:0;
    r.policy=base_policy(0);
    if(write(output,&r,sizeof(r))!=(ssize_t)sizeof(r))_exit(126);
    char op;
    while(read(cmd,&op,1)==1) {
        memset(&r,0,sizeof(r));r.fork_policy=-1;
        if(op=='X')_exit(0);
        if(op=='R') {
            uint64_t end=now_ns()+150000000ULL;
            volatile uint64_t accumulator=1;
            while(now_ns()<end) {
                for(unsigned int i=0;i<1000;i++)accumulator=accumulator*6364136223846793005ULL+1;
                r.work+=1000;
                if(sched_yield())r.error=errno;
                r.yields++;
            }
            if(!accumulator)r.work++;
        } else if(op=='B') {
            pause_ms(50);
        } else if(op=='F') {
            int pipefd[2];
            if(pipe(pipefd))r.error=errno;
            else {
                pid_t child=fork();
                if(child==0) {
                    close(pipefd[0]);int p=base_policy(0);
                    (void)write(pipefd[1],&p,sizeof(p));_exit(0);
                }
                close(pipefd[1]);
                if(child<0)r.error=errno;
                else {
                    if(read(pipefd[0],&r.fork_policy,sizeof(r.fork_policy))!=(ssize_t)sizeof(r.fork_policy))r.error=EIO;
                    int status;if(waitpid(child,&status,0)!=child || !WIFEXITED(status) || WEXITSTATUS(status))r.error=ECHILD;
                }
                close(pipefd[0]);
            }
        } else r.error=EINVAL;
        r.policy=base_policy(0);
        if(write(output,&r,sizeof(r))!=(ssize_t)sizeof(r))_exit(126);
    }
    _exit(0);
}
static void invalid_decision(const char *name,uint64_t gen,unsigned int queue,
                             uint64_t slice,unsigned int ttl,int expected) {
    char text[160];snprintf(text,sizeof(text),"%"PRIu64" %u %"PRIu64" %u\n",gen,queue,slice,ttl);
    int e=write_control("decision",text);check(name,e==expected,e);
}
static void cleanup(pid_t child) {
    if(child<=0)return;
    (void)enroll(child,-1);
    kill(child,SIGKILL);
    int status;while(waitpid(child,&status,0)<0&&errno==EINTR){}
    worker_pid=0;
}

static int state_member(const char *key, uint64_t *value) {
    char buf[8192];struct json j;int fd=open(ROOT"state",O_RDONLY|O_CLOEXEC);
    if(fd<0)return -1;
    ssize_t n=read(fd,buf,sizeof(buf)-1);close(fd);if(n<=0)return -1;buf[n]=0;
    if(jparse(&j,buf))return -1;
    if(!ju64(&j,key,value))return 0;
    int boolean;if(jbool(&j,key,&boolean))return -1;*value=boolean;return 0;
}
static char saved_gate[64], saved_reference[100];
static int controls_saved;
static uint64_t selections_before, first_uses_before;
static int read_control_text(const char *name,char *buf,size_t size) {
    char path[160];snprintf(path,sizeof(path),ROOT"%s",name);
    int fd=open(path,O_RDONLY|O_CLOEXEC);if(fd<0)return -1;
    ssize_t n=read(fd,buf,size-1);close(fd);if(n<=0)return -1;buf[n]=0;return 0;
}
static void v2_prepare(void) {
    char ref[100];unsigned int q;unsigned long long slice,refgen;
    int e=read_control_text("instrument",saved_gate,sizeof(saved_gate)) ||
          read_control_text("reference",ref,sizeof(ref));
    check("v2_control_files_read",!e,e);if(e)return;
    if(sscanf(ref,"%u %llu %llu",&q,&slice,&refgen)!=3){check("v2_reference_format",0,-1);return;}
    snprintf(saved_reference,sizeof(saved_reference),"%u %llu\n",q,slice);
    controls_saved=1;
    e=write_control("reference","0 250000\n");check("v2_reference_write",!e,e);
    uint64_t value;
    e=state_member("reference_queue",&value);check("v2_reference_queue_ack",!e&&value==0,e?-1:(int64_t)value);
    e=state_member("reference_slice_ns",&value);check("v2_reference_slice_ack",!e&&value==250000,e?-1:(int64_t)value);
    e=write_control("reference","2 1000000\n");check("v2_reject_reference_queue",e==EINVAL,e);
    e=write_control("instrument","2\n");check("v2_reject_invalid_gate",e==EINVAL,e);
    e=write_control("instrument","1 garbage\n");check("v2_reject_gate_trailing_text",e==EINVAL,e);
    e=write_control("instrument","1 1\n");check("v2_gate_enable",!e,e);
    e=state_member("instrumentation_enabled",&value);check("v2_gate_ack",!e&&value,e?-1:(int64_t)value);
    (void)state_member("selection_count",&selections_before);
    (void)state_member("decision_first_use_count",&first_uses_before);
}
static void v2_origin_use(int command_fd,int reply_fd) {
    uint64_t value,generation=now_ns();char text[160];struct reply result;
    if(!state_member("generation",&value)&&generation<=value)generation=value+1;
    snprintf(text,sizeof(text),"%"PRIu64" 1 4000000 500 3\n",generation);
    int e=write_control("decision",text);check("v2_origin3_decision_accept",!e,e);
    e=state_member("origin",&value);check("v2_origin3_ack",!e&&value==3,e?-1:(int64_t)value);
    if(command(command_fd,'R')||receive_reply(reply_fd,&result)){check("v2_origin_run_reply",0,-1);return;}
    check("v2_origin_run_progress",!result.error&&result.work,result.work);
    e=state_member("selection_count",&value);check("v2_actual_core_selection_counter",!e&&value>selections_before,e?-1:(int64_t)(value-selections_before));
    e=state_member("decision_first_use_count",&value);check("v2_actual_applied_first_use_counter",!e&&value>first_uses_before,e?-1:(int64_t)(value-first_uses_before));
    snprintf(text,sizeof(text),"%"PRIu64" 1 1000000 100 6\n",generation+1);
    e=write_control("decision",text);check("v2_reject_origin6",e==EINVAL,e);
    e=write_control("decision","-1 1 1000000 100\n");check("v2_reject_signed_generation",e==EINVAL,e);
}
static void v2_restore(void) {
    if(!controls_saved)return;
    int e=write_control("reference",saved_reference);check("v2_restore_reference",!e,e);
    e=write_control("instrument",saved_gate);check("v2_restore_gate",!e,e);
}

int main(void) {
    setvbuf(stdout,NULL,_IOLBF,0);
    signal(SIGALRM,hard_timeout);signal(SIGINT,hard_timeout);signal(SIGTERM,hard_timeout);
    signal(SIGPIPE,SIG_IGN);alarm(15);
    printf("{\"kind\":\"runtime_probe_start\",\"v\":1,\"parent_cpu\":0,\"worker_cpu\":1}\n");
    int e=pin_cpu(0);check("parent_affinity_cpu0",e==0,e?errno:0);
    if(e)return 2;
    struct state before,s;
    e=read_state(&before);check("state_json_read",e==0,e);
    if(e)return 2;
    check("exclusive_empty_experiment_queues",before.q_cpu==0&&before.q_io==0,before.q_cpu+before.q_io);
    if(before.q_cpu||before.q_io)return 2;
    v2_prepare();
    int cmd[2],out[2];if(pipe(cmd)||pipe(out)){perror("pipe");return 2;}
    pid_t parent=getpid(),child=fork();
    if(child==0){close(cmd[1]);close(out[0]);worker(cmd[0],out[1],parent);}
    if(child<0){perror("fork");return 2;}
    worker_pid=child;close(cmd[0]);close(out[1]);
    struct reply r;
    e=receive_reply(out[0],&r);check("worker_ready_cpu1",!e&&!r.error,e?e:r.error);
    if(e||r.error)goto done;
    e=enroll(child,0);check("enroll_cpu_queue",e==0,e);
    if(e)goto done;
    e=sched_getscheduler(child);
    check("policy8_with_reset_on_fork",e==(SCHED_ADAPTIVE|SCHED_RESET_ON_FORK),e);
    e=enroll(child,-1);check("restore_sched_other",!e&&base_policy(child)==SCHED_OTHER,e?e:base_policy(child));
    e=enroll(child,0);check("reenroll_cpu_queue",!e,e);if(e)goto done;
    if(command(cmd[1],'F') || receive_reply(out[0],&r)){check("fork_reply",0,-1);goto done;}
    check("fork_child_sched_other",!r.error&&r.fork_policy==SCHED_OTHER,r.error?r.error:r.fork_policy);
    check("enrolled_parent_retains_policy8",r.policy==SCHED_ADAPTIVE,r.policy);
    if(command(cmd[1],'R')){check("worker_command_write",0,errno);goto done;}
    pause_ms(20);
    e=read_state(&s);check("runnable_cpu_visible",!e&&s.q_cpu>=1,e?e:(int64_t)s.q_cpu);
    if(receive_reply(out[0],&r)){check("yield_reply",0,-1);goto done;}
    check("yield_and_compute_progress",!r.error&&r.work>0&&r.yields>0,r.yields);
    pause_ms(10);e=read_state(&s);check("pipe_block_removes_cpu_queue",!e&&s.q_cpu==0,e?e:(int64_t)s.q_cpu);
    if(command(cmd[1],'B')){check("worker_command_write",0,errno);goto done;}
    pause_ms(10);e=read_state(&s);check("sleep_removes_cpu_queue",!e&&s.q_cpu==0,e?e:(int64_t)s.q_cpu);
    if(receive_reply(out[0],&r)){check("wake_reply",0,-1);goto done;}
    check("sleep_wake_retains_policy8",!r.error&&r.policy==SCHED_ADAPTIVE,r.policy);
    pause_ms(5);e=read_state(&s);check("wakeup_counter_increases",!e&&s.wakeups>before.wakeups,e?e:(int64_t)(s.wakeups-before.wakeups));
    e=enroll(child,1);check("move_to_io_queue",!e,e);if(e)goto done;
    if(command(cmd[1],'R')){check("worker_command_write",0,errno);goto done;}
    pause_ms(20);e=read_state(&s);check("runnable_io_visible",!e&&s.q_io>=1,e?e:(int64_t)s.q_io);
    if(receive_reply(out[0],&r)){check("io_reply",0,-1);goto done;}
    check("io_queue_compute_progress",!r.error&&r.work>0,r.work);
    if(read_state(&s)){check("state_read_failed",0,errno);goto done;}
    uint64_t generation=now_ns();if(generation<=s.generation)generation=s.generation+1;
    invalid_decision("reject_queue2",generation,2,1000000,100,EINVAL);
    invalid_decision("reject_short_slice",generation,1,249999,100,EINVAL);
    invalid_decision("reject_long_slice",generation,1,4000001,100,EINVAL);
    invalid_decision("reject_ttl0",generation,1,1000000,0,EINVAL);
    invalid_decision("reject_ttl1001",generation,1,1000000,1001,EINVAL);
    invalid_decision("reject_generation0",0,1,1000000,100,EINVAL);
    e=write_control("decision","not-a-number 1 1000000 100\n");check("reject_malformed_generation",e==EINVAL,e);
    invalid_decision("accept_bounded_decision",generation,1,250000,60,0);
    e=read_state(&s);check("decision_generation_received",!e&&s.generation==generation&&!s.stale,e?-1:s.stale);
    invalid_decision("reject_duplicate_generation",generation,1,250000,60,ESTALE);
    invalid_decision("reject_old_generation",generation-1,1,250000,60,ESTALE);
    pause_ms(90);e=read_state(&s);check("ttl_expires",!e&&s.stale,e?-1:s.stale);
    if(command(cmd[1],'R')){check("worker_command_write",0,errno);goto done;}
    pause_ms(20);e=read_state(&s);check("expired_decision_dispatch_uses_fallback",!e&&s.last_generation==0,e?-1:(int64_t)s.last_generation);
    if(receive_reply(out[0],&r)){check("fallback_reply",0,-1);goto done;}
    check("fallback_makes_progress",!r.error&&r.work>0,r.work);
    v2_origin_use(cmd[1],out[0]);
    if(command(cmd[1],'X')){check("worker_command_write",0,errno);goto done;}
    {
        int status;pid_t got=waitpid(child,&status,0);
        check("enrolled_worker_exits",got==child&&WIFEXITED(status)&&!WEXITSTATUS(status),got==child?status:-1);
        if(got==child){worker_pid=0;child=0;}
    }
    pause_ms(10);e=read_state(&s);check("exit_cleans_both_queues",!e&&!s.q_cpu&&!s.q_io,e?-1:(int64_t)(s.q_cpu+s.q_io));
done:
    cleanup(child);close(cmd[1]);close(out[0]);v2_restore();alarm(0);
    printf("{\"kind\":\"runtime_probe_summary\",\"checks\":%d,\"failures\":%d,\"pass\":%s}\n",checks,failures,failures?"false":"true");
    return failures?1:0;
}

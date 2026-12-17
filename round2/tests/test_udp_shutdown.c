#define main workload_program_main
#include "../measurement/workload.c"
#undef main
#include <assert.h>
static atomic_int entering;
static void *blocked_receive(void *unused){(void)unused;char b;atomic_store(&entering,1);ssize_t n=recv(udp_fd,&b,1,0);assert(n==0);return 0;}
int main(void){udp_fd=bind_udp(0,0);struct timeval value;socklen_t length=sizeof(value);assert(!getsockopt(udp_fd,SOL_SOCKET,SO_RCVTIMEO,&value,&length));assert(value.tv_sec==0&&value.tv_usec==0);pthread_t t;assert(!pthread_create(&t,0,blocked_receive,0));while(!atomic_load(&entering))usleep(100);usleep(10000);int rc=shutdown(udp_fd,SHUT_RD);assert(rc==0||errno==ENOTCONN);struct timespec bound;clock_gettime(CLOCK_REALTIME,&bound);bound.tv_sec+=2;assert(!pthread_timedjoin_np(t,0,&bound));close(udp_fd);puts("Blocking UDP test passed: no receive timeout; CPU0-style shutdown unblocks recv within2s.");}

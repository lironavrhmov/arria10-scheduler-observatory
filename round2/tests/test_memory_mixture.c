#define _GNU_SOURCE
#include <arpa/inet.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/socket.h>
/* Exercise the real main/thread creation, replacing native-only resources.
 * Files stay in the project temporary directory; sockets bind loopback/port0.
 * Affinity is bypassed for native CI, so this does not validate board pinning. */
static const char *map_path(const char *path,char *out,size_t size){const char *prefix="/tmp/a10-v2";if(strncmp(path,prefix,strlen(prefix)))return path;snprintf(out,size,"%s%s",getenv("A10_TEST_DIR"),path+strlen(prefix));return out;}
static FILE *test_fopen(const char *path,const char *mode){char out[4096];return fopen(map_path(path,out,sizeof(out)),mode);}
static int test_rename(const char *a,const char *b){char aa[4096],bb[4096];return rename(map_path(a,aa,sizeof(aa)),map_path(b,bb,sizeof(bb)));}
static int test_mkdir(const char *path,mode_t mode){char out[4096];return mkdir(map_path(path,out,sizeof(out)),mode);}
static int test_bind(int fd,const struct sockaddr *address,socklen_t size){struct sockaddr_in local=*(const struct sockaddr_in*)address;local.sin_port=0;local.sin_addr.s_addr=htonl(INADDR_LOOPBACK);return bind(fd,(const struct sockaddr*)&local,size);}
static int test_affinity(pthread_t thread,size_t size,const cpu_set_t *set){(void)thread;(void)size;(void)set;return 0;}
#define fopen test_fopen
#define rename test_rename
#define mkdir test_mkdir
#define bind test_bind
#define pthread_setaffinity_np test_affinity
#define main workload_program_main
#include "../measurement/workload.c"
#undef main
int main(int argc,char **argv){return workload_program_main(argc,argv);}

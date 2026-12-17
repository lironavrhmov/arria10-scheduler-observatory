#define _GNU_SOURCE
#include <inttypes.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "../measurement/choice_json.h"
static uint64_t clock_ns(clockid_t clock){struct timespec t;clock_gettime(clock,&t);return(uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
int main(int argc,char **argv){int count=argc>1?atoi(argv[1]):1;int legacy=argc>2&&!strcmp(argv[2],"old");struct choice_event event={0};
#define INIT64(name) event.data.name=UINT64_MAX-123;
CHOICE_U64(INIT64)
#undef INIT64
#define INIT32(name) event.data.name=INT32_MIN+123;
CHOICE_I32(INIT32)
#undef INIT32
uint64_t begin=clock_ns(CLOCK_THREAD_CPUTIME_ID),wall=clock_ns(CLOCK_MONOTONIC);setvbuf(stdout,0,_IOFBF,65536);size_t total=0;
for(int n=0;n<count;n++){event.seq=n+1;event.data.selection_id=n+1;
 if(legacy){int bytes=printf("{\"v\":2,\"run_id\":\"SYNTHETIC_format\",\"source\":\"scheduler\",\"seq\":%"PRIu64",\"kind\":\"scheduler_choice\"",(uint64_t)event.seq);
#define OLD64(name) bytes+=printf(",\""#name"\":\"%"PRIu64"\"",(uint64_t)event.data.name);
CHOICE_U64(OLD64)
#undef OLD64
#define OLD32(name) bytes+=printf(",\""#name"\":%d",event.data.name);
CHOICE_I32(OLD32)
#undef OLD32
bytes+=printf("}\n");total+=bytes;
 }else{char line[CHOICE_JSON_CAPACITY];int size=choice_json(line,sizeof(line),"SYNTHETIC_format",&event);if(size<=0||(size_t)size>=sizeof(line))return 2;if(fwrite(line,1,size,stdout)!=(size_t)size)return 3;total+=size;}}
if(fflush(stdout)){return 4;}
fprintf(stderr,"{\"mode\":\"%s\",\"events\":%d,\"bytes\":%zu,\"cpu_ns\":%"PRIu64",\"wall_ns\":%"PRIu64"}\n",legacy?"old":"single_format",count,total,clock_ns(CLOCK_THREAD_CPUTIME_ID)-begin,clock_ns(CLOCK_MONOTONIC)-wall);
/* A bounded too-small destination must be detected, never emit truncated JSON. */
char short_line[2];if(choice_json(short_line,sizeof(short_line),"x",&event)<2)return 5;return ferror(stdout)?6:0;}

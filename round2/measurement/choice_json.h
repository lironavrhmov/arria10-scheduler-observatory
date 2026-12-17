#ifndef A10_CHOICE_JSON_H
#define A10_CHOICE_JSON_H
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include "choice.h"
/* One format operation and one stdio write per choice; preserve every ABI field. */
#define CHOICE_JSON_CAPACITY 4096
static int choice_json(char *out,size_t capacity,const char *run,const struct choice_event *event){
#define JSON64(name) ",\"" #name "\":\"%" PRIu64 "\""
#define JSON32(name) ",\"" #name "\":%d"
#define ARG64(name) ,(uint64_t)event->data.name
#define ARG32(name) ,event->data.name
 return snprintf(out,capacity,"{\"v\":2,\"run_id\":\"%s\",\"source\":\"scheduler\",\"seq\":%"PRIu64",\"kind\":\"scheduler_choice\"" CHOICE_U64(JSON64) CHOICE_I32(JSON32) "}\n",run,(uint64_t)event->seq CHOICE_U64(ARG64) CHOICE_I32(ARG32));
#undef JSON64
#undef JSON32
#undef ARG64
#undef ARG32
}
#endif

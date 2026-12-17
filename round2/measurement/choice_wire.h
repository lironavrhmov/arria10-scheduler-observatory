#ifndef A10_CHOICE_WIRE_H
#define A10_CHOICE_WIRE_H
#include <stdio.h>
#include <stdint.h>
#include "choice.h"
#define CHOICE_WIRE_CAPACITY 1024
/* Version 1 is exactly 248 little-endian bytes; common header is zero from BPF. */
static int choice_wire(char *out,size_t cap,const char *run,int cpu,const struct choice_event *e){
 static const char alphabet[]="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
 char encoded[333]; const unsigned char *p=(const unsigned char*)e;size_t j=0;
 for(size_t i=0;i<sizeof(*e);i+=3){size_t remain=sizeof(*e)-i;uint32_t v=(uint32_t)p[i]<<16;if(remain>1)v|=(uint32_t)p[i+1]<<8;if(remain>2)v|=p[i+2];encoded[j++]=alphabet[v>>18];encoded[j++]=alphabet[(v>>12)&63];encoded[j++]=remain>1?alphabet[(v>>6)&63]:'=';encoded[j++]=remain>2?alphabet[v&63]:'=';}encoded[j]=0;
 return snprintf(out,cap,"{\"v\":2,\"run_id\":\"%s\",\"kind\":\"choice_wire\",\"wire_version\":1,\"cpu\":%d,\"data\":\"%s\"}\n",run,cpu,encoded);
}
#endif

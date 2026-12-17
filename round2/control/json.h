#ifndef A10_JSON_H
#define A10_JSON_H
/* Small bounded tokenizer. Reads only top-level object members; no substring
 * search, and no locale-dependent acceptance of malformed JSON numbers. */
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <errno.h>
#include <math.h>
struct jtok {int start,end,next;char type;};
struct json {const char *s;struct jtok tok[512];int count,root;};
static void jspace(const char*s,int *p){while(s[*p]&&isspace((unsigned char)s[*p]))++*p;}
static int jvalue(struct json*j,int*p,int depth){
 if(depth>16||j->count>=512)return -1;
 jspace(j->s,p);int i=j->count++;struct jtok*t=&j->tok[i];t->start=*p;t->type=j->s[*p];
 if(t->type=='{'||t->type=='['){char end=t->type=='{'?'}':']';++*p;jspace(j->s,p);
  if(j->s[*p]!=end)for(;;){
   if(t->type=='{'){
    jspace(j->s,p);if(j->s[*p]!='"'||jvalue(j,p,depth+1)<0)return -1;
    jspace(j->s,p);if(j->s[(*p)++]!=':')return -1;
   }
   if(jvalue(j,p,depth+1)<0)return -1;
   jspace(j->s,p);if(j->s[*p]==end)break;if(j->s[(*p)++]!=',')return -1;
  }
  ++*p;
 }else if(t->type=='"'){
  ++*p;while(j->s[*p]&&j->s[*p]!='"'){
   unsigned char c=j->s[(*p)++];if(c<32)return -1;
   if(c=='\\'){char e=j->s[(*p)++];if(!e||!strchr("\"\\/bfnrtu",e))return -1;
    if(e=='u')for(int n=0;n<4;n++)if(!isxdigit((unsigned char)j->s[(*p)++]))return -1;
   }
  }
  if(j->s[(*p)++]!='"')return -1;
 }else{
  int start=*p;while(j->s[*p]&&!isspace((unsigned char)j->s[*p])&&!strchr(",}]",j->s[*p]))++*p;
  if(start==*p)return -1;
 }
 t->end=*p;t->next=j->count;return i;
}
static int jparse(struct json*j,const char*s){memset(j,0,sizeof(*j));j->s=s;int p=0;j->root=jvalue(j,&p,0);jspace(s,&p);return j->root>=0&&j->tok[0].type=='{'&&!s[p]?0:-1;}
static int jmember(const struct json*j,const char*key){
 for(int i=1;i<j->tok[0].next;){const struct jtok*k=&j->tok[i];int val=k->next;
  if(k->type!='"'||val>=j->count)return -1;
  if((size_t)(k->end-k->start-2)==strlen(key)&&!memcmp(j->s+k->start+1,key,strlen(key)))return val;
  i=j->tok[val].next;
 }return -1;
}
static int jtext(const struct json*j,const char*key,char*b,size_t n){int i=jmember(j,key);if(i<0)return -1;const struct jtok*t=&j->tok[i];int s=t->start,e=t->end;if(t->type=='"'){s++;e--;}if((size_t)(e-s)>=n)return -1;memcpy(b,j->s+s,e-s);b[e-s]=0;return 0;}
static int jdouble(const struct json*j,const char*key,double*v){char b[128],*e;if(jtext(j,key,b,sizeof(b)))return -1;errno=0;double d=strtod(b,&e);if(errno||e==b||*e||!isfinite(d))return -1;*v=d;return 0;}
static int ju64(const struct json*j,const char*key,uint64_t*v){char b[64],*e;if(jtext(j,key,b,sizeof(b))||!b[0]||strspn(b,"0123456789")!=strlen(b))return -1;errno=0;unsigned long long u=strtoull(b,&e,10);if(errno||*e)return -1;*v=u;return 0;}
static int jbool(const struct json*j,const char*key,int*v){char b[16];if(jtext(j,key,b,sizeof(b)))return -1;if(!strcmp(b,"true")||!strcmp(b,"1")){*v=1;return 0;}if(!strcmp(b,"false")||!strcmp(b,"0")){*v=0;return 0;}return -1;}
#endif

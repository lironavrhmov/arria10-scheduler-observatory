#include "choice_json.h"
#include "choice_wire.h"
#include <time.h>
#include <string.h>
int main(void){struct choice_event e;memset(&e,0xff,sizeof(e));e.data.cpu=1;char line[4096];volatile unsigned long sum=0;for(int mode=0;mode<2;mode++){clock_t a=clock();for(int i=0;i<200000;i++)sum+=mode?choice_wire(line,sizeof(line),"benchmark",1,&e):choice_json(line,sizeof(line),"benchmark",&e);printf("%s %.6f\n",mode?"wire":"json",(double)(clock()-a)/CLOCKS_PER_SEC);}return sum==0;}

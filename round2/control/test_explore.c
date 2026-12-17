#define main controller_program_main
#include "controller.c"
#undef main
#include <assert.h>
int main(void){uint32_t seed=42,copy=42;int a[6],b[6],counts[6]={0};for(int n=0;n<24;n++){explore_shuffle(a,&seed);explore_shuffle(b,&copy);int bits=0;for(int k=0;k<6;k++){assert(a[k]==b[k]);bits|=1<<a[k];counts[a[k]]++;}assert(bits==63);}for(int k=0;k<6;k++)assert(counts[k]==24);puts("exploration seeded balanced permutations PASS");return 0;}

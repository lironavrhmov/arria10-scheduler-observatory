#define main workload_program_main
#include "../measurement/workload.c"
#undef main
#include <assert.h>
static struct capture_ring test_ring;
static atomic_int finished;
static void *produce(void *unused){(void)unused;for(uint64_t n=0;n<1000000;n++)capture(&test_ring,(struct captured){.job=n,.end=n^0x12345678});atomic_store_explicit(&finished,1,memory_order_release);return 0;}
int main(void){atomic_store(&test_ring.head,UINT32_MAX-100);atomic_store(&test_ring.tail,UINT32_MAX-100);pthread_t thread;assert(!pthread_create(&thread,0,produce,0));uint64_t count=0,last=0;while(1){unsigned tail=atomic_load_explicit(&test_ring.tail,memory_order_relaxed),head=atomic_load_explicit(&test_ring.head,memory_order_acquire);if(tail==head){if(atomic_load_explicit(&finished,memory_order_acquire))break;continue;}struct captured r=test_ring.records[tail&(RING_CAPACITY-1)];assert(r.end==(r.job^0x12345678));assert(!count||r.job>last);last=r.job;count++;atomic_store_explicit(&test_ring.tail,tail+1,memory_order_release);}pthread_join(thread,0);assert(count+atomic_load(&user_event_lost)==1000000);printf("SPSC stress passed: delivered=%"PRIu64" explicit_drops=%u including uint32 head wrap\n",count,atomic_load(&user_event_lost));}

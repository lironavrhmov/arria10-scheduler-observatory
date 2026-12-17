#ifndef A10_V2_INFERENCE_H
#define A10_V2_INFERENCE_H
#include <stdint.h>
#include <math.h>
#define V2_NF 22
#define V2_NA 6
#define V2_NH 4
/* Heads: wake latency ms, compute/EEVDF ratio, processing-wall ms, miss fraction.
 * Missing targets remain absent heads, never zero-valued observations. */
struct a10_node {int16_t left,right,feature,reserved;double threshold,value;};
struct a10_tree {const struct a10_node*nodes;uint16_t count;};
struct a10_head {int present;const double*linear;const struct a10_tree*trees;uint16_t tree_count;double bias,learning_rate;};
struct a10_model {const char*name;const char*hash;int trained,origin;struct a10_head heads[V2_NA][V2_NH];};
struct a10_choice {int action,feasible,objective_available;double objective,ratio;};
static const int a10_prefer[V2_NA]={0,1,0,1,0,1};
static const uint64_t a10_slices[V2_NA]={250000,250000,1000000,1000000,4000000,4000000};
static double a10_predict_head(const struct a10_head*h,const double x[V2_NF],int head){
 if(!h->present)return NAN;double y=0;
 if(h->linear){for(int j=0;j<V2_NF;j++)y+=h->linear[j]*(j==7||j==8?0.0:(double)(float)x[j]);}
 else {y=h->bias;for(int k=0;k<h->tree_count;k++){
  const struct a10_tree*t=&h->trees[k];int at=0,steps=0;
  while(at>=0&&at<t->count&&t->nodes[at].feature>=0){const struct a10_node*n=&t->nodes[at];if(n->feature>=V2_NF||++steps>64)return NAN;at=(n->feature==7||n->feature==8?0.0:(double)(float)x[n->feature])<=n->threshold?n->left:n->right;}
  if(at<0||at>=t->count)return NAN;y+=h->learning_rate*t->nodes[at].value;
 }}
 if(!isfinite(y))return NAN;if(y<0)y=0;if(head==3&&y>1)y=1;return y;
}
static struct a10_choice a10_choose(const struct a10_model*m,const double x[V2_NF],int objective,double floor){
 struct a10_choice best={-1,0,0,INFINITY,0},fastest={-1,0,0,INFINITY,-INFINITY};
 for(int a=0;a<V2_NA;a++){
  double ratio=a10_predict_head(&m->heads[a][1],x,1),obj=objective==1?-ratio:a10_predict_head(&m->heads[a][objective],x,objective);
  if(!isfinite(ratio))continue;
  if(ratio>fastest.ratio)fastest=(struct a10_choice){a,ratio>=floor,isfinite(obj),obj,ratio};
  if(ratio>=floor&&isfinite(obj)&&(obj<best.objective||(obj==best.objective&&ratio>best.ratio)))best=(struct a10_choice){a,1,1,obj,ratio};
 }
 return best.action<0?fastest:best;
}
#endif

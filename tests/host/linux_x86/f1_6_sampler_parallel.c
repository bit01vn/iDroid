// SPDX-License-Identifier: GPL-3.0-or-later
#define _GNU_SOURCE
#include <inttypes.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>

enum { WORKERS=4, ROUNDS=2 };
static pthread_barrier_t barrier;
typedef struct { unsigned int id; uint64_t value; int failed; } Worker;
static void *work(void *argument)
{
    Worker *w=argument;
    char name[16];
    snprintf(name,sizeof(name),"f1-worker%u",w->id);
    if(pthread_setname_np(pthread_self(),name))w->failed=1;
    int rc=pthread_barrier_wait(&barrier);
    if(rc && rc!=PTHREAD_BARRIER_SERIAL_THREAD)w->failed=1;
    uint64_t value=w->id+1;
    for(uint64_t i=0;i<10000;i++) {
        value+=i+w->id;
        if(value&1)value^=0x9e37;
        else value+=value>>3;
    }
    w->value=value;return NULL;
}
int main(void)
{
    uint64_t checksum=0;
    for(unsigned int round=0;round<ROUNDS;round++) {
        if(pthread_barrier_init(&barrier,NULL,WORKERS+1))return 2;
        pthread_t threads[WORKERS];Worker data[WORKERS]={0};
        for(unsigned int i=0;i<WORKERS;i++) {
            data[i].id=round*WORKERS+i;
            if(pthread_create(&threads[i],NULL,work,&data[i]))return 3;
        }
        int rc=pthread_barrier_wait(&barrier);
        if(rc && rc!=PTHREAD_BARRIER_SERIAL_THREAD)return 4;
        for(unsigned int i=0;i<WORKERS;i++) {
            if(pthread_join(threads[i],NULL)||data[i].failed)return 5;
            checksum^=data[i].value;
        }
        if(pthread_barrier_destroy(&barrier))return 6;
    }
    printf("F1_6_PARALLEL checksum=%016" PRIx64 "\n",checksum);return 0;
}

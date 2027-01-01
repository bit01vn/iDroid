// SPDX-License-Identifier: GPL-3.0-or-later
/* Execute the actual sampler state machine with a bounded scoreboard model. */
#include "../../../tools/linux_x86/profiling/f1_6_sampled_profile.c"
#include <assert.h>
struct qemu_plugin_scoreboard { uint64_t values[MAX_VCPUS]; };
struct qemu_plugin_scoreboard *qemu_plugin_scoreboard_new(size_t size)
{
    assert(size==sizeof(uint64_t));
    return calloc(1,sizeof(struct qemu_plugin_scoreboard));
}
uint64_t qemu_plugin_u64_get(qemu_plugin_u64 entry,unsigned int vcpu)
{
    assert(entry.offset==0 && vcpu<MAX_VCPUS);
    return entry.score->values[vcpu];
}
void qemu_plugin_u64_set(qemu_plugin_u64 entry,unsigned int vcpu,uint64_t value)
{
    assert(entry.offset==0 && vcpu<MAX_VCPUS);
    entry.score->values[vcpu]=value;
}
static uint64_t shape(void)
{
    return (UINT64_C(0x400000)>>2)|(UINT64_C(2)<<40)|(UINT64_C(1)<<50)|
        ((uint64_t)(BR_INDIRECT+1)<<60);
}
static void reset(uint64_t p,uint64_t s,uint64_t cap)
{
    g_free(samples); free(countdown);
    memset(cpus,0,sizeof(cpus)); memset(archived,0,sizeof(archived));
    for(size_t i=0;i<MAX_ARCHIVES;i++) atomic_store(&archived_ready[i],false);
    atomic_store(&sample_attempts,0); atomic_store(&archive_used,0);
    atomic_store(&untracked_callbacks,0); atomic_store(&next_epoch,0);
    period=p;seed=s;max_samples=cap;inherited_unsafe=false;
    samples=g_new0(Sample,cap);countdown=qemu_plugin_scoreboard_new(8);
    owner_pid=getpid();owner_start_ns=mono_ns();
}
static void step(unsigned int vcpu,uint64_t expected)
{
    assert(qemu_plugin_u64_get(tick(),vcpu)>0);
    uint64_t value=qemu_plugin_u64_get(tick(),vcpu)+UINT64_MAX;
    qemu_plugin_u64_set(tick(),vcpu,value);
    if(!value) observe(vcpu,(void *)(uintptr_t)shape());
    Vcpu *c=&cpus[vcpu];
    uint64_t remaining=qemu_plugin_u64_get(tick(),vcpu);
    assert(remaining>0 && remaining<=c->scheduled);
    assert(c->completed+c->scheduled-remaining==expected);
}
static void test_ticks(void)
{
    const uint64_t periods[]={4,32,8192};
    for(size_t p=0;p<3;p++) for(uint64_t s=0;s<8;s++) {
        reset(periods[p],s,4096);init_cpu(0,0);
        for(uint64_t i=1;i<=30000;i++) {
            step(0,i);
            if(i%137==0) {
                uint64_t countdown_before=qemu_plugin_u64_get(tick(),0);
                discontinuity(0,0,QEMU_PLUGIN_DISCON_INTERRUPT,0,0);
                assert(countdown_before==qemu_plugin_u64_get(tick(),0));
            }
        }
        uint64_t epoch=cpus[0].epoch;
        exit_cpu(0,0);
        assert(atomic_load(&archive_used)==1 && archived[0].final);
        assert(archived[0].completed+archived[0].scheduled-archived[0].final_remaining==30000);
        init_cpu(0,0);assert(cpus[0].epoch!=epoch);
        for(uint64_t i=1;i<=17;i++) step(0,i);
        exit_cpu(0,0);
        assert(atomic_load(&archive_used)==2);
        assert(archived[1].completed+archived[1].scheduled-archived[1].final_remaining==17);
    }
}
static void test_censor_and_fork(void)
{
    reset(4,91,2);init_cpu(0,0);
    uint64_t i=0;
    while(!cpus[0].partner)step(0,++i);
    discontinuity(0,0,QEMU_PLUGIN_DISCON_EXCEPTION,0,0);
    step(0,++i);
    assert(atomic_load(&samples[0].committed)==1 && samples[0].edge_censored);
    while(i<1000)step(0,++i);
    assert(atomic_load(&sample_attempts)>max_samples);
    for(uint64_t n=0;n<max_samples;n++)assert(atomic_load(&samples[n].committed)==n+1);
    next_tb=1234;translations=234;dropped_tb=5;
    child_fork(0,2);
    assert(next_tb==1234 && inherited_tb==1234 && translations==0 && dropped_tb==0);
    assert(!cpus[0].seen && cpus[2].seen && !cpus[2].partner);
    assert(atomic_load(&sample_attempts)==0 && atomic_load(&archive_used)==0);
    for(uint64_t n=1;n<=777;n++)step(2,n);
    exit_cpu(0,2);
    assert(archived[0].completed+archived[0].scheduled-archived[0].final_remaining==777);
}
int main(void)
{
    TbInfo t=unpack_tb(shape());
    assert(t.pc==0x400000 && t.insns==2 && t.supported==1 && t.terminal_branch==BR_INDIRECT);
    uint64_t largest=((UINT64_C(1)<<40)-1)|(UINT64_C(1023)<<40)|
        (UINT64_C(1023)<<50)|((uint64_t)(BR_RETURN+1)<<60);
    t=unpack_tb(largest);
    assert(t.pc==(UINT64_C(1)<<42)-4 && t.insns==1023 && t.supported==1023 && t.terminal_branch==BR_RETURN);
    test_ticks();test_censor_and_fork();
    g_free(samples);free(countdown);
    puts("F1_6_SAMPLER_STATE_ALL_PASS");return 0;
}

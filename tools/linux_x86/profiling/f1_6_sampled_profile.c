// SPDX-License-Identifier: GPL-3.0-or-later
/* Isolated renewal sampler. No guest bytes or disassembly leave this module. */
#define _GNU_SOURCE
#include <glib.h>
#include <errno.h>
#include <inttypes.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>
#include "qemu-plugin.h"
#include "f1_6_a64_classify.h"
_Static_assert(sizeof(uintptr_t)==8, "64-bit host required");
QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
extern void qemu_plugin_register_vcpu_postfork_cb(qemu_plugin_id_t,
    qemu_plugin_vcpu_simple_cb_t) __attribute__((weak));
enum { MAX_VCPUS = 128, MAX_TBS = 500000, MAX_SAMPLES = 65536, MAX_ARCHIVES = 4096 };
typedef struct {
    uint64_t id, pc;
    uint32_t insns, supported;
    int32_t terminal_branch;
} TbInfo;
typedef struct {
    _Atomic uint64_t committed;
    uint64_t time_ns, ordinal, pc, tb_id, next_pc, thread_epoch, edge_time_ns;
    uint32_t vcpu, tid, insns, supported;
    int32_t terminal_branch;
    uint32_t edge_censored;
    char comm[16];
} Sample;
typedef struct {
    uint64_t rng, initial_residual, completed, scheduled, callbacks;
    uint64_t samples, discontinuities, epoch, init_ns, end_ns, final_remaining;
    uint32_t tid, vcpu;
    bool seen, partner, final;
    Sample pending;
} Vcpu;
static Vcpu cpus[MAX_VCPUS], archived[MAX_ARCHIVES];
static _Atomic bool archived_ready[MAX_ARCHIVES];
static _Atomic uint64_t archive_used, next_epoch;
static GMutex translation_lock;
static uint64_t next_tb, translations, dropped_tb, inherited_tb;
static uint64_t period = 8192, seed = 1, owner_start_ns, fork_generation;
static uint64_t max_samples = MAX_SAMPLES;
static _Atomic uint64_t sample_attempts, untracked_callbacks;
static Sample *samples;
static struct qemu_plugin_scoreboard *countdown;
static char *output;
static pid_t owner_pid;
static bool inherited_unsafe;
/* Opaque shape key: PC/4 (40 bits), length (10), supported (10), branch (3).
 * It is not code-content identity or a unique translation generation. */
static TbInfo unpack_tb(uint64_t key)
{
    TbInfo t = {.id=key, .terminal_branch=BR_NONE};
    if (!key) return t;
    t.pc=(key&((UINT64_C(1)<<40)-1))<<2;
    t.insns=(uint32_t)((key>>40)&1023);
    t.supported=(uint32_t)((key>>50)&1023);
    t.terminal_branch=(int32_t)((key>>60)&7)-1;
    return t;
}
static uint64_t mono_ns(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) return 0;
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}
static uint64_t random64(uint64_t *state)
{
    /* Non-cryptographic, reproducible SplitMix64 stream for sampling only. */
    uint64_t z = (*state += UINT64_C(0x9e3779b97f4a7c15));
    z = (z ^ (z >> 30)) * UINT64_C(0xbf58476d1ce4e5b9);
    z = (z ^ (z >> 27)) * UINT64_C(0x94d049bb133111eb);
    return z ^ (z >> 31);
}
static uint64_t bounded_random(Vcpu *c, uint64_t bound)
{
    uint64_t rejection = -bound % bound;
    for (;;) {
        uint64_t x = random64(&c->rng);
        if (x >= rejection) return x % bound;
    }
}
static uint64_t draw_gap(Vcpu *c)
{
    return period / 2 + bounded_random(c, period + 1);
}
static uint64_t equilibrium_residual(Vcpu *c)
{
    /* Length-biased D followed by uniform residual 1..D. Mean gap is period. */
    uint64_t maximum = period + period / 2;
    for (;;) {
        uint64_t d = draw_gap(c);
        if (bounded_random(c, maximum) < d) return 1 + bounded_random(c, d);
    }
}
static qemu_plugin_u64 tick(void)
{
    return qemu_plugin_scoreboard_u64(countdown);
}
static void commit_sample(const Sample *s)
{
    uint64_t index = atomic_fetch_add_explicit(&sample_attempts, 1, memory_order_relaxed);
    if (index >= max_samples) return;
    Sample *to = &samples[index];
    atomic_store_explicit(&to->committed, 0, memory_order_relaxed);
    memcpy((char *)to + sizeof(to->committed), (const char *)s + sizeof(s->committed),
           sizeof(*s) - sizeof(s->committed));
    atomic_store_explicit(&to->committed, index + 1, memory_order_release);
}
static void init_cpu(qemu_plugin_id_t id, unsigned int vcpu)
{
    (void)id;
    if (vcpu >= MAX_VCPUS) {
        atomic_fetch_add_explicit(&untracked_callbacks, 1, memory_order_relaxed);
        qemu_plugin_u64_set(tick(), vcpu, period);
        return;
    }
    Vcpu *c = &cpus[vcpu];
    if (c->seen) { inherited_unsafe = true; return; }
    memset(c, 0, sizeof(*c));
    c->seen = true;
    c->tid = (uint32_t)syscall(SYS_gettid); c->vcpu = vcpu;
    c->init_ns = mono_ns();
    c->epoch = atomic_fetch_add_explicit(&next_epoch, 1, memory_order_relaxed) + 1;
    c->rng = seed ^ (c->epoch * UINT64_C(0xd1342543de82ef95));
    c->initial_residual = equilibrium_residual(c);
    c->scheduled = c->initial_residual;
    qemu_plugin_u64_set(tick(), vcpu, c->scheduled);
}
static void exit_cpu(qemu_plugin_id_t id, unsigned int vcpu)
{
    (void)id;
    if (vcpu >= MAX_VCPUS || !cpus[vcpu].seen) return;
    Vcpu *c = &cpus[vcpu];
    c->end_ns = mono_ns();
    c->final_remaining = qemu_plugin_u64_get(tick(), vcpu);
    c->final = true;
    if (c->partner) {
        c->pending.edge_censored = 1;
        commit_sample(&c->pending);
        c->partner = false;
    }
    uint64_t index = atomic_fetch_add_explicit(&archive_used, 1, memory_order_relaxed);
    if (index < MAX_ARCHIVES) {
        atomic_store_explicit(&archived_ready[index], false, memory_order_relaxed);
        memcpy(&archived[index], c, sizeof(*c));
        atomic_store_explicit(&archived_ready[index], true, memory_order_release);
    }
    c->seen = false;
}
static void child_fork(qemu_plugin_id_t id, unsigned int vcpu)
{
    /* QEMU quiesces other vCPUs and repairs its registry before this hook. */
    memset(cpus, 0, sizeof(cpus));
    atomic_store_explicit(&sample_attempts, 0, memory_order_relaxed);
    atomic_store_explicit(&untracked_callbacks, 0, memory_order_relaxed);
    atomic_store_explicit(&archive_used, 0, memory_order_relaxed);
    atomic_store_explicit(&next_epoch, 0, memory_order_relaxed);
    translation_lock = (GMutex){0};
    owner_pid = getpid(); owner_start_ns = mono_ns(); fork_generation++;
    inherited_tb = next_tb; translations = dropped_tb = 0;
    inherited_unsafe = false;
    init_cpu(id, vcpu);
}
static void observe(unsigned int vcpu, void *userdata)
{
    if (getpid() != owner_pid || vcpu >= MAX_VCPUS || !cpus[vcpu].seen) {
        atomic_fetch_add_explicit(&untracked_callbacks, 1, memory_order_relaxed);
        qemu_plugin_u64_set(tick(), vcpu, period);
        return;
    }
    TbInfo decoded=unpack_tb((uint64_t)(uintptr_t)userdata);
    const TbInfo *tb=&decoded;
    Vcpu *c = &cpus[vcpu];
    c->completed += c->scheduled;
    c->callbacks++;
    if (!c->partner) {
        memset(&c->pending, 0, sizeof(c->pending));
        Sample *s = &c->pending;
        s->time_ns = mono_ns(); s->ordinal = c->completed;
        s->pc = tb->pc; s->tb_id = tb->id;
        s->insns = tb->insns; s->supported = tb->supported;
        s->terminal_branch = tb->terminal_branch;
        s->vcpu = vcpu; s->tid = c->tid; s->thread_epoch = c->epoch;
        if (prctl(PR_GET_NAME, (unsigned long)s->comm, 0, 0, 0)) s->comm[0] = 0;
        s->comm[15] = 0;
        c->samples++; c->partner = true; c->scheduled = 1;
    } else {
        c->pending.next_pc = tb->pc;
        c->pending.edge_time_ns = mono_ns();
        if (!tb->id || c->pending.terminal_branch < BR_DIRECT) c->pending.edge_censored = 1;
        commit_sample(&c->pending);
        c->partner = false;
        c->scheduled = draw_gap(c) - 1;
    }
    qemu_plugin_u64_set(tick(), vcpu, c->scheduled);
}
static void discontinuity(qemu_plugin_id_t id, unsigned int vcpu,
    enum qemu_plugin_discon_type type, uint64_t from_pc, uint64_t to_pc)
{
    (void)id; (void)type; (void)from_pc; (void)to_pc;
    if (vcpu < MAX_VCPUS && cpus[vcpu].seen) {
        cpus[vcpu].discontinuities++;
        if (cpus[vcpu].partner) cpus[vcpu].pending.edge_censored = 1;
    }
}
static void translate(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    (void)id;
    TbInfo info={.terminal_branch=BR_NONE};
    size_t count=qemu_plugin_tb_n_insns(tb);
    info.pc=qemu_plugin_tb_vaddr(tb); info.insns=(uint32_t)count;
    for (size_t i=0;i<count;i++) {
        struct qemu_plugin_insn *insn=qemu_plugin_tb_get_insn(tb,i);
        uint32_t word;
        if (qemu_plugin_insn_data(insn,&word,sizeof(word))==sizeof(word)) {
            info.supported+=tier2_supported(word);
            if (i+1==count) { int reg; info.terminal_branch=classify_branch(word,&reg); }
        }
    }
    uint64_t key=0;
    if (info.pc<(UINT64_C(1)<<42) && !(info.pc&3) && count && count<=1023) {
        key=(info.pc>>2)|((uint64_t)info.insns<<40)|((uint64_t)info.supported<<50)|
            ((uint64_t)(info.terminal_branch+1)<<60);
    }
    g_mutex_lock(&translation_lock);
    translations++; next_tb++;
    if (!key) dropped_tb++;
    g_mutex_unlock(&translation_lock);
    /* Registration order: decrement before the zero-test callback. */
    qemu_plugin_register_vcpu_tb_exec_inline_per_vcpu(tb,
        QEMU_PLUGIN_INLINE_ADD_U64, tick(), UINT64_MAX);
    qemu_plugin_register_vcpu_tb_exec_cond_cb(tb, observe, QEMU_PLUGIN_CB_NO_REGS,
        QEMU_PLUGIN_COND_EQ, tick(), 0, (void *)(uintptr_t)key);
}
static void json_string(FILE *f, const char *s)
{
    fputc('"', f);
    for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
        if (*p == '"' || *p == '\\') { fputc('\\', f); fputc(*p, f); }
        else if (*p < 32 || *p >= 127) fprintf(f, "\\u%04x", *p);
        else fputc(*p, f);
    }
    fputc('"', f);
}
static void write_cpu(FILE *f, Vcpu *c, uint64_t end_ns)
{
    uint64_t remaining = c->final ? c->final_remaining : qemu_plugin_u64_get(tick(), c->vcpu);
    bool valid = remaining <= c->scheduled;
    uint64_t total = valid ? c->completed + c->scheduled - remaining : 0;
    fprintf(f, "{\"type\":\"thread\",\"vcpu\":%u,\"tid\":%u,\"thread_epoch\":%" PRIu64
        ",\"init_ns\":%" PRIu64 ",\"end_ns\":%" PRIu64 ",\"initial_residual\":%" PRIu64
        ",\"completed_entries\":%" PRIu64 ",\"scheduled_gap\":%" PRIu64 ",\"remaining\":%" PRIu64
        ",\"total_tb_entries\":%" PRIu64 ",\"counter_valid\":%s,\"main_samples\":%" PRIu64
        ",\"callbacks\":%" PRIu64 ",\"discontinuities\":%" PRIu64 "}\n",
        c->vcpu, c->tid, c->epoch, c->init_ns, c->final ? c->end_ns : end_ns,
        c->initial_residual, c->completed, c->scheduled, remaining, total,
        valid ? "true" : "false", c->samples, c->callbacks, c->discontinuities);
}
static void finish(qemu_plugin_id_t id, void *userdata)
{
    (void)userdata;
    uint64_t ended;
    for (unsigned int v = 0; v < MAX_VCPUS; v++) {
        if (cpus[v].seen && cpus[v].partner) {
            cpus[v].pending.edge_censored = 1;
            commit_sample(&cpus[v].pending);
            cpus[v].partner = false;
        }
    }
    ended = mono_ns();
    char *path = g_strdup_printf("%s.%ld.%" PRIu64 ".jsonl", output, (long)getpid(), owner_start_ns);
    char *partial = g_strconcat(path, ".partial", NULL);
    FILE *f = fopen(partial, "w");
    if (!f) { g_free(partial); g_free(path); return; }
    uint64_t attempted = atomic_load_explicit(&sample_attempts, memory_order_relaxed);
    uint64_t archives = atomic_load_explicit(&archive_used, memory_order_relaxed);
    uint64_t retained = attempted < max_samples ? attempted : max_samples;
    fprintf(f, "{\"type\":\"meta\",\"schema\":\"f1_6_sampled.v1\",\"pid\":%ld,\"start_ns\":%" PRIu64
        ",\"end_ns\":%" PRIu64 ",\"period\":%" PRIu64 ",\"seed\":%" PRIu64
        ",\"fork_generation\":%" PRIu64 ",\"fork_hook\":%s,\"unsafe_inherited_state\":%s"
        ",\"samples_attempted\":%" PRIu64 ",\"samples_retained\":%" PRIu64 ",\"samples_dropped\":%" PRIu64
        ",\"translation_records\":%" PRIu64 ",\"inherited_translation_records\":%" PRIu64
        ",\"translation_record_drops\":%" PRIu64 ",\"untracked_callbacks\":%" PRIu64
        ",\"thread_archive_drops\":%" PRIu64 "}\n",
        (long)getpid(), owner_start_ns, ended, period, seed, fork_generation,
        qemu_plugin_register_vcpu_postfork_cb ? "true" : "false",
        (getpid() != owner_pid || inherited_unsafe) ? "true" : "false", attempted, retained,
        attempted-retained, next_tb, inherited_tb, dropped_tb,
        atomic_load_explicit(&untracked_callbacks, memory_order_relaxed),
        archives > MAX_ARCHIVES ? archives-MAX_ARCHIVES : 0);
    for (uint64_t a = 0; a < archives && a < MAX_ARCHIVES; a++) {
        if (atomic_load_explicit(&archived_ready[a], memory_order_acquire)) write_cpu(f, &archived[a], ended);
    }
    for (unsigned int v = 0; v < MAX_VCPUS; v++) if (cpus[v].seen) write_cpu(f, &cpus[v], ended);
    for (uint64_t i = 0; i < retained; i++) {
        Sample *s = &samples[i];
        if (atomic_load_explicit(&s->committed, memory_order_acquire) != i+1) continue;
        fprintf(f, "{\"type\":\"sample\",\"sequence\":%" PRIu64 ",\"time_ns\":%" PRIu64
            ",\"vcpu\":%u,\"tid\":%u,\"thread_epoch\":%" PRIu64 ",\"ordinal\":%" PRIu64
            ",\"pc\":\"0x%" PRIx64 "\",\"tb_id\":%" PRIu64 ",\"insns\":%u,\"supported\":%u"
            ",\"terminal_branch\":%d,\"next_pc\":\"0x%" PRIx64 "\",\"edge_time_ns\":%" PRIu64 ",\"edge_censored\":%s,\"comm\":",
            i+1, s->time_ns, s->vcpu, s->tid, s->thread_epoch, s->ordinal,
            s->pc, s->tb_id, s->insns, s->supported, s->terminal_branch, s->next_pc, s->edge_time_ns,
            s->edge_censored ? "true" : "false");
        json_string(f, s->comm); fputs("}\n", f);
    }
    bool failed = ferror(f);
    int close_result = fclose(f);
    if (!failed && close_result == 0) rename(partial, path);
    g_free(partial); g_free(path);
    (void)id;
}
static bool number(const char *s, uint64_t *value)
{
    if (!s || !*s || *s == '-' || *s == '+') return false;
    char *end;
    errno = 0;
    unsigned long long x = strtoull(s, &end, 10);
    if (errno || *end) return false;
    *value = x;
    return true;
}
QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
    const qemu_info_t *info, int argc, char **argv)
{
    if (info->system_emulation || strcmp(info->target_name, "aarch64")) return -1;
    for (int i = 0; i < argc; i++) {
        if (g_str_has_prefix(argv[i], "out=")) output = g_strdup(argv[i]+4);
        else if (g_str_has_prefix(argv[i], "period=")) {
            if (!number(argv[i]+7, &period)) return -1;
        } else if (g_str_has_prefix(argv[i], "seed=")) {
            if (!number(argv[i]+5, &seed)) return -1;
        } else if (g_str_has_prefix(argv[i], "max_samples=")) {
            if (!number(argv[i]+12, &max_samples)) return -1;
        } else return -1;
    }
    if (!output || !*output || period < 4 || period > 1048576 || period % 2 ||
        !max_samples || max_samples > MAX_SAMPLES) return -1;
    owner_pid = getpid(); owner_start_ns = mono_ns();
    samples = g_new0(Sample, max_samples);
    countdown = qemu_plugin_scoreboard_new(sizeof(uint64_t));
    qemu_plugin_register_vcpu_init_cb(id, init_cpu);
    qemu_plugin_register_vcpu_exit_cb(id, exit_cpu);
    qemu_plugin_register_vcpu_tb_trans_cb(id, translate);
    qemu_plugin_register_vcpu_discon_cb(id, QEMU_PLUGIN_DISCON_ALL, discontinuity);
    if (qemu_plugin_register_vcpu_postfork_cb) qemu_plugin_register_vcpu_postfork_cb(id, child_fork);
    qemu_plugin_register_atexit_cb(id, finish, NULL);
    return 0;
}

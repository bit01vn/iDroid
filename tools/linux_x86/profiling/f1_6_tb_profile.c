// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * QEMU linux-user TCG guest-coverage profiler for Phase F1.6.
 * The output contains addresses, counts, labels, and an eligibility-classifier
 * result only. Guest instruction bytes are inspected in memory and never saved.
 */
#include <glib.h>
#include <inttypes.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/random.h>
#include "qemu-plugin.h"

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;

#include "f1_6_a64_classify.h"

typedef struct TbRecord {
    uint64_t id;
    uint64_t pc;
    uint32_t insns;
    uint32_t supported;
    uint32_t unsupported;
    uint32_t static_kind[ST_COUNT];
    struct qemu_plugin_scoreboard *exec_score;
    struct TbRecord *next;
} TbRecord;

typedef struct BranchSite {
    uint64_t id;
    uint64_t pc;
    enum BranchKind kind;
    int reg;
    uint32_t sample_slot;
    struct BranchSite *next;
} BranchSite;

typedef struct TargetRow {
    uint64_t site_id;
    uint64_t source;
    uint64_t target;
    uint64_t count;
    uint32_t vcpu;
    bool used;
} TargetRow;

#define TARGET_TABLE_CAPACITY 16384U
#define MAX_VCPUS 64U
#define MAX_TB_RECORDS 500000U
#define MAX_TARGET_SITES 4096U
#define DEFAULT_TARGET_SAMPLE 100U
typedef struct TargetSiteScores { uint64_t count[MAX_TARGET_SITES]; } TargetSiteScores;

static GMutex records_lock;
static GMutex target_lock;
static TbRecord *records;
static BranchSite *branch_sites;
static TargetRow target_rows[TARGET_TABLE_CAPACITY];
static struct qemu_plugin_scoreboard *branch_scores[BR_KIND_COUNT];
static struct qemu_plugin_scoreboard *target_sample_score;
static struct qemu_plugin_scoreboard *target_site_exec_score;
static GArray *registers[MAX_VCPUS];
static struct qemu_plugin_register *x_registers[MAX_VCPUS][31];
static GByteArray *register_values[MAX_VCPUS];
static bool vcpu_seen[MAX_VCPUS];
static char *out_template;
static char profile_id[40];
static char window_label[96] = "process-lifetime";
static uint64_t next_tb_id;
static uint64_t translated;
static uint64_t translation_insns;
static uint64_t translated_branch_sites;
static uint64_t next_branch_site_id;
static uint64_t vcpu_count;
static uint64_t target_drops;
static uint64_t target_site_drops;
static uint64_t translation_record_drops;
static uint64_t target_read_failures;
static uint64_t untracked_vcpu_events;
static unsigned int target_sample = DEFAULT_TARGET_SAMPLE;
static bool target_collection_enabled;

static int parse_x_register(const char *name)
{
    char *end = NULL;
    unsigned long value;
    if (!name || name[0] != 'x' || !g_ascii_isdigit(name[1])) {
        return -1;
    }
    value = strtoul(name + 1, &end, 10);
    if (!end || *end || value > 30) {
        return -1;
    }
    return (int)value;
}

static uint64_t hash_target(uint64_t site_id, uint64_t source, uint64_t target, uint32_t vcpu)
{
    uint64_t x = site_id ^ source ^ (target + 0x9e3779b97f4a7c15ULL + (source << 6) + (source >> 2));
    x ^= (uint64_t)vcpu * 0xbf58476d1ce4e5b9ULL;
    x ^= x >> 30;
    x *= 0xbf58476d1ce4e5b9ULL;
    x ^= x >> 27;
    return x & (TARGET_TABLE_CAPACITY - 1U);
}

static void target_observed(unsigned int vcpu, void *userdata)
{
    BranchSite *site = userdata;
    struct qemu_plugin_register *handle;
    GByteArray *buf;
    uint64_t target = 0;
    uint64_t slot;
    size_t i;
    if (vcpu >= MAX_VCPUS || site->reg < 0 || site->reg > 30) {
        __atomic_fetch_add(&untracked_vcpu_events, 1, __ATOMIC_RELAXED);
        return;
    }
    qemu_plugin_u64_set((qemu_plugin_u64){
        target_sample_score, site->sample_slot * sizeof(uint64_t)}, vcpu, 0);
    handle = x_registers[vcpu][site->reg];
    buf = register_values[vcpu];
    if (!handle || !buf || qemu_plugin_read_register(handle, buf) <= 0 || buf->len == 0) {
        __atomic_fetch_add(&target_read_failures, 1, __ATOMIC_RELAXED);
        return;
    }
    for (i = 0; i < buf->len && i < sizeof(target); i++) {
        target |= (uint64_t)buf->data[i] << (i * 8);
    }
    slot = hash_target(site->id, site->pc, target, vcpu);
    g_mutex_lock(&target_lock);
    for (i = 0; i < TARGET_TABLE_CAPACITY; i++) {
        TargetRow *row = &target_rows[(slot + i) & (TARGET_TABLE_CAPACITY - 1U)];
        if (!row->used) {
            row->used = true;
            row->site_id = site->id;
            row->source = site->pc;
            row->target = target;
            row->vcpu = vcpu;
            row->count = 1;
            g_mutex_unlock(&target_lock);
            return;
        }
        if (row->site_id == site->id && row->source == site->pc && row->target == target && row->vcpu == vcpu) {
            row->count++;
            g_mutex_unlock(&target_lock);
            return;
        }
    }
    target_drops++;
    g_mutex_unlock(&target_lock);
}

static void register_vcpu_init(qemu_plugin_id_t id, unsigned int vcpu_index)
{
    guint i;
    (void)id;
    if (vcpu_index >= MAX_VCPUS) {
        __atomic_fetch_add(&untracked_vcpu_events, 1, __ATOMIC_RELAXED);
        return;
    }
    vcpu_seen[vcpu_index] = true;
    registers[vcpu_index] = qemu_plugin_get_registers();
    register_values[vcpu_index] = g_byte_array_new();
    if (registers[vcpu_index]) {
        for (i = 0; i < registers[vcpu_index]->len; i++) {
            qemu_plugin_reg_descriptor *desc = &g_array_index(registers[vcpu_index], qemu_plugin_reg_descriptor, i);
            int index = parse_x_register(desc->name);
            if (index >= 0) {
                x_registers[vcpu_index][index] = desc->handle;
            }
        }
    }
    g_mutex_lock(&records_lock);
    vcpu_count++;
    g_mutex_unlock(&records_lock);
}

static void tb_translate(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    TbRecord *r = g_new0(TbRecord, 1);
    size_t n = qemu_plugin_tb_n_insns(tb);
    size_t i;
    (void)id;
    r->pc = qemu_plugin_tb_vaddr(tb);
    r->insns = n > UINT32_MAX ? UINT32_MAX : (uint32_t)n;
    r->exec_score = qemu_plugin_scoreboard_new(sizeof(uint64_t));
    for (i = 0; i < n; i++) {
        struct qemu_plugin_insn *insn = qemu_plugin_tb_get_insn(tb, i);
        uint32_t word = 0;
        int reg;
        enum BranchKind branch;
        if (qemu_plugin_insn_data(insn, &word, sizeof(word)) != sizeof(word)) {
            r->unsupported++;
            continue;
        }
        if (tier2_supported(word)) {
            r->supported++;
        } else {
            r->unsupported++;
        }
        branch = classify_branch(word, &reg);
        if (branch >= BR_DIRECT) {
            qemu_plugin_register_vcpu_insn_exec_inline_per_vcpu(
                insn, QEMU_PLUGIN_INLINE_ADD_U64,
                qemu_plugin_scoreboard_u64(branch_scores[branch]), 1);
            if (branch == BR_INDIRECT || branch == BR_INDIRECT_CALL || branch == BR_RETURN) {
                g_mutex_lock(&records_lock);
                if (target_collection_enabled && next_branch_site_id < MAX_TARGET_SITES) {
                    BranchSite *site = g_new0(BranchSite, 1);
                    qemu_plugin_u64 sample_entry;
                    qemu_plugin_u64 exec_entry;
                    site->pc = qemu_plugin_insn_vaddr(insn);
                    site->kind = branch;
                    site->reg = reg;
                    site->id = ++next_branch_site_id;
                    site->sample_slot = (uint32_t)(site->id - 1);
                    site->next = branch_sites;
                    branch_sites = site;
                    sample_entry = (qemu_plugin_u64){target_sample_score,
                                                     site->sample_slot * sizeof(uint64_t)};
                    exec_entry = (qemu_plugin_u64){target_site_exec_score,
                                                   site->sample_slot * sizeof(uint64_t)};
                    qemu_plugin_register_vcpu_insn_exec_inline_per_vcpu(
                        insn, QEMU_PLUGIN_INLINE_ADD_U64, sample_entry, 1);
                    qemu_plugin_register_vcpu_insn_exec_inline_per_vcpu(
                        insn, QEMU_PLUGIN_INLINE_ADD_U64, exec_entry, 1);
                    qemu_plugin_register_vcpu_insn_exec_cond_cb(
                        insn, target_observed, QEMU_PLUGIN_CB_R_REGS,
                        QEMU_PLUGIN_COND_EQ, sample_entry, target_sample, site);
                    translated_branch_sites++;
                } else if (target_collection_enabled) {
                    target_site_drops++;
                }
                g_mutex_unlock(&records_lock);
            }
        } else if (looks_simd(word)) {
            r->static_kind[ST_SIMD]++;
        } else if (looks_memory(word)) {
            r->static_kind[ST_MEMORY]++;
        } else {
            r->static_kind[ST_SCALAR]++;
        }
    }
    g_mutex_lock(&records_lock);
    if (next_tb_id < MAX_TB_RECORDS) {
        r->id = ++next_tb_id;
        r->next = records;
        records = r;
        translated++;
        translation_insns += r->insns;
        g_mutex_unlock(&records_lock);
        qemu_plugin_register_vcpu_tb_exec_inline_per_vcpu(
            tb, QEMU_PLUGIN_INLINE_ADD_U64,
            qemu_plugin_scoreboard_u64(r->exec_score), 1);
    } else {
        translation_record_drops++;
        g_mutex_unlock(&records_lock);
        qemu_plugin_scoreboard_free(r->exec_score);
        g_free(r);
    }
}

static void expand_path(char **out_path)
{
    char *src = out_template;
    GString *expanded = g_string_new(NULL);
    char pid_text[32];
    snprintf(pid_text, sizeof(pid_text), "%ld", (long)getpid());
    while (*src) {
        if (src[0] == '%' && src[1] == 'p') {
            g_string_append(expanded, pid_text);
            src += 2;
        } else if (src[0] == '%' && src[1] == 'u') {
            g_string_append(expanded, profile_id);
            src += 2;
        } else {
            g_string_append_c(expanded, *src++);
        }
    }
    g_string_append_printf(expanded, ".%s", profile_id);
    *out_path = g_string_free(expanded, FALSE);
}

static uint64_t scoreboard_count(struct qemu_plugin_scoreboard *score, unsigned int vcpu)
{
    uint64_t *value;
    if (vcpu >= MAX_VCPUS || !vcpu_seen[vcpu] || !score) {
        return 0;
    }
    value = qemu_plugin_scoreboard_find(score, vcpu);
    return value ? *value : 0;
}

static void finish(qemu_plugin_id_t id, void *userdata)
{
    TbRecord *r;
    BranchSite *site;
    char *path;
    char *partial;
    FILE *stream;
    unsigned int vcpu;
    struct timespec finish_time;
    uint64_t finish_nonce = 0;
    (void)id;
    (void)userdata;
    if (!out_template) {
        return;
    }
    clock_gettime(CLOCK_MONOTONIC, &finish_time);
    if (getrandom(&finish_nonce, sizeof(finish_nonce), GRND_NONBLOCK) < 0) {
        finish_nonce = 0;
    }
    g_snprintf(profile_id, sizeof(profile_id), "%ld-%llx-%llx", (long)getpid(),
               (unsigned long long)finish_time.tv_nsec, (unsigned long long)finish_nonce);
    expand_path(&path);
    partial = g_strconcat(path, ".partial", NULL);
    stream = fopen(partial, "w");
    if (!stream) {
        g_free(path);
        g_free(partial);
        return;
    }
    setvbuf(stream, NULL, _IOFBF, 1U << 20);
    fprintf(stream, "{\"type\":\"meta\",\"schema\":2,\"pid\":%ld,\"profile_id\":\"%s\",\"window\":\"%s\",\"mode\":\"inline TB/branch counts with optional conditional target samples\",\"target_collection_enabled\":%s,\"target_sample_every\":%u,\"target_table_capacity\":%u,\"max_tb_records\":%u,\"max_target_sites\":%u,\"fork_state_isolation\":\"not implemented; child counters can include inherited parent state\",\"translated_tb_instances\":\"%" PRIu64 "\",\"translated_guest_instructions\":\"%" PRIu64 "\",\"translated_branch_sites\":\"%" PRIu64 "\",\"vcpu_init_events\":\"%" PRIu64 "\",\"target_drops\":\"%" PRIu64 "\",\"target_site_drops\":\"%" PRIu64 "\",\"translation_record_drops\":\"%" PRIu64 "\",\"target_read_failures\":\"%" PRIu64 "\",\"untracked_vcpu_events\":\"%" PRIu64 "\",\"target_semantics\":\"sampled BR/BLR/RET source register value\",\"return_prediction_semantics\":\"per-site sampled target distribution; no predictor accuracy claim\"}\n", (long)getpid(), profile_id, window_label, target_collection_enabled ? "true" : "false", target_sample, TARGET_TABLE_CAPACITY, MAX_TB_RECORDS, MAX_TARGET_SITES, translated, translation_insns, translated_branch_sites, vcpu_count, target_drops, target_site_drops, translation_record_drops, target_read_failures, untracked_vcpu_events);
    for (r = records; r; r = r->next) {
        for (vcpu = 0; vcpu < MAX_VCPUS; vcpu++) {
            if (!vcpu_seen[vcpu]) {
                continue;
            }
            uint64_t count = scoreboard_count(r->exec_score, vcpu);
            if (count) {
                fprintf(stream, "{\"type\":\"tb\",\"pid\":%ld,\"profile_id\":\"%s\",\"tb_id\":\"%" PRIu64 "\",\"vcpu_index\":%u,\"pc\":\"0x%" PRIx64 "\",\"insns\":%u,\"tier2_supported_proxy\":%u,\"tier2_unsupported_proxy\":%u,\"static_scalar\":%u,\"static_simd\":%u,\"static_memory\":%u,\"executions\":\"%" PRIu64 "\"}\n", (long)getpid(), profile_id, r->id, vcpu, r->pc, r->insns, r->supported, r->unsupported, r->static_kind[ST_SCALAR], r->static_kind[ST_SIMD], r->static_kind[ST_MEMORY], count);
            }
        }
    }
    for (site = branch_sites; site; site = site->next) {
        for (vcpu = 0; vcpu < MAX_VCPUS; vcpu++) {
            if (!vcpu_seen[vcpu]) {
                continue;
            }
            TargetSiteScores *counts = qemu_plugin_scoreboard_find(target_site_exec_score, vcpu);
            uint64_t count = counts ? counts->count[site->sample_slot] : 0;
            if (count) {
                fprintf(stream, "{\"type\":\"branch_site\",\"pid\":%ld,\"profile_id\":\"%s\",\"site_id\":\"%" PRIu64 "\",\"vcpu_index\":%u,\"source_pc\":\"0x%" PRIx64 "\",\"kind\":%u,\"executions\":\"%" PRIu64 "\"}\n", (long)getpid(), profile_id, site->id, vcpu, site->pc, site->kind, count);
            }
        }
    }
    for (vcpu = 0; vcpu < BR_KIND_COUNT; vcpu++) {
        struct qemu_plugin_scoreboard *score = branch_scores[vcpu];
        for (unsigned int v = 0; v < MAX_VCPUS; v++) {
            uint64_t count = scoreboard_count(score, v);
            if (count) {
                fprintf(stream, "{\"type\":\"branch\",\"pid\":%ld,\"profile_id\":\"%s\",\"vcpu_index\":%u,\"kind\":%u,\"executions\":\"%" PRIu64 "\"}\n", (long)getpid(), profile_id, v, vcpu, count);
            }
        }
    }
    g_mutex_lock(&target_lock);
    for (size_t i = 0; i < TARGET_TABLE_CAPACITY; i++) {
        TargetRow *row = &target_rows[i];
        if (row->used) {
            fprintf(stream, "{\"type\":\"target\",\"pid\":%ld,\"profile_id\":\"%s\",\"site_id\":\"%" PRIu64 "\",\"vcpu_index\":%u,\"source_pc\":\"0x%" PRIx64 "\",\"target_pc\":\"0x%" PRIx64 "\",\"count\":\"%" PRIu64 "\"}\n", (long)getpid(), profile_id, row->site_id, row->vcpu, row->source, row->target, row->count);
        }
    }
    g_mutex_unlock(&target_lock);
    if (fclose(stream) == 0) {
        (void)rename(partial, path);
    }
    g_free(path);
    g_free(partial);
    out_template = NULL;
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
    const qemu_info_t *info, int argc, char **argv)
{
    const char *path = NULL;
    struct timespec ts;
    uint64_t nonce = 0;
    int i;
    (void)info;
    for (i = 0; i < argc; i++) {
        if (g_str_has_prefix(argv[i], "out=")) {
            path = argv[i] + 4;
        } else if (g_str_has_prefix(argv[i], "window=")) {
            g_strlcpy(window_label, argv[i] + 7, sizeof(window_label));
            for (char *p = window_label; *p; p++) {
                if (!g_ascii_isalnum(*p) && *p != '_' && *p != '-' && *p != '.') {
                    *p = '_';
                }
            }
        } else if (g_str_has_prefix(argv[i], "target_sample=")) {
            target_sample = (unsigned int)MAX(1, atoi(argv[i] + 14));
            target_collection_enabled = true;
        } else if (g_str_has_prefix(argv[i], "targets=")) {
            bool enabled = false;
            if (!qemu_plugin_bool_parse("targets", argv[i] + 8, &enabled)) {
                return -1;
            }
            target_collection_enabled = enabled;
        }
    }
    if (!path || !*path) {
        return -1;
    }
    out_template = g_strdup(path);
    clock_gettime(CLOCK_MONOTONIC, &ts);
    if (getrandom(&nonce, sizeof(nonce), GRND_NONBLOCK) < 0) {
        nonce = 0;
    }
    g_snprintf(profile_id, sizeof(profile_id), "%ld-%llx-%llx", (long)getpid(),
               (unsigned long long)ts.tv_nsec, (unsigned long long)nonce);
    for (i = 0; i < BR_KIND_COUNT; i++) {
        branch_scores[i] = qemu_plugin_scoreboard_new(sizeof(uint64_t));
    }
    if (target_collection_enabled) {
        target_sample_score = qemu_plugin_scoreboard_new(sizeof(TargetSiteScores));
        target_site_exec_score = qemu_plugin_scoreboard_new(sizeof(TargetSiteScores));
    }
    qemu_plugin_register_vcpu_tb_trans_cb(id, tb_translate);
    qemu_plugin_register_vcpu_init_cb(id, register_vcpu_init);
    qemu_plugin_register_atexit_cb(id, finish, NULL);
    return 0;
}

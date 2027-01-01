#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Aggregate validated QEMU F1.6 profile JSONL files.

Only address/count/classification metadata is accepted; guest bytes and
firmware-derived disassembly are neither emitted nor required.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

BRANCH_KINDS = {
    0: "direct_branch",
    1: "direct_call",
    2: "conditional",
    3: "indirect_branch",
    4: "indirect_call",
    5: "return",
}


def nonnegative_int(value: object, context: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{context}: boolean is not an integer counter")
    if isinstance(value, int):
        result = value
    elif isinstance(value, str) and value.isdecimal():
        result = int(value)
    else:
        raise ValueError(f"{context}: invalid nonnegative integer {value!r}")
    if result < 0:
        raise ValueError(f"{context}: negative counter")
    return result


def load_profile(path: Path) -> tuple[dict, list[dict]]:
    meta = None
    rows: list[dict] = []
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if not line.endswith("\n"):
                raise ValueError(f"{path}:{number}: truncated final JSONL record")
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{number}: invalid JSON: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{number}: record must be an object")
            if row.get("type") == "meta":
                if meta is not None:
                    raise ValueError(f"{path}:{number}: duplicate metadata row")
                meta = row
            elif row.get("type") in {"tb", "branch", "branch_site", "target"}:
                rows.append(row)
            else:
                raise ValueError(f"{path}:{number}: unknown record type")
    if meta is None or meta.get("schema") != 2:
        raise ValueError(f"{path}: missing or unsupported schema-2 metadata")
    if not isinstance(meta.get("profile_id"), str) or not meta["profile_id"]:
        raise ValueError(f"{path}: missing process-generation profile_id")
    if not rows:
        raise ValueError(f"{path}: no execution records; activation unproven")
    if not any(row.get("type") == "tb" for row in rows):
        raise ValueError(f"{path}: no executed TB counters; activation unproven")
    pid = nonnegative_int(meta.get("pid"), f"{path}: metadata pid")
    for number, row in enumerate(rows, 1):
        if nonnegative_int(row.get("pid"), f"{path}: record {number} pid") != pid:
            raise ValueError(f"{path}: record pid differs from metadata")
        if row.get("profile_id") != meta["profile_id"]:
            raise ValueError(f"{path}: record profile_id differs from metadata")
    return meta, rows


def summarize(paths: list[Path]) -> dict:
    if len({str(path.resolve()) for path in paths}) != len(paths):
        raise ValueError("duplicate profile path supplied")
    profiles = [load_profile(p) for p in paths]
    ids = [meta["profile_id"] for meta, _ in profiles]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate process-generation profile_id; possible PID reuse/copy")

    blocks_by_pc: dict[tuple[str, str], int] = defaultdict(int)
    dynamic_instructions = 0
    supported_instructions = 0
    unsupported_instructions = 0
    branch_counts: dict[tuple[str, int, int], int] = defaultdict(int)
    branch_site_counts: dict[tuple[str, int, int, str], int] = defaultdict(int)
    branch_site_info: dict[tuple[str, int, str], tuple[int, str, int]] = {}
    targets: dict[tuple[str, int, str, str], int] = defaultdict(int)
    target_site_sampled: dict[tuple[str, int, str], int] = defaultdict(int)
    target_site_source: dict[tuple[str, int, str], str] = {}
    tb_instances: set[tuple[str, str, int]] = set()
    all_windows = set()
    profile_results = []

    for meta, rows in profiles:
        generation = str(meta["profile_id"])
        all_windows.add(meta.get("window", "unknown"))
        branch_site_seen = set()
        target_seen = set()
        tb_seen = set()
        branch_seen = set()
        for index, row in enumerate(rows, 1):
            kind = row["type"]
            if kind == "tb":
                tbid = str(row.get("tb_id", ""))
                vcpu = nonnegative_int(row.get("vcpu_index"), f"{generation} tb row {index} vcpu_index")
                if not tbid:
                    raise ValueError(f"{generation} tb row {index}: missing tb_id")
                key = (generation, tbid, vcpu)
                if key in tb_seen:
                    raise ValueError(f"{generation}: duplicate TB translation instance/vCPU row")
                tb_seen.add(key)
                pc = str(row.get("pc", ""))
                if not pc.startswith("0x"):
                    raise ValueError(f"{generation} TB row {index}: invalid PC")
                insns = nonnegative_int(row.get("insns"), f"{generation} TB row {index} insns")
                count = nonnegative_int(row.get("executions"), f"{generation} TB row {index} executions")
                supported = nonnegative_int(row.get("tier2_supported_proxy"), f"{generation} TB row {index} supported")
                unsupported = nonnegative_int(row.get("tier2_unsupported_proxy"), f"{generation} TB row {index} unsupported")
                if count == 0 or supported + unsupported != insns:
                    raise ValueError(f"{generation} TB row {index}: inconsistent or zero execution/classification")
                for field in ("static_scalar", "static_simd", "static_memory"):
                    nonnegative_int(row.get(field), f"{generation} TB row {index} {field}")
                blocks_by_pc[(generation, pc)] += count
                dynamic_instructions += count * insns
                supported_instructions += count * supported
                unsupported_instructions += count * unsupported
                tb_instances.add((generation, tbid, vcpu))
            elif kind == "branch":
                vcpu = nonnegative_int(row.get("vcpu_index"), f"{generation} branch row {index} vcpu_index")
                branch_kind = nonnegative_int(row.get("kind"), f"{generation} branch row {index} kind")
                if branch_kind not in BRANCH_KINDS:
                    raise ValueError(f"{generation} branch row {index}: unknown branch kind")
                branch_key = (generation, vcpu, branch_kind)
                if branch_key in branch_seen:
                    raise ValueError(f"{generation}: duplicate branch counter row")
                branch_seen.add(branch_key)
                count = nonnegative_int(row.get("executions"), f"{generation} branch row {index} executions")
                branch_counts[(generation, vcpu, branch_kind)] += count
            elif kind == "branch_site":
                vcpu = nonnegative_int(row.get("vcpu_index"), f"{generation} branch_site row {index} vcpu_index")
                source = str(row.get("source_pc", ""))
                site_id = str(row.get("site_id", ""))
                branch_kind = nonnegative_int(row.get("kind"), f"{generation} branch_site row {index} kind")
                count = nonnegative_int(row.get("executions"), f"{generation} branch_site row {index} executions")
                if branch_kind not in BRANCH_KINDS or not source.startswith("0x") or not site_id:
                    raise ValueError(f"{generation} branch_site row {index}: invalid site")
                site_key = (generation, vcpu, site_id)
                if site_key in branch_site_seen:
                    raise ValueError(f"{generation}: duplicate branch_site row")
                branch_site_seen.add(site_key)
                branch_site_counts[(generation, vcpu, branch_kind, source)] += count
                branch_site_info[(generation, vcpu, site_id)] = (branch_kind, source, count)
            elif kind == "target":
                vcpu = nonnegative_int(row.get("vcpu_index"), f"{generation} target row {index} vcpu_index")
                source = str(row.get("source_pc", ""))
                target = str(row.get("target_pc", ""))
                site_id = str(row.get("site_id", ""))
                count = nonnegative_int(row.get("count"), f"{generation} target row {index} count")
                if not source.startswith("0x") or not target.startswith("0x") or not site_id or count == 0:
                    raise ValueError(f"{generation} target row {index}: invalid target record")
                target_key = (generation, vcpu, site_id, target)
                if target_key in target_seen:
                    raise ValueError(f"{generation}: duplicate target row")
                target_seen.add(target_key)
                targets[target_key] = count
                target_site_sampled[(generation, vcpu, site_id)] += count
                target_site_source[(generation, vcpu, site_id)] = source

        for required in ("translated_tb_instances", "translated_guest_instructions", "translated_branch_sites",
                         "vcpu_init_events", "target_drops", "target_site_drops", "translation_record_drops",
                         "target_read_failures", "untracked_vcpu_events",
                         "target_sample_every"):
            nonnegative_int(meta.get(required), f"{generation} metadata {required}")
        if not isinstance(meta.get("target_collection_enabled"), bool):
            raise ValueError(f"{generation}: invalid target_collection_enabled flag")
        profile_results.append({
            "profile_id": generation,
            "pid": nonnegative_int(meta["pid"], f"{generation} pid"),
            "window": meta.get("window", "unknown"),
            "fork_state_isolation": meta.get("fork_state_isolation", "unspecified"),
            "qemu_vcpu_init_events": nonnegative_int(meta["vcpu_init_events"], f"{generation} vcpu count"),
            "target_drops": nonnegative_int(meta["target_drops"], f"{generation} target drops"),
            "target_site_drops": nonnegative_int(meta["target_site_drops"], f"{generation} target site drops"),
            "translation_record_drops": nonnegative_int(meta["translation_record_drops"], f"{generation} translation record drops"),
            "target_read_failures": nonnegative_int(meta["target_read_failures"], f"{generation} target read failures"),
            "untracked_vcpu_events": nonnegative_int(meta["untracked_vcpu_events"], f"{generation} untracked events"),
            "target_sample_every": nonnegative_int(meta["target_sample_every"], f"{generation} target sample every"),
        })

    hotness = sorted(blocks_by_pc.values(), reverse=True)
    total_tb_entries = sum(hotness)
    site_target_counts: dict[tuple[str, int, str], list[int]] = defaultdict(list)
    site_target_branch_kind: dict[tuple[str, int, str], int] = {}
    site_target_source: dict[tuple[str, int, str], str] = {}
    for (generation, vcpu, site_id, target), count in targets.items():
        key = (generation, vcpu, site_id)
        if key not in branch_site_info:
            raise ValueError(f"{generation}: sampled target site {site_id} has no matching branch-site record")
        kind, source, executions = branch_site_info[key]
        if kind not in (3, 4, 5) or source == "":
            raise ValueError(f"{generation}: sampled target linked to non-indirect branch site")
        if target_site_source[key] != source:
            raise ValueError(f"{generation}: sampled target source PC disagrees with branch site")
        site_sampled_total = target_site_sampled[key]
        if site_sampled_total > executions:
            raise ValueError(f"{generation}: sampled target total exceeds branch-site executions")
        site_target_counts[key].append(count)
        site_target_branch_kind[key] = kind
        site_target_source[key] = source
    per_profile_target_enabled = {str(m["profile_id"]): m["target_collection_enabled"] for m, _ in profiles}
    per_profile_target_site_drops = {str(m["profile_id"]): nonnegative_int(m["target_site_drops"], "target site drops") for m, _ in profiles}
    for (generation, vcpu, kind), count in branch_counts.items():
        if kind not in (3, 4, 5) or not per_profile_target_enabled[generation] or per_profile_target_site_drops[generation] > 0:
            continue
        observed = sum(n for (g, v, k, _), n in branch_site_counts.items()
                       if g == generation and v == vcpu and k == kind)
        if count != observed:
            raise ValueError(f"{generation}: exact branch/site count mismatch for {BRANCH_KINDS[kind]}")
    by_branch_name = {}
    for branch_kind, label in BRANCH_KINDS.items():
        by_branch_name[label] = sum(count for (_, _, kind), count in branch_counts.items() if kind == branch_kind)
    target_sites = []
    return_sites = []
    for key, counts in site_target_counts.items():
        distribution = sorted(counts, reverse=True)
        sampled = sum(distribution)
        kind = site_target_branch_kind[key]
        site_executions = branch_site_info[key][2]
        entry = {"profile_id": key[0], "vcpu_index": key[1], "site_id": key[2],
                 "source_pc": site_target_source[key],
                 "branch_kind": BRANCH_KINDS[kind], "site_executions": site_executions,
                 "distinct_observed_targets": len(distribution), "sampled_target_events": sampled,
                 "top1_share": distribution[0] / sampled,
                 "top2_share": sum(distribution[:2]) / sampled,
                 "top4_share": sum(distribution[:4]) / sampled}
        target_sites.append(entry)
        if site_target_branch_kind.get(key) == 5:
            return_sites.append(entry)

    targets_by_kind = {"indirect_branch_sites": 0, "indirect_call_sites": 0, "return_sites": 0}
    for kind in site_target_branch_kind.values():
        if kind == 3:
            targets_by_kind["indirect_branch_sites"] += 1
        elif kind == 4:
            targets_by_kind["indirect_call_sites"] += 1
        elif kind == 5:
            targets_by_kind["return_sites"] += 1

    drop_report = {
        "translation_record_drops": sum(p["translation_record_drops"] for p in profile_results),
        "target_site_drops": sum(p["target_site_drops"] for p in profile_results),
        "target_hash_table_drops": sum(p["target_drops"] for p in profile_results),
        "register_read_failures": sum(p["target_read_failures"] for p in profile_results),
        "untracked_vcpu_events": sum(p["untracked_vcpu_events"] for p in profile_results),
    }
    confidence = "medium for inline block and branch counts; low for eligibility proxy"
    if any(drop_report.values()):
        confidence = "low: one or more bounded profiler tables/counters dropped records"
    return {
        "schema": 2,
        "profile_files": [str(p) for p in paths],
        "process_generations": profile_results,
        "windows": sorted(all_windows),
        "translated_tb_instances": sum(nonnegative_int(m["translated_tb_instances"], "translated TB instances") for m, _ in profiles),
        "executed_tb_translation_instances": len(tb_instances),
        "executed_tb_addresses_by_generation": len(blocks_by_pc),
        "tb_entries": total_tb_entries,
        "dynamic_instruction_estimate": dynamic_instructions,
        "tier2_eligibility_proxy": {
            "supported_instruction_estimate": supported_instructions,
            "unsupported_instruction_estimate": unsupported_instructions,
            "supported_share": supported_instructions / dynamic_instructions if dynamic_instructions else 0.0,
            "unsupported_share": unsupported_instructions / dynamic_instructions if dynamic_instructions else 0.0,
            "confidence": "screening proxy from current F1 lifter opcode masks; not proof a region compiles",
        },
        "branch_mix_exact_inline_counts": by_branch_name,
        "target_diversity_sample": {
            "source_sites_with_targets": len(target_sites),
            "sites_by_kind": targets_by_kind,
            "mean_distinct_targets_per_observed_site": statistics.mean([s["distinct_observed_targets"] for s in target_sites]) if target_sites else 0.0,
            "return_sites": return_sites,
            "sites": target_sites,
            "top_shares_are_sample_observations_only": True,
            "target_observation": "source register sampled at BR/BLR/RET; count is sampled when target_sample_every > 1",
        },
        "reuse": {
            "mean_entries_per_address": total_tb_entries / len(blocks_by_pc) if blocks_by_pc else 0.0,
            "median_entries_per_address": statistics.median(hotness) if hotness else 0.0,
            "top_1_entry_share": sum(hotness[:1]) / total_tb_entries if total_tb_entries else 0.0,
            "top_2_entry_share": sum(hotness[:2]) / total_tb_entries if total_tb_entries else 0.0,
            "top_4_entry_share": sum(hotness[:4]) / total_tb_entries if total_tb_entries else 0.0,
        },
        "profiler_drops": drop_report,
        "cache_invalidation_and_tb_drop_coverage": "unavailable: QEMU plugin API does not report TB invalidation/flush loss; explicit target-table drop counters are in process_generations",
        "per_vcpu_identity": "QEMU vCPU index only; not host TID unless separately mapped",
        "instruction_count_semantics": "estimated as dynamic TB entry count times static TB instruction length; can overcount instructions skipped by faults or interruption exits inside a TB",
        "confidence": confidence,
        "sampling_limitation": "every-N target sampling is deterministic and can alias periodic branch patterns; top shares describe observed samples, with no unbiased population or confidence interval claim",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles", nargs="+", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        report = summarize(args.profiles)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"profile error: {exc}", file=sys.stderr)
        return 2
    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

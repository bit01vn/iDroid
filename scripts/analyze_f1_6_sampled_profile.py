#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate and summarize isolated F1.6 renewal-sampler JSONL profiles.

Reports sampled TB-entry mix and edge observations. It does not derive
critical-path seconds, retired instructions, or IID confidence intervals.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

BRANCH_KINDS = {-1: "none", 0: "direct_branch", 1: "direct_call",
                2: "conditional", 3: "indirect_branch", 4: "indirect_call", 5: "return"}


def uint(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{where}: expected a nonnegative JSON integer")
    return value


def sint(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{where}: expected a JSON integer")
    return value


def boolean(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{where}: expected a JSON boolean")
    return value


def hex_address(value: Any, where: str) -> int:
    if not isinstance(value, str) or not value.startswith("0x") or len(value) < 3:
        raise ValueError(f"{where}: expected a hexadecimal address string")
    if any(c not in "0123456789abcdefABCDEF" for c in value[2:]):
        raise ValueError(f"{where}: invalid hexadecimal address")
    address = int(value[2:], 16)
    if address >= 1 << 64:
        raise ValueError(f"{where}: address exceeds 64 bits")
    return address


def required(row: dict[str, Any], keys: tuple[str, ...], where: str) -> None:
    missing = [key for key in keys if key not in row]
    if missing:
        raise ValueError(f"{where}: missing required field(s): {', '.join(missing)}")


def read_jsonl(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    meta: dict[str, Any] | None = None
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            if not line.endswith("\n"):
                raise ValueError(f"{path}:{line_no}: truncated JSONL record (missing newline)")
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_no}: record must be a JSON object")
            if row.get("type") == "meta":
                if meta is not None or rows:
                    raise ValueError(f"{path}:{line_no}: metadata must appear once, before data rows")
                meta = row
            elif row.get("type") in {"thread", "sample"}:
                if meta is None:
                    raise ValueError(f"{path}:{line_no}: data row precedes metadata")
                rows.append(row)
            else:
                raise ValueError(f"{path}:{line_no}: unknown record type")
    if meta is None:
        raise ValueError(f"{path}: missing metadata record")
    return meta, rows


META_UINTS = ("pid", "start_ns", "end_ns", "period", "seed", "fork_generation",
              "samples_attempted", "samples_retained", "samples_dropped", "translation_records",
              "inherited_translation_records", "translation_record_drops", "untracked_callbacks",
              "thread_archive_drops")
THREAD_UINTS = ("vcpu", "tid", "thread_epoch", "init_ns", "end_ns", "initial_residual",
                "completed_entries", "scheduled_gap", "remaining", "total_tb_entries",
                "main_samples", "callbacks", "discontinuities")
SAMPLE_UINTS = ("sequence", "time_ns", "vcpu", "tid", "thread_epoch", "ordinal", "tb_id",
                "insns", "supported")


def validate_profile(path: Path) -> dict[str, Any]:
    meta, rows = read_jsonl(path)
    where = str(path)
    required(meta, ("schema", *META_UINTS, "fork_hook", "unsafe_inherited_state"),
             f"{where}: metadata")
    if meta["schema"] != "f1_6_sampled.v1":
        raise ValueError(f"{where}: unsupported schema {meta['schema']!r}")
    for field in META_UINTS:
        meta[field] = uint(meta[field], f"{where}: metadata {field}")
    meta["fork_hook"] = boolean(meta["fork_hook"], f"{where}: metadata fork_hook")
    meta["unsafe_inherited_state"] = boolean(meta["unsafe_inherited_state"],
                                             f"{where}: metadata unsafe_inherited_state")
    if meta["unsafe_inherited_state"]:
        raise ValueError(f"{where}: unsafe_inherited_state is true; profile cannot be analyzed")
    if meta["fork_generation"] and not meta["fork_hook"]:
        raise ValueError(f"{where}: nonzero fork_generation without fork hook")
    if meta["end_ns"] < meta["start_ns"]:
        raise ValueError(f"{where}: metadata end_ns precedes start_ns")
    if meta["inherited_translation_records"] > meta["translation_records"]:
        raise ValueError(f"{where}: inherited translation count exceeds total translation count")
    if meta["period"] < 4 or meta["period"] % 2:
        raise ValueError(f"{where}: period must be an even integer of at least 4")
    if meta["samples_retained"] + meta["samples_dropped"] != meta["samples_attempted"]:
        raise ValueError(f"{where}: sample attempted/retained/dropped counts do not reconcile")

    threads: dict[tuple[int, int, int], dict[str, Any]] = {}
    epochs: set[int] = set()
    samples: list[dict[str, Any]] = []
    for index, row in enumerate(rows, 1):
        context = f"{where}: row {index}"
        if row["type"] == "thread":
            required(row, ("type", *THREAD_UINTS, "counter_valid"), context)
            item = dict(row)
            for field in THREAD_UINTS:
                item[field] = uint(item[field], f"{context} {field}")
            item["counter_valid"] = boolean(item["counter_valid"], f"{context} counter_valid")
            key = (item["vcpu"], item["tid"], item["thread_epoch"])
            if key in threads:
                raise ValueError(f"{context}: duplicate thread identity")
            if item["thread_epoch"] == 0 or item["tid"] == 0:
                raise ValueError(f"{context}: thread epoch and TID must be positive")
            if item["thread_epoch"] in epochs:
                raise ValueError(f"{context}: duplicate thread_epoch")
            epochs.add(item["thread_epoch"])
            if item["end_ns"] < item["init_ns"]:
                raise ValueError(f"{context}: end_ns precedes init_ns")
            if item["init_ns"] < meta["start_ns"] or item["end_ns"] > meta["end_ns"]:
                raise ValueError(f"{context}: thread lifetime lies outside profile bounds")
            if item["initial_residual"] == 0 or item["scheduled_gap"] == 0:
                raise ValueError(f"{context}: sampler gap must be positive")
            min_draw = meta["period"] // 2
            max_draw = meta["period"] + meta["period"] // 2
            if item["initial_residual"] > max_draw:
                raise ValueError(f"{context}: initial residual exceeds renewal-gap range")
            if item["scheduled_gap"] != 1 and not (min_draw - 1 <= item["scheduled_gap"] <= max_draw - 1):
                raise ValueError(f"{context}: scheduled gap is outside renewal-gap range")
            if item["callbacks"] == 0 and item["scheduled_gap"] != item["initial_residual"]:
                raise ValueError(f"{context}: no-callback thread changed its initial schedule")
            formula_valid = item["remaining"] <= item["scheduled_gap"]
            expected_total = (item["completed_entries"] + item["scheduled_gap"] - item["remaining"]
                              if formula_valid else 0)
            if item["counter_valid"] != formula_valid:
                raise ValueError(f"{context}: counter_valid disagrees with remaining/scheduled_gap")
            if item["total_tb_entries"] != expected_total:
                raise ValueError(f"{context}: total_tb_entries violates reconstruction formula")
            if (item["counter_valid"] and item["callbacks"] and
                    item["completed_entries"] < item["initial_residual"]):
                raise ValueError(f"{context}: completed_entries precedes initial residual")
            allowed_callbacks = {max(0, 2 * item["main_samples"] - 1), 2 * item["main_samples"]}
            if item["callbacks"] not in allowed_callbacks:
                raise ValueError(f"{context}: callback/main-sample counts are inconsistent")
            threads[key] = item
        else:
            required(row, ("type", *SAMPLE_UINTS, "pc", "terminal_branch", "next_pc",
                           "edge_time_ns", "edge_censored", "comm"), context)
            item = dict(row)
            for field in SAMPLE_UINTS:
                item[field] = uint(item[field], f"{context} {field}")
            item["terminal_branch"] = sint(item["terminal_branch"], f"{context} terminal_branch")
            if item["terminal_branch"] not in BRANCH_KINDS:
                raise ValueError(f"{context}: unknown terminal_branch ID")
            item["pc_value"] = hex_address(item["pc"], f"{context} pc")
            item["next_pc_value"] = hex_address(item["next_pc"], f"{context} next_pc")
            item["edge_censored"] = boolean(item["edge_censored"], f"{context} edge_censored")
            if item["tid"] == 0 or item["thread_epoch"] == 0:
                raise ValueError(f"{context}: TID and thread epoch must be positive")
            if not (meta["start_ns"] <= item["time_ns"] <= meta["end_ns"]):
                raise ValueError(f"{context}: sample timestamp lies outside profile bounds")
            if not isinstance(item["comm"], str):
                raise ValueError(f"{context}: comm must be a string")
            if item["supported"] > item["insns"]:
                raise ValueError(f"{context}: supported exceeds insns")
            if item["tb_id"] == 0 and meta["translation_record_drops"] == 0:
                raise ValueError(f"{context}: unknown TB ID without a recorded translation drop")
            if item["tb_id"] == 0 and (item["insns"] or item["supported"]):
                raise ValueError(f"{context}: unknown TB metadata must have zero instruction counts")
            if (not item["edge_censored"] and
                    (item["tb_id"] == 0 or item["terminal_branch"] < 0)):
                raise ValueError(f"{context}: uncensored edge lacks a known source branch/TB")
            if "pid" in item and uint(item["pid"], f"{context} pid") != meta["pid"]:
                raise ValueError(f"{context}: sample PID differs from metadata PID")
            item["pid"] = meta["pid"]
            item["pid_source"] = "profile_meta"
            item["edge_time_ns"] = uint(item["edge_time_ns"], f"{context} edge_time_ns")
            if not item["edge_censored"] and item["edge_time_ns"] == 0:
                raise ValueError(f"{context}: uncensored edge has no edge timestamp")
            if item["edge_time_ns"] and item["edge_time_ns"] < item["time_ns"]:
                raise ValueError(f"{context}: edge timestamp precedes sample timestamp")
            samples.append(item)

    thread_rows = [row for row in rows if row["type"] == "thread"]
    if len(samples) != meta["samples_retained"]:
        raise ValueError(f"{where}: retained sample count differs from sample rows")
    sequences = [sample["sequence"] for sample in samples]
    if sequences != list(range(1, meta["samples_retained"] + 1)):
        raise ValueError(f"{where}: retained sample sequences must be exactly 1..samples_retained")
    if not thread_rows:
        raise ValueError(f"{where}: missing thread counter rows")

    by_thread: dict[tuple[int, int, int], list[dict[str, Any]]] = defaultdict(list)
    for sample in samples:
        key = (sample["vcpu"], sample["tid"], sample["thread_epoch"])
        if key not in threads:
            if meta["thread_archive_drops"] == 0:
                raise ValueError(f"{where}: sample references an unknown thread identity")
            by_thread[key].append(sample)
            continue
        thread = threads[key]
        if not (thread["init_ns"] <= sample["time_ns"] <= thread["end_ns"]):
            raise ValueError(f"{where}: sample timestamp lies outside its thread lifetime")
        if sample["ordinal"] > thread["total_tb_entries"]:
            raise ValueError(f"{where}: sample ordinal exceeds exact thread TB total")
        if sample["ordinal"] < thread["initial_residual"]:
            raise ValueError(f"{where}: sample ordinal precedes initial residual")
        if sample["edge_time_ns"] and sample["edge_time_ns"] > thread["end_ns"]:
            raise ValueError(f"{where}: edge timestamp lies outside its thread lifetime")
        by_thread[key].append(sample)
    for sequence in by_thread.values():
        ordered = sorted(sequence, key=lambda s: s["time_ns"])
        key = (ordered[0]["vcpu"], ordered[0]["tid"], ordered[0]["thread_epoch"])
        thread = threads.get(key)
        if thread is not None and ordered[0]["ordinal"] != thread["initial_residual"]:
            raise ValueError(f"{where}: first retained sample ordinal differs from initial residual")
        last_time = last_ordinal = -1
        for sample in ordered:
            if sample["time_ns"] < last_time or sample["ordinal"] <= last_ordinal:
                raise ValueError(f"{where}: per-thread sample chronology/ordinal is not increasing")
            if last_ordinal >= 0:
                gap = sample["ordinal"] - last_ordinal
                if not (meta["period"] // 2 <= gap <= meta["period"] + meta["period"] // 2):
                    raise ValueError(f"{where}: per-thread sample ordinal gap is outside renewal range")
            last_time, last_ordinal = sample["time_ns"], sample["ordinal"]
    manifest_samples = sum(thread["main_samples"] for thread in threads.values())
    if meta["thread_archive_drops"] == 0 and manifest_samples != meta["samples_attempted"]:
        raise ValueError(f"{where}: thread main_samples do not reconcile with attempted samples")
    if manifest_samples > meta["samples_attempted"]:
        raise ValueError(f"{where}: thread main_samples exceed attempted samples")
    if meta["thread_archive_drops"] == 0:
        retained_by_thread = Counter((s["vcpu"], s["tid"], s["thread_epoch"]) for s in samples)
        for key, thread in threads.items():
            if retained_by_thread[key] > thread["main_samples"]:
                raise ValueError(f"{where}: retained samples exceed thread main_samples")
            if meta["samples_dropped"] == 0 and retained_by_thread[key] != thread["main_samples"]:
                raise ValueError(f"{where}: thread sample rows do not reconcile with main_samples")

    return {"path": path, "meta": meta, "threads": threads, "samples": samples,
            "orphan_samples": sum(1 for s in samples if
                                  (s["vcpu"], s["tid"], s["thread_epoch"]) not in threads)}


def share_summary(counts: Counter[str], limit: int = 4) -> dict[str, Any]:
    total = sum(counts.values())
    ranked = counts.most_common()
    return {"observed_samples": total, "distinct_values": len(counts),
            "top1_share": sum(v for _, v in ranked[:1]) / total if total else 0.0,
            "top2_share": sum(v for _, v in ranked[:2]) / total if total else 0.0,
            "top4_share": sum(v for _, v in ranked[:4]) / total if total else 0.0,
            "top_values": [{"value": key, "samples": count,
                            "share": count / total if total else 0.0}
                           for key, count in ranked[:limit]]}


def summarize_one(profile: dict[str, Any], start_ns: int | None,
                  end_ns: int | None) -> dict[str, Any]:
    meta = profile["meta"]
    threads = profile["threads"]
    samples = profile["samples"]
    start = meta["start_ns"] if start_ns is None else start_ns
    end = meta["end_ns"] if end_ns is None else end_ns
    selected = [s for s in samples if start <= s["time_ns"] < end]
    total_drops = (meta["samples_dropped"] + meta["translation_record_drops"] +
                   meta["untracked_callbacks"] + meta["thread_archive_drops"])
    counters_valid = all(t["counter_valid"] for t in threads.values())
    exact_total_available = total_drops == 0 and counters_valid and profile["orphan_samples"] == 0
    exact_tb_total = sum(t["total_tb_entries"] for t in threads.values()) if exact_total_available else None
    extrapolation_allowed_by_loss_checks = total_drops == 0 and counters_valid and bool(selected)

    pc_counts: Counter[str] = Counter(s["pc"] for s in selected if s["tb_id"] != 0)
    branch_counts: Counter[str] = Counter(BRANCH_KINDS[s["terminal_branch"]] for s in selected)
    raw_dynamic_insns = sum(s["insns"] for s in selected)
    raw_supported = sum(s["supported"] for s in selected)
    weight = meta["period"] if extrapolation_allowed_by_loss_checks else None

    by_thread: dict[tuple[int, int, int], list[dict[str, Any]]] = defaultdict(list)
    for sample in selected:
        by_thread[(sample["vcpu"], sample["tid"], sample["thread_epoch"])].append(sample)
    thread_strata = []
    for key, thread in sorted(threads.items()):
        group = by_thread.get(key, [])
        times = [s["time_ns"] for s in group]
        count = len(group)
        thread_strata.append({
            "pid": meta["pid"], "pid_source": "profile_meta", "vcpu": key[0],
            "tid": key[1], "thread_epoch": key[2], "samples": count,
            "estimated_tb_entries": count * weight if weight is not None else None,
            "exact_full_thread_tb_entries": thread["total_tb_entries"] if exact_total_available else None,
            "actual_sample_first_ns": min(times) if times else None,
            "actual_sample_last_ns": max(times) if times else None,
        })
    for key, group in sorted(by_thread.items()):
        if key not in threads:
            times = [s["time_ns"] for s in group]
            thread_strata.append({"pid": meta["pid"], "pid_source": "profile_meta",
                                  "vcpu": key[0], "tid": key[1], "thread_epoch": key[2],
                                  "samples": len(group), "estimated_tb_entries": None,
                                  "exact_full_thread_tb_entries": None,
                                  "actual_sample_first_ns": min(times),
                                  "actual_sample_last_ns": max(times),
                                  "thread_manifest_missing": True})

    # A renewal sample carries the main TB timestamp and (when available) a
    # timestamp for its immediate partner TB. Require both endpoints in a
    # requested window; this does not imply retirement or causal timing.
    selected_edge_rows = []
    edge_start_censored = 0
    edge_end_censored = 0
    edge_source_censored = 0
    for sample in samples:
        edge_time = sample["edge_time_ns"]
        if edge_time and sample["time_ns"] < start <= edge_time:
            edge_start_censored += 1
        if edge_time and sample["time_ns"] < end <= edge_time:
            edge_end_censored += 1
        if sample["edge_censored"]:
            if start <= sample["time_ns"] < end:
                edge_source_censored += 1
                if edge_time == 0:
                    edge_end_censored += 1
            elif sample["time_ns"] < start and edge_time == 0:
                edge_start_censored += 1
            continue
        if start <= sample["time_ns"] < end and start <= edge_time < end:
            selected_edge_rows.append(sample)

    edge_target_counts: Counter[str] = Counter(s["next_pc"] for s in selected_edge_rows)
    by_source: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for sample in selected_edge_rows:
        kind = BRANCH_KINDS[sample["terminal_branch"]]
        by_source[(sample["pc"], kind)][sample["next_pc"]] += 1
    edge_sources = [{"source_pc": source, "branch_kind": kind,
                     **share_summary(counts)}
                    for (source, kind), counts in sorted(by_source.items())]

    times = [s["time_ns"] for s in selected]
    observed_effective_period = None
    if exact_total_available:
        full_samples = sum(t["main_samples"] for t in threads.values())
        if full_samples:
            observed_effective_period = exact_tb_total / full_samples

    return {
        "profile": {"path": str(profile["path"]), "pid": meta["pid"],
                    "pid_source": "profile_meta", "start_ns": meta["start_ns"],
                    "end_ns": meta["end_ns"], "fork_generation": meta["fork_generation"]},
        "window": {"start_ns": start, "end_ns": end, "requested": start_ns is not None,
                   "duration_ns": end - start, "actual_sample_first_ns": min(times) if times else None,
                   "actual_sample_last_ns": max(times) if times else None,
                   "actual_sample_span_ns": max(times) - min(times) if times else None,
                   "selected_samples": len(selected)},
        "coverage": {
            "status": "complete" if exact_total_available else "incomplete_or_dropped",
            "exact_full_profile_tb_entries": exact_tb_total,
            "exact_window_tb_entries": None,
            "counter_rows_valid": counters_valid,
            "samples_dropped": meta["samples_dropped"],
            "translation_record_drops": meta["translation_record_drops"],
            "untracked_callbacks": meta["untracked_callbacks"],
            "thread_archive_drops": meta["thread_archive_drops"],
            "orphan_sample_rows": profile["orphan_samples"],
            "retained_sample_prefix_biased": meta["samples_dropped"] > 0,
            "extrapolation_allowed_by_loss_checks": extrapolation_allowed_by_loss_checks,
            "cpu_time_eligible_seconds": None,
            "critical_path_eligible_seconds": None,
        },
        "sampling": {"configured_expected_mean_period_tb_entries": meta["period"],
                     "observed_full_profile_effective_period": observed_effective_period,
                     "sample_weight_tb_entries": weight,
                     "tb_id_semantics": "packed TB metadata shape key; not a unique translation ID",
                     "initial_residual_is_equilibrium": True,
                     "intersample_gaps_are_random_renewal_gaps": True,
                     "statistical_claim": "sample observations only; no IID/binomial confidence interval"},
        "sampled_mix": {
            "raw_sample_count": len(selected),
            "raw_dynamic_instruction_sum": raw_dynamic_insns,
            "raw_supported_instruction_sum": raw_supported,
            "estimated_tb_entries": len(selected) * weight if weight is not None else None,
            "estimated_dynamic_instruction_count": raw_dynamic_insns * weight if weight is not None else None,
            "estimated_supported_instruction_count": raw_supported * weight if weight is not None else None,
            "estimated_unsupported_instruction_count":
                (raw_dynamic_insns - raw_supported) * weight if weight is not None else None,
            "sampled_supported_share": raw_supported / raw_dynamic_insns if raw_dynamic_insns else 0.0,
            "estimated_supported_share": (raw_supported / raw_dynamic_insns
                if raw_dynamic_insns and extrapolation_allowed_by_loss_checks else None),
            "tb_hotness_by_pc": share_summary(pc_counts),
            "terminal_branch_mix": dict(sorted(branch_counts.items())),
            "terminal_branch_mix_estimated_counts":
                ({k: v * weight for k, v in branch_counts.items()} if weight is not None else None),
        },
        "sampled_edges": {
            "observed_uncensored_edges_in_window": len(selected_edge_rows),
            "start_boundary_censored_or_unassignable": edge_start_censored,
            "end_boundary_censored_or_unassignable": edge_end_censored,
            "source_or_discontinuity_censored_edges": edge_source_censored,
            "overall_next_tb_pc_distribution": share_summary(edge_target_counts),
            "by_source_tb_and_branch": edge_sources,
            "edge_time_ns_present_in_schema": True,
            "edge_semantics": "immediate next observed TB entry; not retirement, source-register target, or causal timing",
            "continuity_status": "not proven across all linux-user signals; transitions are observational",
            "return_prediction_accuracy": None,
        },
        "thread_strata": thread_strata,
    }


def analyze(paths: list[Path], start_ns: int | None = None,
            end_ns: int | None = None) -> dict[str, Any]:
    if (start_ns is None) != (end_ns is None):
        raise ValueError("--start-ns and --end-ns must be supplied together")
    if start_ns is not None and (start_ns < 0 or end_ns is None or end_ns <= start_ns):
        raise ValueError("requested window must satisfy 0 <= start-ns < end-ns")
    if len({str(p.resolve()) for p in paths}) != len(paths):
        raise ValueError("duplicate profile path supplied")
    profiles = [validate_profile(path) for path in paths]
    identities = [(p["meta"]["pid"], p["meta"]["start_ns"], p["meta"]["fork_generation"])
                  for p in profiles]
    if len(set(identities)) != len(identities):
        raise ValueError("duplicate process profile identity")
    return {"schema": "f1_6_sampled_analysis.v1",
            "profiles_are_separate_process_generations": True,
        "representativeness": "not established: loss checks permit model-based estimates, not guest or critical-path acceptance",
            "profiles": [summarize_one(p, start_ns, end_ns) for p in profiles],
            "analysis_limits": [
                "TB-entry and static instruction estimates are not retired-instruction counts.",
                "TB-entry sampling is not wall-time sampling; eligible CPU and critical-path seconds are unknown.",
                "Random renewal samples are dependent; no IID or binomial confidence interval is claimed.",
                "A requested time window has no exact TB-entry total; it reports sampled estimates only.",
            ]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles", nargs="+", type=Path)
    parser.add_argument("--start-ns", type=int)
    parser.add_argument("--end-ns", type=int)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        result = analyze(args.profiles, args.start_ns, args.end_ns)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"profile error: {exc}", file=sys.stderr)
        return 2
    rendered = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

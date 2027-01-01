#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Firmware-free validation tests for the sampled F1.6 profile analyzer."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_f1_6_sampled_profile as analyzer  # noqa: E402


def base_meta(**changes):
    row = {
        "type": "meta", "schema": "f1_6_sampled.v1", "pid": 101,
        "start_ns": 1000, "end_ns": 5000, "period": 4, "seed": 17,
        "fork_generation": 0, "fork_hook": True, "unsafe_inherited_state": False,
        "samples_attempted": 5, "samples_retained": 5, "samples_dropped": 0,
        "translation_records": 50, "inherited_translation_records": 0,
        "translation_record_drops": 0, "untracked_callbacks": 0,
        "thread_archive_drops": 0,
    }
    row.update(changes)
    return row


def thread(vcpu, tid, epoch, init, end, initial, completed, gap, remaining,
           total, mains, callbacks, **changes):
    row = {
        "type": "thread", "vcpu": vcpu, "tid": tid, "thread_epoch": epoch,
        "init_ns": init, "end_ns": end, "initial_residual": initial,
        "completed_entries": completed, "scheduled_gap": gap, "remaining": remaining,
        "total_tb_entries": total, "counter_valid": True,
        "main_samples": mains, "callbacks": callbacks, "discontinuities": 0,
    }
    row.update(changes)
    return row


def sample(sequence, time_ns, vcpu, tid, epoch, ordinal, pc, branch=1,
           next_pc="0x1100", edge_time_ns=None, censored=False, **changes):
    row = {
        "type": "sample", "sequence": sequence, "time_ns": time_ns,
        "vcpu": vcpu, "tid": tid, "thread_epoch": epoch, "ordinal": ordinal,
        "pc": pc, "tb_id": sequence, "insns": 4, "supported": 3,
        "terminal_branch": branch, "next_pc": next_pc,
        "edge_time_ns": edge_time_ns if edge_time_ns is not None else time_ns + 1,
        "edge_censored": censored, "comm": "fixture",
    }
    row.update(changes)
    return row


def fixture_rows(**meta_changes):
    meta = base_meta(**meta_changes)
    rows = [
        thread(0, 55, 1, 1100, 3000, 3, 11, 1, 1, 11, 3, 5),
        # QEMU reused vCPU index 0; thread_epoch differentiates its lifetime.
        thread(0, 77, 2, 3000, 4500, 2, 10, 3, 1, 12, 2, 4),
        sample(1, 1200, 0, 55, 1, 3, "0x1000", next_pc="0x1100", edge_time_ns=1201),
        sample(2, 2000, 0, 55, 1, 7, "0x1000", branch=3,
               next_pc="0x1200", edge_time_ns=2001),
        sample(3, 2900, 0, 55, 1, 11, "0x1300", branch=-1,
               next_pc="0x0", edge_time_ns=0, censored=True),
        sample(4, 3100, 0, 77, 2, 2, "0x2000", branch=2,
               next_pc="0x2100", edge_time_ns=3300),
        sample(5, 3500, 0, 77, 2, 6, "0x2000", branch=2,
               next_pc="0x2200", edge_time_ns=3600),
    ]
    return [meta, *rows]


class SampledProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name, rows, newline=True):
        path = self.root / name
        rendered = "".join(json.dumps(row) + "\n" for row in rows)
        if not newline:
            rendered = rendered[:-1]
        path.write_text(rendered, encoding="utf-8")
        return path

    def test_valid_reconstruction_epoch_reuse_and_window(self):
        path = self.write("valid.jsonl", fixture_rows())
        result = analyzer.analyze([path], 2000, 3500)
        profile = result["profiles"][0]
        self.assertEqual(profile["coverage"]["exact_full_profile_tb_entries"], 23)
        self.assertIsNone(profile["coverage"]["exact_window_tb_entries"])
        self.assertEqual(profile["window"]["selected_samples"], 3)
        self.assertEqual(profile["sampling"]["sample_weight_tb_entries"], 4)
        self.assertEqual(profile["profile"]["pid_source"], "profile_meta")
        self.assertEqual(profile["sampled_edges"]["observed_uncensored_edges_in_window"], 2)
        self.assertEqual(len(profile["thread_strata"]), 2)
        self.assertEqual(profile["thread_strata"][0]["thread_epoch"], 1)
        self.assertEqual(profile["thread_strata"][1]["thread_epoch"], 2)

    def test_fork_profiles_remain_separate(self):
        parent = self.write("parent.jsonl", fixture_rows())
        child_rows = fixture_rows(pid=202, start_ns=6000, end_ns=11000,
                                  fork_generation=1, inherited_translation_records=50)
        for row in child_rows[1:]:
            if row["type"] == "thread":
                row["init_ns"] += 5000
                row["end_ns"] += 5000
            else:
                row["time_ns"] += 5000
                if row["edge_time_ns"]:
                    row["edge_time_ns"] += 5000
        child = self.write("child.jsonl", child_rows)
        result = analyzer.analyze([parent, child])
        self.assertTrue(result["profiles_are_separate_process_generations"])
        self.assertEqual([p["profile"]["pid"] for p in result["profiles"]], [101, 202])
        self.assertEqual([p["coverage"]["exact_full_profile_tb_entries"]
                          for p in result["profiles"]], [23, 23])

    def test_rejects_unsafe_inherited_state(self):
        path = self.write("unsafe.jsonl", fixture_rows(unsafe_inherited_state=True))
        with self.assertRaisesRegex(ValueError, "unsafe_inherited_state"):
            analyzer.validate_profile(path)

    def test_rejects_nonzero_fork_generation_without_hook(self):
        path = self.write("fork-no-hook.jsonl", fixture_rows(fork_generation=1, fork_hook=False))
        with self.assertRaisesRegex(ValueError, "without fork hook"):
            analyzer.validate_profile(path)

    def test_rejects_truncated_final_line(self):
        path = self.write("truncated.jsonl", fixture_rows(), newline=False)
        with self.assertRaisesRegex(ValueError, "truncated"):
            analyzer.validate_profile(path)

    def test_rejects_negative_and_boolean_counters(self):
        for bad in (-1, True):
            rows = fixture_rows()
            rows[0]["samples_attempted"] = bad
            path = self.write(f"bad-{bad}.jsonl", rows)
            with self.assertRaisesRegex(ValueError, "nonnegative JSON integer"):
                analyzer.validate_profile(path)

    def test_rejects_unknown_branch_id_and_supported_overflow(self):
        rows = fixture_rows()
        rows[3]["terminal_branch"] = 99
        path = self.write("branch.jsonl", rows)
        with self.assertRaisesRegex(ValueError, "unknown terminal_branch"):
            analyzer.validate_profile(path)
        rows = fixture_rows()
        rows[3]["supported"] = 5
        path = self.write("supported.jsonl", rows)
        with self.assertRaisesRegex(ValueError, "supported exceeds insns"):
            analyzer.validate_profile(path)

    def test_rejects_reconstruction_formula_or_counter_flag_mismatch(self):
        rows = fixture_rows()
        rows[1]["total_tb_entries"] += 1
        path = self.write("formula.jsonl", rows)
        with self.assertRaisesRegex(ValueError, "reconstruction formula"):
            analyzer.validate_profile(path)
        rows = fixture_rows()
        rows[1]["counter_valid"] = False
        path = self.write("counter-flag.jsonl", rows)
        with self.assertRaisesRegex(ValueError, "counter_valid disagrees"):
            analyzer.validate_profile(path)

    def test_rejects_duplicate_or_noncontiguous_sequences(self):
        rows = fixture_rows()
        rows[-1]["sequence"] = 4
        path = self.write("sequence.jsonl", rows)
        with self.assertRaisesRegex(ValueError, "sequences must be exactly"):
            analyzer.validate_profile(path)

    def test_cap_drops_disable_extrapolation_and_exact_total(self):
        rows = fixture_rows(samples_attempted=6, samples_dropped=1)
        rows[1]["main_samples"] = 4
        rows[1]["callbacks"] = 7
        # Retained rows remain the exact prefix 1..5.
        path = self.write("drop.jsonl", rows)
        result = analyzer.analyze([path])["profiles"][0]
        self.assertTrue(result["coverage"]["retained_sample_prefix_biased"])
        self.assertFalse(result["coverage"]["extrapolation_allowed_by_loss_checks"])
        self.assertIsNone(result["coverage"]["exact_full_profile_tb_entries"])
        self.assertIsNone(result["sampled_mix"]["estimated_tb_entries"])
        self.assertIsNone(result["sampled_mix"]["estimated_supported_share"])

    def test_archive_drop_allows_orphan_but_marks_incomplete(self):
        rows = fixture_rows(thread_archive_drops=1)
        rows = [rows[0], rows[2], *rows[3:]]  # remove epoch-1 archived thread row
        path = self.write("archive-drop.jsonl", rows)
        result = analyzer.analyze([path])["profiles"][0]
        self.assertEqual(result["coverage"]["orphan_sample_rows"], 3)
        self.assertIsNone(result["coverage"]["exact_full_profile_tb_entries"])
        self.assertFalse(result["coverage"]["extrapolation_allowed_by_loss_checks"])

    def test_rejects_sample_pid_mismatch_and_bad_edge_timestamp(self):
        rows = fixture_rows()
        rows[3]["pid"] = 999
        path = self.write("pid.jsonl", rows)
        with self.assertRaisesRegex(ValueError, "PID differs"):
            analyzer.validate_profile(path)
        rows = fixture_rows()
        rows[3]["edge_time_ns"] = rows[3]["time_ns"] - 1
        path = self.write("edge-time.jsonl", rows)
        with self.assertRaisesRegex(ValueError, "precedes sample"):
            analyzer.validate_profile(path)

    def test_hex_addresses_reject_signed_and_out_of_range_values(self):
        for value in ('0x-1','0x+1','0x 1','0x1_0','0x10000000000000000'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                analyzer.hex_address(value,'fixture')


if __name__ == "__main__":
    unittest.main()

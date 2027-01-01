# SPDX-License-Identifier: GPL-3.0-or-later
import json
import tempfile
import unittest
from pathlib import Path

from analyze_f1_6_tb_profile import load_profile, summarize


def meta(pid=17, profile_id="17-a", **overrides):
    row = {
        "type": "meta", "schema": 2, "pid": pid, "profile_id": profile_id,
        "window": "home-a", "target_sample_every": 1, "target_collection_enabled": True,
        "translated_tb_instances": "3", "translated_guest_instructions": "12",
        "translated_branch_sites": "1", "vcpu_init_events": "1",
        "target_drops": "0", "target_site_drops": "0", "translation_record_drops": "0", "target_read_failures": "0",
        "untracked_vcpu_events": "0",
    }
    row.update(overrides)
    return row


def tb(pid=17, profile_id="17-a", tb_id="1", pc="0x1000", vcpu=0,
       insns=4, supported=3, unsupported=1, executions=2):
    return {
        "type": "tb", "pid": pid, "profile_id": profile_id, "tb_id": tb_id,
        "pc": pc, "vcpu_index": vcpu, "insns": insns,
        "tier2_supported_proxy": supported, "tier2_unsupported_proxy": unsupported,
        "static_scalar": 2, "static_simd": 1, "static_memory": 1,
        "executions": str(executions),
    }


class ProfileAggregationTests(unittest.TestCase):
    def write_profile(self, root: Path, name: str, rows: list[dict], final_newline=True) -> Path:
        path = root / name
        content = "\n".join(json.dumps(row) for row in rows)
        if final_newline:
            content += "\n"
        path.write_text(content, encoding="utf-8")
        return path

    def test_translation_instances_keep_immutable_instruction_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self.write_profile(Path(tmp), "p.jsonl", [
                meta(),
                tb(tb_id="1", pc="0x1000", insns=3, supported=3, unsupported=0, executions=2),
                tb(tb_id="2", pc="0x1000", insns=5, supported=2, unsupported=3, executions=4),
                {"type": "branch", "pid": 17, "profile_id": "17-a", "vcpu_index": 0, "kind": 5, "executions": "9"},
                {"type": "branch_site", "pid": 17, "profile_id": "17-a", "site_id": "1", "vcpu_index": 0, "source_pc": "0x1010", "kind": 5, "executions": "9"},
                {"type": "target", "pid": 17, "profile_id": "17-a", "site_id": "1", "vcpu_index": 0, "source_pc": "0x1010", "target_pc": "0x2000", "count": "7"},
                {"type": "target", "pid": 17, "profile_id": "17-a", "site_id": "1", "vcpu_index": 0, "source_pc": "0x1010", "target_pc": "0x3000", "count": "2"},
            ])
            result = summarize([p])
            self.assertEqual(result["dynamic_instruction_estimate"], 26)
            self.assertEqual(result["executed_tb_translation_instances"], 2)
            self.assertEqual(result["branch_mix_exact_inline_counts"]["return"], 9)
            self.assertEqual(result["target_diversity_sample"]["return_sites"][0]["distinct_observed_targets"], 2)
            self.assertEqual(result["target_diversity_sample"]["sites"][0]["branch_kind"], "return")
            self.assertEqual(result["target_diversity_sample"]["return_sites"][0]["top1_share"], 7 / 9)
            self.assertEqual(result["tier2_eligibility_proxy"]["supported_instruction_estimate"], 14)
            self.assertEqual(result["tier2_eligibility_proxy"]["unsupported_instruction_estimate"], 12)

    def test_duplicate_translation_rows_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = tb()
            p = self.write_profile(Path(tmp), "dup.jsonl", [meta(), row, row.copy()])
            with self.assertRaisesRegex(ValueError, "duplicate TB"):
                summarize([p])

    def test_duplicate_branch_site_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = {"type": "branch_site", "pid": 17, "profile_id": "17-a", "site_id": "1", "vcpu_index": 0, "source_pc": "0x10", "kind": 5, "executions": "1"}
            p = self.write_profile(Path(tmp), "dup-site.jsonl", [meta(), tb(), site, site.copy()])
            with self.assertRaisesRegex(ValueError, "duplicate branch_site"):
                summarize([p])

    def test_truncated_profile_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self.write_profile(Path(tmp), "truncated.jsonl", [meta(), tb()], final_newline=False)
            with self.assertRaisesRegex(ValueError, "truncated final"):
                load_profile(p)

    def test_negative_boolean_and_mismatched_pid_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            for value in (-1, True):
                p = self.write_profile(Path(tmp), "bad.jsonl", [meta(), tb(executions=value)])
                with self.assertRaises(ValueError):
                    summarize([p])
            p = self.write_profile(Path(tmp), "pid.jsonl", [meta(), tb(pid=18)])
            with self.assertRaisesRegex(ValueError, "record pid"):
                summarize([p])

    def test_duplicate_generation_or_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = self.write_profile(root, "one.jsonl", [meta(), tb()])
            p2 = self.write_profile(root, "two.jsonl", [meta(), tb()])
            with self.assertRaisesRegex(ValueError, "duplicate process-generation"):
                summarize([p1, p2])
            with self.assertRaisesRegex(ValueError, "duplicate profile path"):
                summarize([p1, p1])

    def test_empty_or_missing_activation_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self.write_profile(Path(tmp), "empty.jsonl", [meta()])
            with self.assertRaisesRegex(ValueError, "no execution records"):
                load_profile(p)

    def test_sampled_target_total_cannot_exceed_site_executions(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = {"type": "branch_site", "pid": 17, "profile_id": "17-a", "site_id": "1", "vcpu_index": 0, "source_pc": "0x1010", "kind": 5, "executions": "10"}
            rows = [meta(), tb(), {"type": "branch", "pid": 17, "profile_id": "17-a", "vcpu_index": 0, "kind": 5, "executions": "10"}, site]
            rows += [
                {"type": "target", "pid": 17, "profile_id": "17-a", "site_id": "1", "vcpu_index": 0, "source_pc": "0x1010", "target_pc": "0x2000", "count": "6"},
                {"type": "target", "pid": 17, "profile_id": "17-a", "site_id": "1", "vcpu_index": 0, "source_pc": "0x1010", "target_pc": "0x3000", "count": "6"},
            ]
            p = self.write_profile(Path(tmp), "over-count.jsonl", rows)
            with self.assertRaisesRegex(ValueError, "sampled target total exceeds"):
                summarize([p])

    def test_target_source_must_match_branch_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = [meta(), tb(),
                    {"type": "branch", "pid": 17, "profile_id": "17-a", "vcpu_index": 0, "kind": 5, "executions": "1"},
                    {"type": "branch_site", "pid": 17, "profile_id": "17-a", "site_id": "1", "vcpu_index": 0, "source_pc": "0x1010", "kind": 5, "executions": "1"},
                    {"type": "target", "pid": 17, "profile_id": "17-a", "site_id": "1", "vcpu_index": 0, "source_pc": "0x9999", "target_pc": "0x2000", "count": "1"}]
            p = self.write_profile(Path(tmp), "wrong-source.jsonl", rows)
            with self.assertRaisesRegex(ValueError, "source PC disagrees"):
                summarize([p])

    def test_unknown_target_drops_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self.write_profile(Path(tmp), "drop.jsonl", [meta(target_drops="3"), tb()])
            result = summarize([p])
            self.assertEqual(result["process_generations"][0]["target_drops"], 3)
            self.assertIn("not host TID", result["per_vcpu_identity"])


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for IkernelDiagnosticArgsPolicy."""
import unittest

from scripts.ikernel_diag_args_policy import IkernelDiagnosticArgsPolicy


class IkernelDiagnosticArgsPolicyTest(unittest.TestCase):
    def test_valid_only_and_log_pairs(self):
        tokens = IkernelDiagnosticArgsPolicy.parse_and_validate(
            "--only asd --log missing,path,caller"
        )
        self.assertEqual(tokens, ("--only", "asd", "--log", "missing,path,caller"))
        self.assertEqual(
            IkernelDiagnosticArgsPolicy.format_env_value(tokens),
            "--only asd --log missing,path,caller",
        )

    def test_empty_and_none_return_empty_tuple(self):
        self.assertEqual(IkernelDiagnosticArgsPolicy.parse_and_validate(None), ())
        self.assertEqual(IkernelDiagnosticArgsPolicy.parse_and_validate(""), ())
        self.assertEqual(IkernelDiagnosticArgsPolicy.parse_and_validate("   \t  "), ())
        self.assertEqual(IkernelDiagnosticArgsPolicy.format_env_value(()), "")

    def test_rejects_unknown_flags(self):
        for raw in ("--gpu /tmp/sock", "--tb-mib 64", "--only asd --unknown val"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    IkernelDiagnosticArgsPolicy.parse_and_validate(raw)

    def test_rejects_invalid_topics(self):
        for raw in ("--log bogus", "--log missing,not_a_topic", "--log ''", "--log missing,"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    IkernelDiagnosticArgsPolicy.parse_and_validate(raw)

    def test_rejects_shell_metacharacters(self):
        for raw in (
            "--only asd;rm",
            "--only $(id)",
            "--only `whoami`",
            "--only a|b",
            "--only a&b",
            "--only a/b",
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    IkernelDiagnosticArgsPolicy.parse_and_validate(raw)

    def test_rejects_missing_flag_values(self):
        for raw in ("--only", "--log", "--only asd --log", "--log missing --only"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    IkernelDiagnosticArgsPolicy.parse_and_validate(raw)


if __name__ == "__main__":
    unittest.main()

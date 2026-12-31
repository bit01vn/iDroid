# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict allowlist validator for opt-in bounded ikernel diagnostic arguments."""
from __future__ import annotations

import re
import shlex


class IkernelDiagnosticArgsPolicy:
    """Validates and formats opt-in --only / --log diagnostic flag pairs."""

    ALLOWED_LOG_TOPICS: frozenset[str] = frozenset({
        "trap",
        "missing",
        "load",
        "vm",
        "path",
        "enter",
        "caller",
        "frames",
        "timeline",
    })
    _PROGRAM_LIST_PATTERN: re.Pattern[str] = re.compile(r"^[A-Za-z0-9_.,-]+$")

    @classmethod
    def parse_and_validate(cls, raw_args: str | None) -> tuple[str, ...]:
        """Parse and validate raw diagnostic arguments into a flat token tuple."""
        if raw_args is None or raw_args.strip() == "":
            return ()
        try:
            tokens = shlex.split(raw_args)
        except ValueError as exc:
            raise ValueError(f"invalid shell quoting in ikernel diagnostic args: {exc}") from exc
        if len(tokens) % 2 != 0:
            raise ValueError("ikernel diagnostic args must be complete --only/--log flag pairs")
        validated: list[str] = []
        for index in range(0, len(tokens), 2):
            flag = tokens[index]
            value = tokens[index + 1]
            if flag == "--only":
                if not value or cls._PROGRAM_LIST_PATTERN.fullmatch(value) is None:
                    raise ValueError(f"invalid --only program list: {value!r}")
            elif flag == "--log":
                topics = value.split(",") if value else []
                if not topics or any(topic not in cls.ALLOWED_LOG_TOPICS for topic in topics):
                    raise ValueError(f"invalid --log topic list: {value!r}")
            else:
                raise ValueError(f"disallowed ikernel diagnostic flag: {flag!r}")
            validated.extend((flag, value))
        return tuple(validated)

    @classmethod
    def format_env_value(cls, tokens: tuple[str, ...]) -> str:
        """Format previously validated tokens as a space-separated environment value."""
        return " ".join(tokens)

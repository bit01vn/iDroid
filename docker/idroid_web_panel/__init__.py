# SPDX-License-Identifier: GPL-3.0-or-later
"""Reusable components for the web panel executable."""
from pathlib import Path
from importlib import import_module

_EXPORTS = {
    **{name: "panel_bridge" for name in ("FRAME", "POWER", "TOUCH", "KEY", "KEY_CODES", "PanelBridge", "recv_exact")},
    "ContentTooLarge": "content_too_large", "InvalidContentLength": "invalid_content_length",
    "InvalidControl": "invalid_control",
    **{name: "control_validation" for name in ("MAX_CONTROL_BODY", "control_number", "parse_content_length")},
}
__all__ = [*_EXPORTS, "HTML_PAGE"]


def __getattr__(name):
    # A headless network provider must not load Pillow or viewer presentation.
    if name == "HTML_PAGE":
        value = Path(__file__).with_name("page.html").read_text(encoding="utf-8")
    elif name in _EXPORTS:
        value = getattr(import_module("." + _EXPORTS[name], __name__), name)
    else:
        raise AttributeError(name)
    globals()[name] = value
    return value

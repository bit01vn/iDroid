# SPDX-License-Identifier: GPL-3.0-or-later
"""Reusable components for the web panel executable."""
from pathlib import Path
from .panel_bridge import FRAME, POWER, TOUCH, KEY, KEY_CODES, PanelBridge, recv_exact
from .content_too_large import ContentTooLarge
from .invalid_content_length import InvalidContentLength
from .invalid_control import InvalidControl
from .control_validation import MAX_CONTROL_BODY, control_number, parse_content_length

HTML_PAGE = Path(__file__).with_name("page.html").read_text(encoding="utf-8")

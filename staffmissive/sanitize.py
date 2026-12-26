from __future__ import annotations

import html
import re
import unicodedata

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")


def clean_text(value: str) -> str:
    """Normalize and strip control / bidi-override characters. Keeps newlines and tabs."""
    value = unicodedata.normalize("NFC", value)
    value = _CONTROL.sub("", value)
    return value.replace("\r\n", "\n").strip()


def escape_for_output(value: str) -> str:
    """HTML-escape stored text so clients that render it as HTML cannot be XSSed."""
    return html.escape(value, quote=True)

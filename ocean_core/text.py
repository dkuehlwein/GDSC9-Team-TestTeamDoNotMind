"""Text normalisation for case- and accent-insensitive search."""
from __future__ import annotations

import re
import unicodedata

_NON_ALNUM = re.compile(r"[^0-9a-z]+")


def norm(s: str | None) -> str:
    """'République d'Aaa' -> 'republique d aaa'."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).casefold()
    return _NON_ALNUM.sub(" ", s).strip()


def slug(s: str | None) -> str:
    return norm(s).replace(" ", "-")

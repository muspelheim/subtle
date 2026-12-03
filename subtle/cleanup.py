"""Transcript cleanup as Handy does it: filler words out, stutters collapsed.

Word lists and rules follow Handy's audio_toolkit/text.rs (MIT, © 2025 CJ Pais).
"""

from __future__ import annotations

import re

from . import languages

# Fillers in no language's vocabulary.
FILLERS = ["uh", "uhm", "umm", "uhh", "uhhh", "ehh", "ehm", "ahm", "hmm", "hm", "mmm", "хм", "ммм"]
# Fillers that are real words in some other language ("um" is Portuguese "a").
FILLERS_BY_LANGUAGE = {"en": ["um", "ah", "eh"], "de": ["äh", "ähm"], "fr": ["euh"]}


def _pattern(words: list[str]) -> re.Pattern:
    return re.compile(r"(?i)(?<!\w)(?:" + "|".join(map(re.escape, words)) + r")(?!\w)[,.]?")


_FILLER = _pattern(FILLERS)
_FILLER_BY_LANGUAGE = {lang: _pattern(FILLERS + words) for lang, words in FILLERS_BY_LANGUAGE.items()}
_STUTTER = re.compile(r"(?i)(?<!\w)(\w+)(?:\s+\1(?!\w)){2,}")  # a word 3+ times in a row


def clean(text: str, lang: str | None) -> str:
    """`text` without fillers and stutters; `lang` (e.g. "en-US") unlocks that language's fillers."""
    text = _FILLER_BY_LANGUAGE.get(languages.base(lang), _FILLER).sub("", text)
    text = _STUTTER.sub(r"\1", text)
    text = re.sub(r"\s+([,.!?])", r"\1", text)  # "so , then" -> "so, then"
    return re.sub(r"^[\s,.]+", "", " ".join(text.split()))

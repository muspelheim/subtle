"""A stretch's final text -> sentences, each with the span of audio it was said in."""

from __future__ import annotations

import re
from dataclasses import dataclass

# "<ru-RU>", "<en-US>", "<zh-CN>": Nemotron's language tag for a segment.
LANG_TAG = re.compile(r"\s*<([a-z]{2,3}-[A-Za-z]{2,4})>\s*")
# A sentence ends at terminal punctuation (and closing quotes) followed by space, or a CJK terminator.
SENTENCE_END = re.compile(r"(?<=[.!?…][\"'”’)\]])\s+|(?<=[.!?…])\s+|(?<=[。？！])")


@dataclass
class Sentence:
    text: str
    lang: str | None
    start: int  # audio position (samples) where it was spoken...
    end: int    # ...and where it ended


def _letters(text: str) -> int:
    return sum(not c.isspace() for c in text)


def sentences(text: str, words, start: int, end: int, lang: str | None) -> list[Sentence]:
    """Split `text` into sentences on the timeline. `words` (text, t0, t1), in samples
    from the stretch's start, time them: a sentence spans the words its letters fall
    on. Without words each sentence gets the share of [start, end) its length takes."""
    parts = [" ".join(p.split()) for p in SENTENCE_END.split(LANG_TAG.sub(" ", text)) if p.strip()]
    spans, at = [], 0  # each word's letters: [lo, hi)
    for w in words:
        n = _letters(LANG_TAG.sub("", w[0]))
        spans.append((at, at + n, w[1], w[2]))
        at += n
    total = sum(map(_letters, parts)) or 1
    out, seen = [], 0
    for part in parts:
        first, seen = seen, seen + _letters(part)
        if spans:
            mine = [s for s in spans if s[0] < seen and s[1] > first] or [spans[-1]]
            a, b = start + mine[0][2], start + mine[-1][3]
        else:
            a = start + (end - start) * first // total
            b = start + (end - start) * seen // total
        out.append(Sentence(part, lang, a, b))
    return out


def finished(text: str) -> bool:
    """Ends like a sentence: a full stop, question or exclamation mark (closing quotes allowed)."""
    return bool(re.search(r"[.!?…。？！][\"'”’)\]]*$", text.strip()))


class Joiner:
    """Glues a sentence cut at a pause back to its rest. Speakers pause mid-sentence
    ("so we need to ... see if there are false positives"); every pause ends a stretch,
    and each piece on its own was translated (and shown) as a broken line. An
    unfinished sentence waits for what follows within `gap` samples on the same side
    of the call (your mic or theirs) and takes it on; a finished one, or a run-on
    past `chars`, goes out as it is. On a real 11-minute call this turned 163 lines
    into 100, unfinished ones from 72 to 9, without joining two people."""

    def __init__(self, gap: int, chars: int = 400):
        self.gap, self.chars = gap, chars
        self.held = None  # [text, lang, start, end, side] of an unfinished sentence

    def add(self, text: str, lang, start: int, end: int, side=None) -> list[tuple]:
        """The sentences that are done now: (text, lang, start, end), 0 to 2 of them."""
        out, held, self.held = [], self.held, None
        if held and start - held[3] <= self.gap and held[4] == side:
            text, lang, start = f"{held[0]} {text}", held[1] or lang, held[2]
        elif held:
            out.append(tuple(held[:4]))
        if finished(text) or len(text) >= self.chars:
            out.append((text, lang, start, end))
        else:
            self.held = [text, lang, start, end, side]
        return out

    def flush(self) -> list[tuple]:
        held, self.held = self.held, None
        return [tuple(held[:4])] if held else []

    @property
    def held_end(self) -> int | None:
        """Where the sentence waiting for its rest ended, if there is one."""
        return self.held[3] if self.held else None

    @property
    def waiting(self) -> str | None:
        """The text waiting for its rest, if any."""
        return self.held[0] if self.held else None

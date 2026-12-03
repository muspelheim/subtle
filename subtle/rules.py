"""Corrections learned from the user: "cloud code" -> "Claude Code" in every final sentence.

A rule is {"from": phrase, "to": phrase}. Phrases match whole words in any case
("Cloud Code", "CLOUD  CODE"), never inside a word ("cloudy"), in any script;
the longest phrase wins where rules overlap, and the text is written exactly as
"to" spells it. One pass: a replacement is never matched again. Rules are
phrases with context because a misheard word is usually a real word too:
"cloud" is often just "cloud", "cloud code" is always "Claude Code".
"""

from __future__ import annotations

import re

MAX_WORDS = 4  # a proposal longer than this is a rewrite, not a recurring mishearing
EDGE = ".,!?;:…\"'«»“”„()[]"  # punctuation around a word, not part of it


def apply(text: str, rules) -> str:
    """`text` with every rule applied."""
    rules = sorted((r for r in rules if r["from"].split()), key=lambda r: -len(r["from"]))
    if not rules:
        return text
    # One group per rule, longest first: at each position the longest phrase is tried first.
    phrases = "|".join("(" + r"\s+".join(map(re.escape, r["from"].split())) + ")" for r in rules)
    pattern = re.compile(rf"(?<!\w)(?:{phrases})(?!\w)", re.IGNORECASE)
    return pattern.sub(lambda m: rules[m.lastindex - 1]["to"], text)


def add(rules: list[dict], source: str, target: str) -> list[dict]:
    """`rules` with "source" -> "target" added; it replaces a rule for the same phrase."""
    source, target = " ".join(source.split()), " ".join(target.split())
    if not source or not target:
        raise ValueError("A correction needs both phrases")
    if source == target:
        raise ValueError("The phrases are the same")
    return [r for r in rules if r["from"].casefold() != source.casefold()] + [{"from": source, "to": target}]


def propose(old: str, new: str) -> dict | None:
    """The rule a correction of `old` to `new` suggests, or None.

    The words that changed, as one span: a single changed word gets one
    neighbour as context ("MP" -> "MCP" proposes "MP server" -> "MCP server"),
    so a rule never turns every "cloud" into "Claude". Nothing for a pure
    deletion or insertion, a punctuation fix, or a rewrite longer than MAX_WORDS.
    """
    a, b = old.split(), new.split()
    head = 0
    while head < min(len(a), len(b)) and _same(a[head], b[head]):
        head += 1
    tail = 0
    while tail < min(len(a), len(b)) - head and _same(a[-1 - tail], b[-1 - tail]):
        tail += 1
    start, end_a, end_b = head, len(a) - tail, len(b) - tail
    if start == end_a or start == end_b:
        return None  # nothing changed, or words were only added or only removed
    if end_a - start == 1:
        if tail and not a[start].endswith(tuple(EDGE)):  # the next word, unless a sentence ends here
            end_a, end_b = end_a + 1, end_b + 1
        elif start and not a[start - 1].endswith(tuple(EDGE)):
            start -= 1
        else:
            return None  # a lone word: "cloud" -> "Claude" everywhere is a guess, not a correction
    source = " ".join(a[start:end_a]).strip(EDGE)
    target = " ".join(b[start:end_b]).strip(EDGE)
    if not source or not target or source == target or max(end_a, end_b) - start > MAX_WORDS:
        return None
    return {"from": source, "to": target}


def _same(x: str, y: str) -> bool:
    return x.strip(EDGE) == y.strip(EDGE)  # "Claude." is still "Claude"

"""Sentence translation by the local language model (llm.py)."""

from __future__ import annotations

import queue
import threading
from collections import deque
from difflib import SequenceMatcher

from . import languages, llm

# TranslateGemma's prompt shape (one user message, two blank lines before the text)
# plus the meeting's previous sentences: with them the model picks the right sense
# of a word ("cleanup" as code, not housework) and still translates only the last
# text. On a real call Gemma 4 E4B given this prompt kept names and acronyms and
# did not finish cut-off sentences. Telling it that the text may be such a
# fragment, in a system prompt or here, only made it more literal ("compliance"
# translated by its dictionary sense, not as the term).
PROMPT = (
    "You are a professional {sl} ({sc}) to {tl} ({tc}) translator in a live meeting. "
    "{context}{terms}Keep names of products, systems and people as they are. "
    "Produce only the {tl} translation of the following {sl} text, without any additional "
    "explanations or commentary:\n\n\n{text}"
)
CONTEXT = 2  # previous sentences shown to the translator


def prompt(text: str, lang: str | None, target: str, earlier=(), terms=()) -> str:
    sc = languages.base(lang) or "auto"
    sl = languages.name(lang) or "the original"
    tl = languages.name(target)
    context = "Earlier in the meeting:\n" + "\n".join(earlier) + "\n\n" if earlier else ""
    # The user's vocabulary: product names the recognizer may write in lower case
    # ("liquid") would otherwise be translated as words (the substance, not the product).
    terms = f"Names and terms of this meeting, kept as written: {', '.join(terms)}. " if terms else ""
    return PROMPT.format(sl=sl, sc=sc, tl=tl, tc=target, context=context, terms=terms, text=text)


def translate(text: str, lang: str | None, target: str, earlier=(), timeout: float = 20, terms=()) -> str:
    """`text` spoken in locale `lang` (None if unknown) -> language code `target`;
    `earlier` are the sentences said just before it, for context; `terms` the
    user's vocabulary, kept as written."""
    # A translation is about as long as its source; the cap stops a runaway generation
    # (3 tokens a character covers dense scripts: zh, ja).
    return llm.complete("", prompt(text, lang, target, earlier, terms), max_tokens=64 + 3 * len(text),
                        temperature=0, timeout=timeout)


def prepare(progress=lambda spec, done, total: None) -> str | None:
    """Start the language model (downloading it on first use), so the first
    sentence doesn't wait for it. None when ready, else the reason it isn't."""
    try:
        llm.start(progress)
    except Exception as e:
        return str(e)
    return None


class Translator:
    """Translates sentences one at a time on its own thread, in arrival order.
    `ready()` returns once the language model is up (or failed to come up): the
    sentences wait for it instead of failing."""

    def __init__(self, target: str, on_result, terms=(), ready=lambda: None):
        self.target = target          # e.g. "ru", "zh-Hans"
        self.on_result = on_result    # on_result(sentence_id, text | None, error | None)
        self.terms = tuple(terms)     # the user's vocabulary
        self.ready = ready
        self.jobs: queue.Queue = queue.Queue()
        self.earlier: deque[str] = deque(maxlen=CONTEXT)
        self.thread = threading.Thread(target=self._run, name="translator", daemon=True)
        self.thread.start()

    def submit(self, sentence_id: int, text: str, lang: str | None) -> None:
        self.jobs.put((sentence_id, text, lang))

    def close(self) -> None:
        self.jobs.put(None)

    def _run(self) -> None:
        self.ready()
        while (job := self.jobs.get()) is not None:
            sentence_id, text, lang = job
            # Context helps a whole sentence; a fragment cut from run-on speech
            # gets the context blended into its translation instead.
            earlier = list(self.earlier) if text.rstrip()[-1:] in ".?!…。？！" else []
            self.earlier.append(text)
            if languages.base(lang) == languages.base(self.target):
                self.on_result(sentence_id, None, None)  # already in the target language
                continue
            try:
                result = translate(text, lang, self.target, earlier, terms=self.terms)
                if earlier and len(result) > 2 * len(text) + 20:
                    # Far longer than its source: the context got translated too.
                    result = translate(text, lang, self.target, terms=self.terms)
            except Exception as e:  # any failure costs this line, never the translator
                self.on_result(sentence_id, None, str(e))
                continue
            # The language tag can lag a speaker change: a "translation" that is the
            # original again means it was already in the target language.
            same = SequenceMatcher(None, text.lower(), result.lower()).ratio() >= 0.8
            self.on_result(sentence_id, None if same else result, None)

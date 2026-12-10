"""Languages the ASR model hears and the translator writes."""

# Nemotron 3.5 ASR Streaming locales (the 32 its card lists as supported).
SPEECH = {
    "ar-AR": "Arabic", "bg-BG": "Bulgarian", "cs-CZ": "Czech", "da-DK": "Danish",
    "de-DE": "German", "en-GB": "English (UK)", "en-US": "English (US)",
    "es-ES": "Spanish (Spain)", "es-US": "Spanish (US)", "et-EE": "Estonian",
    "fi-FI": "Finnish", "fr-CA": "French (Canada)", "fr-FR": "French",
    "hi-IN": "Hindi", "hr-HR": "Croatian", "hu-HU": "Hungarian", "it-IT": "Italian",
    "ja-JP": "Japanese", "ko-KR": "Korean", "nb-NO": "Norwegian", "nl-NL": "Dutch",
    "pl-PL": "Polish", "pt-BR": "Portuguese (Brazil)", "pt-PT": "Portuguese",
    "ro-RO": "Romanian", "ru-RU": "Russian", "sk-SK": "Slovak", "sv-SE": "Swedish",
    "tr-TR": "Turkish", "uk-UA": "Ukrainian", "vi-VN": "Vietnamese", "zh-CN": "Chinese",
}

# Translation targets, by ISO 639-1 code (Gemma 4 was trained on 140+ languages).
TARGET = {
    "ar": "Arabic", "bg": "Bulgarian", "cs": "Czech", "da": "Danish", "de": "German",
    "el": "Greek", "en": "English", "es": "Spanish", "et": "Estonian", "fi": "Finnish",
    "fr": "French", "he": "Hebrew", "hi": "Hindi", "hr": "Croatian", "hu": "Hungarian",
    "id": "Indonesian", "it": "Italian", "ja": "Japanese", "ko": "Korean",
    "lt": "Lithuanian", "lv": "Latvian", "nb": "Norwegian", "nl": "Dutch",
    "pl": "Polish", "pt": "Portuguese", "ro": "Romanian", "ru": "Russian",
    "sk": "Slovak", "sl": "Slovenian", "sr": "Serbian", "sv": "Swedish", "th": "Thai",
    "tr": "Turkish", "uk": "Ukrainian", "vi": "Vietnamese", "zh-Hans": "Chinese",
}


def base(code: str | None) -> str | None:
    """'ru-RU' -> 'ru', 'zh-CN' / 'zh-Hans' -> 'zh'."""
    return code.split("-")[0].lower() if code else None


def name(code: str | None) -> str | None:
    """English name of a speech locale or a target code."""
    if not code:
        return None
    if code in SPEECH:
        return SPEECH[code].split(" (")[0]
    return TARGET.get(code) or TARGET.get(base(code))


def spoken(chosen: str | None, preferred: list[str]) -> str | None:
    """The language speech is in: the one chosen, or the only one preferred. None: to be detected."""
    return chosen or (preferred[0] if len({base(p) for p in preferred}) == 1 else None)


def allowed(code: str | None, preferred: list[str]) -> bool:
    """Speech may be in `code`: it is one of the preferred languages, or any will do."""
    return not preferred or base(code) in {base(p) for p in preferred}


# Written in Cyrillic: of the speech and target languages, and of the models' own.
CYRILLIC = {"be", "bg", "kk", "mk", "ru", "sr", "uk"}


def nearest(code: str, preferred: list[str]) -> str:
    """Which of the preferred languages speech is in that a model took for `code`, none of
    them: the first in the same alphabet (Russian is taken for Ukrainian), else the first."""
    cyrillic = base(code) in CYRILLIC
    return next((p for p in preferred if (base(p) in CYRILLIC) == cyrillic), preferred[0])


def suggest_target(locales: list[str]) -> str | None:
    """What meetings are best translated into for someone whose system speaks
    `locales` (most wanted first): the first that is not English and can be a
    target. None when English is all there is: their calls need no translation."""
    for locale in locales:
        found = next((code for code in TARGET if base(code) == base(locale)), None)
        if found and found != "en":
            return found
    return None

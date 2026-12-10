from subtle.segmenter import sentences


def test_words_time_the_sentences_of_the_text():
    words = [("Hello", 0, 100), ("there.", 100, 300), ("How", 500, 600), ("are", 600, 700), ("you?", 700, 900),
             ("And", 1000, 1100), ("then", 1100, 1200)]
    out = sentences("Hello there. How are you? And then", words, 16000, 20000, "en-US")
    assert [(s.text, s.start, s.end) for s in out] == [
        ("Hello there.", 16000, 16300), ("How are you?", 16500, 16900), ("And then", 17000, 17200)]
    assert {s.lang for s in out} == {"en-US"}


def test_cjk_words_without_spaces_keep_the_text_as_written():
    words = [("你", 0, 10), ("好", 10, 20), ("。", 20, 30), ("今", 40, 50), ("天", 50, 60)]
    out = sentences("你好。今天", words, 0, 60, "zh")
    assert [(s.text, s.start, s.end) for s in out] == [("你好。", 0, 30), ("今天", 40, 60)]


def test_without_words_spans_follow_text_length():
    out = sentences("One two. Three four five six.", [], 0, 3000, "en")
    assert [s.text for s in out] == ["One two.", "Three four five six."]
    # 7 of 24 letters
    assert (out[0].start, out[0].end, out[1].end) == (0, 3000 * 7 // 24, 3000)


def test_language_tags_and_cjk_terminators():
    out = sentences("你好。今天 <zh-CN>", [], 0, 100, None)
    assert [s.text for s in out] == ["你好。", "今天"]


def test_quoted_end_closes_a_sentence():
    words = [('"Stop."', 0, 10), ("Then", 20, 30)]
    assert [s.text for s in sentences('"Stop." Then', words, 0, 30, None)] == ['"Stop."', "Then"]


def test_a_sentence_ends_at_its_stop_mark():
    from subtle.segmenter import finished
    assert finished("We ship on Friday.") and finished("Really?") and finished('He said "go."')
    assert finished("好的。") and not finished("so we need to") and not finished("alerts, etc,")


def test_a_sentence_cut_at_a_pause_is_glued_back():
    from subtle.segmenter import Joiner
    j = Joiner(gap=16000)
    assert j.add("all the possible things from my side are already", "en-US", 0, 32000) == []
    assert j.waiting == "all the possible things from my side are already"
    assert j.add("committed and deployed.", "en-US", 40000, 56000) == [
        ("all the possible things from my side are already committed and deployed.", "en-US", 0, 56000)]
    assert j.waiting is None


def test_what_is_not_the_rest_of_it_stays_apart():
    from subtle.segmenter import Joiner
    j = Joiner(gap=16000)
    j.add("so I think we", "en-US", 0, 16000, side=True)
    assert j.add("Yes.", "en-US", 20000, 24000, side=False) == [  # another person answers
        ("so I think we", "en-US", 0, 16000), ("Yes.", "en-US", 20000, 24000)]
    j.add("and then", "en-US", 30000, 32000)
    assert j.add("Later.", "en-US", 32000 + 16001, 60000) == [  # too long a pause
        ("and then", "en-US", 30000, 32000), ("Later.", "en-US", 48001, 60000)]
    assert Joiner(gap=16000, chars=10).add("a run-on with no end", None, 0, 1) == [("a run-on with no end", None, 0, 1)]
    j.add("left open", None, 0, 1)
    assert j.flush() == [("left open", None, 0, 1)] and j.flush() == []


def test_one_odd_language_tag_does_not_switch_the_meeting():
    from collections import Counter
    from types import SimpleNamespace

    from subtle.asr import Transcriber
    t = SimpleNamespace(heard=Counter(), last_tag=None, preferred=[])
    pick = lambda tag: Transcriber._language(t, tag)
    assert [pick(x) for x in ("en-US", "en-US", "en-US", "en-US")] == ["en-US"] * 4
    assert pick("de-DE") == "en-US"       # "very good" heard as German: still English
    assert pick(None) == "en-US"          # untagged: the meeting's language
    assert pick("ru-RU") == "en-US" and pick("ru-RU") == "ru-RU"  # twice running: a real switch
    t.preferred = ["ru-RU", "en-GB"]
    assert pick("uk-UA") == pick("uk-UA") == "en-US"  # not one of the preferred, however often it comes
    t.preferred = ["pl-PL"]  # changed mid-meeting: what was heard before does not count
    assert pick(None) is None and pick("pl-PL") is None and pick("pl-PL") == "pl-PL"

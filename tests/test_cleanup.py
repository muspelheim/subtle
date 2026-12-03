from subtle.cleanup import clean


def test_fillers_and_stutters_go():
    text = "because just um uh the the price discovery was hard uh right I I I mean"
    assert clean(text, "en-US") == "because just the the price discovery was hard right I mean"


def test_language_gated_fillers_stay_without_evidence():
    # Portuguese "um" is a word; without English evidence only universal fillers go.
    assert clean("um uh carro", None) == "um carro"
    assert clean("Хм, ну ладно", "ru-RU") == "ну ладно"


def test_a_lone_filler_becomes_empty():
    assert clean("Uh.", "en-US") == ""
    assert clean("Um, so we decided", "en-US") == "so we decided"

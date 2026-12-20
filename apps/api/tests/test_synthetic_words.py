import pytest

from mist.synthetic_words import NAMES, sanitize


@pytest.mark.parametrize("text", [
    "lemme load up emails for short film judges. trynna send first waves for 8am tmrw",
    "nah make it 9pm tonight",
    "yeah 8 am works",
    "can we schedule that for 9 p.m.?",
    "let's prep first-wave invites for business venture!",
    "actually make it 10 tomorrow",
    "make it 3pm or 4pm",
    "how about 17:00 et?",
    "the ones approved for short film",
    "current approved nominations",
    "tomorrow short film yeah",
])
def test_known_words_do_not_require_a_known_sentence(text):
    assert sanitize(text.upper()) == text


def test_only_fictional_names_are_replaced():
    assert NAMES == {"candidate_a": "Sam Sample", "candidate_b": "Jo Sample", "candidate_c": "Rae Sample"}
    assert sanitize("Actually just Jo Sample") == "actually just candidate_b"
    assert sanitize("Let’s invite SAM  SAMPLE, Jo Sample & Rae Sample!") == (
        "let's invite candidate_a, candidate_b & candidate_c!"
    )


@pytest.mark.parametrize("text", [
    None, "", " ", "?!", "hey " * 41, "short film " * 23, "yes" + "!" * 11,
    "invite Casey Example", "invite Sam", "Sam Sample Jr", "invite candidate_a",
    "Sam Sample@film.test", "short.film", "https://short.film", "8 film street",
    "send sk-fake-credential", "password: sample", "token=1234", "123456",
    "12.12.12.12", "12 10 08", "12-11-10", "12:34:56", "(555) 010-0000",
    "send 12pm or 1pm or 2pm", "9pmnow", "send9", "hello\nSam Sample",
    "sam\u200bsample", "short fіlm", "9:99", "25pm", "9pm:10", "9pm/10pm",
])
def test_unknown_or_unsafe_input_is_rejected_in_full(text):
    assert sanitize(text) is None

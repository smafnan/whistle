"""Urdu beside the chosen speech model: which recognizer gets a dictation, and what becomes of its text."""
from dataclasses import replace

import numpy as np
import pytest

from whistle import engine, language, models, urdu
from whistle.audio import CapturedAudio
from whistle.config import LANGUAGES, Settings
from whistle.text import format_transcript

ROOT = models.Path(__file__).resolve().parents[1]
SENTENCE = "میں کل دفتر آؤں گا"


class Main:
    """The chosen model: writes `text` and notes what it was asked."""

    def __init__(self, text="the main model", reported=None, companion=None):
        self.text, self.reported, self.calls = text, reported, []
        self.urdu = companion or (lambda: pytest.fail("Urdu was loaded for somebody who does not speak it"))

    def transcribe(self, samples, **options):
        self.calls.append(options)
        return {"text": self.text, **({"language": self.reported} if self.reported else {})}


class Urdu:
    def __init__(self, heard=True, text=SENTENCE):
        self.heard, self.text, self.listened, self.calls = heard, text, 0, 0

    def __call__(self):
        return self

    def heard_urdu(self, samples):
        self.listened += 1
        return self.heard

    def transcribe(self, samples, **_options):
        self.calls += 1
        return {"text": self.text, "language": "ur"}


def recording(seconds=1.0):
    return CapturedAudio(np.full(int(seconds * 16000), 0.1, dtype=np.float32), 16000)


BOTH = Settings(language=None, spoken_languages=["en", "ur"])


def test_urdu_is_offered_and_its_settings_are_valid():
    assert set(language.LANGUAGE_NAMES) == LANGUAGES
    assert BOTH.validate() and Settings(language="ur", spoken_languages=["ur"]).validate()


def test_urdu_goes_to_its_own_recognizer_and_is_recognized_once():
    companion = Urdu()
    main = Main(companion=companion)
    result = engine.transcribe_recording(main, recording(), BOTH)
    assert (result["text"], result["language"]) == (SENTENCE, "ur")
    assert (companion.listened, companion.calls, main.calls) == (1, 1, [])


def test_the_language_is_decided_once_for_a_long_dictation():
    companion = Urdu()
    main, progress = Main(companion=companion), []
    result = engine.transcribe_recording(main, recording(60), BOTH, lambda *step: progress.append(step))
    assert result["chunks"] == 3 and progress == [(1, 3), (2, 3), (3, 3)]
    assert (companion.listened, companion.calls, main.calls) == (1, 3, [])
    assert result["raw_text"] == " ".join([SENTENCE] * 3)


@pytest.mark.parametrize("companion", [Urdu(heard=False), Urdu(text="The players are members of a team"), Urdu(text="")])
@pytest.mark.parametrize("ticked", [["en", "ur"], ["ur", "en"]])
def test_other_languages_go_to_the_chosen_model_which_never_hears_of_urdu(companion, ticked):
    main = Main(companion=companion)
    main.accepts_candidates = True
    result = engine.transcribe_recording(main, recording(), Settings(language=None, spoken_languages=ticked))
    assert (result["text"], result["language"]) == ("The main model", "en")
    assert main.calls == [{"language": "en", "keywords": []}]  # one language is left, so it is named


def test_several_other_languages_are_left_to_the_chosen_model():
    main = Main("Das ist nicht gut", companion=Urdu(heard=False))
    main.accepts_candidates = True
    result = engine.transcribe_recording(main, recording(), Settings(language=None, spoken_languages=["ur", "en", "de"]))
    assert main.calls == [{"language": None, "keywords": [], "candidates": ["en", "de"]}]
    assert result["language"] == "de"


def test_urdu_with_english_words_is_still_urdu():
    mixed = "Don't think میں accept نہیں کر رہا ہوں۔"
    assert engine.transcribe_recording(Main(companion=Urdu(text=mixed)), recording(), BOTH)["language"] == "ur"


def test_only_urdu_ticked_asks_no_question():
    companion = Urdu(heard=False, text="OK")
    result = engine.transcribe_recording(Main(companion=companion), recording(),
                                         Settings(language="ur", spoken_languages=["ur"]))
    assert (result["text"], result["language"], companion.listened) == ("OK", "ur", 0)


def test_without_urdu_nothing_of_it_is_loaded():
    settings = Settings(language=None, spoken_languages=["en", "de"])
    assert language.without_urdu(settings) is settings
    assert engine.transcribe_recording(Main(), recording(), settings)["language"] == "en"


def test_translation_to_english_stays_with_the_model_that_translates():
    main = Main("I am coming tomorrow", reported="en")
    main.supports_translation = main.accepts_candidates = True
    engine.transcribe_recording(main, recording(), replace(BOTH, translate_to_english=True))
    assert main.calls == [{"language": None, "keywords": [], "candidates": ["en", "ur"], "task": "translate"}]
    # A model that cannot translate ignores the tick, and Urdu is written as Urdu.
    result = engine.transcribe_recording(Main(companion=Urdu()), recording(), replace(BOTH, translate_to_english=True))
    assert result["language"] == "ur"


def test_a_copy_without_the_recognizer_says_so_instead_of_writing_nonsense(tmp_path, monkeypatch):
    for there in (False, True):  # no engine; an engine but no model files
        monkeypatch.setattr(urdu, "available", lambda there=there: there)
        main = Main(companion=urdu.Companion(tmp_path))
        with pytest.raises(RuntimeError, match="untick Urdu"):
            engine.transcribe_recording(main, recording(), BOTH)
        assert main.calls == []


def test_the_model_gets_its_companion_when_it_is_loaded(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "load", lambda _root, _name: Main())
    companion = engine.load_recognizer(tmp_path, "turbo").urdu
    assert isinstance(companion, urdu.Companion) and companion.root == tmp_path


def test_the_urdu_files_are_pinned_and_are_no_choice_of_speech_model():
    assert models.URDU_MODEL.id not in models.CATALOG and models.URDU_MODEL.id not in models.PREFERENCE
    assert models.get("urdu") is models.URDU_MODEL
    assert len(models.URDU_MODEL.revision) == 40
    assert all(len(item.sha256) == 64 and item.size > 0 for item in models.URDU_MODEL.files)


def test_the_script_tells_urdu_from_text_in_latin_letters():
    assert language.arabic_script(SENTENCE) == 1.0
    assert language.arabic_script("Please send the proposal.") == language.arabic_script("12 %") == 0.0
    assert language.text_language(SENTENCE, ["en", "ur"]) == "ur"


def test_clean_up_knows_urdu_punctuation():
    settings = Settings(terminal_punctuation=True)
    assert format_transcript("کیا آپ آئیں گے ؟", settings, "ur") == "کیا آپ آئیں گے؟"
    assert format_transcript("ہاں ، ضرور", settings, "ur") == "ہاں، ضرور۔"
    assert format_transcript("ہاں۔", settings, "ur") == "ہاں۔"
    assert format_transcript("yes", settings, "en") == "Yes."


@pytest.mark.skipif(not (urdu.available() and models.installed(ROOT, "urdu")), reason="needs the Urdu engine and its files")
def test_the_real_engine_loads_and_writes_nothing_for_silence():
    recognizer = urdu.Companion(ROOT)()
    silence = np.zeros(32000, dtype=np.float32)
    assert recognizer.heard(silence, ["en", "ur"]) == (None, 0.0) and not recognizer.heard_urdu(silence)
    assert recognizer.transcribe(silence) == {"text": "", "language": "ur"}
    assert recognizer.transcribe(np.random.default_rng(1).normal(0, 0.01, 32000).astype(np.float32))["language"] == "ur"


def test_the_history_names_the_model_that_wrote_the_text():
    assert models.label(models.writer("turbo", "ur")) == "TinyASR Urdu"
    assert models.writer("turbo", "en") == models.writer("turbo", None) == "turbo"
    assert models.label("a model of long ago") == "a model of long ago"


def test_urdu_is_drawn_joined_and_from_the_right():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QApplication

    from whistle.designs import kit

    _application = QApplication.instance() or QApplication([])

    def ink(text):
        image = QImage(400, 40, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.white)
        painter = QPainter(image)
        kit.dictated(painter, 0, 400, 28, text, text, kit.font(kit.UI, 17), "#000000")
        painter.end()
        columns = [x for x in range(400) if any(image.pixelColor(x, y).lightness() < 200 for y in range(40))]
        return columns[0], columns[-1]

    assert ink("yes")[0] < 10 and ink("yes")[1] < 200
    assert ink("میں کل")[0] > 200 and ink("میں کل")[1] > 385


def test_redirected_output_can_carry_urdu(monkeypatch):
    import io
    import sys

    from whistle.__main__ import write_utf8

    written = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(written, encoding="cp1252"))
    monkeypatch.setattr(sys, "stderr", None)  # a windowed program has none
    write_utf8()
    print(SENTENCE, flush=True)
    assert written.getvalue().decode("utf-8").strip() == SENTENCE

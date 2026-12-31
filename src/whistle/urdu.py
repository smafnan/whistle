"""Urdu, recognized by a small model of its own beside the speech model the user chose.

None of the fast models here knows Urdu, so a dictation in Urdu goes to TinyASR (Apache-2.0, a
32 MB model for Hindi, Marathi and Urdu that runs on the processor). When Urdu is ticked together
with other languages, the language detector that comes with it (4 MB) listens to the recording
first; engine.py decides from its answer and from the letters the recognizer writes. Every other
language stays with the chosen model. One language per dictation, as everywhere in this app.

The engine is a library without dependencies, built from pinned source by scripts/build_tinyasr.py
and shipped inside the app. It opens no network connection. Its model files are checked against
their SHA256 by models.py before they are read. Only the speech worker loads any of this, and only
once a dictation needs it.
"""
from __future__ import annotations

import ctypes
import gzip
import json
import os
import sys
from pathlib import Path

import numpy as np

from .language import LANGUAGE_NAMES, URDU

LIBRARY = {"win32": "tinyasr.dll", "darwin": "libtinyasr.dylib"}.get(sys.platform, "libtinyasr.so")
THREADS = 4  # more gained nothing on the development laptop; the cores of a PC differ in speed
_ERROR = 512


def library_path() -> Path:
    """The engine inside the packaged app, or where scripts/build_tinyasr.py writes it."""
    bundled = getattr(sys, "_MEIPASS", None)
    folder = Path(bundled) / "native" if bundled else Path(__file__).resolve().parents[2] / "build" / "native"
    return folder / LIBRARY


def available() -> bool:
    return library_path().is_file()


def _declare(library) -> None:
    pointer, size, text = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p
    floats = ctypes.POINTER(ctypes.c_float)
    for name, result, arguments in (
            ("tinyasr_load", pointer, [text, size, text, size, text, size]),
            ("tinyasr_free", None, [pointer]),
            ("tinyasr_set_threads", None, [pointer, ctypes.c_uint32]),
            ("tinyasr_file_new", pointer, [pointer, text, ctypes.c_uint32, text, size]),
            ("tinyasr_file_push", None, [pointer, floats, size]),
            ("tinyasr_file_finish", None, [pointer]),
            ("tinyasr_file_next", text, [pointer]),
            ("tinyasr_file_free", None, [pointer]),
            ("tinylid_load", pointer, [text, size]),
            ("tinylid_free", None, [pointer]),
            ("tinylid_set_threads", None, [pointer, ctypes.c_uint32]),
            ("tinylid_set_vad", ctypes.c_int32, [pointer, text, size]),
            ("tinylid_detect", ctypes.c_int32, [pointer, floats, size, text, text, size, floats])):
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments


def _samples(samples):
    data = np.ascontiguousarray(samples, dtype=np.float32)
    return data, data.ctypes.data_as(ctypes.POINTER(ctypes.c_float))


class UrduRecognizer:
    """The recognizer interface of this app (see engine.py) for Urdu, and the question before it."""

    supports_translation = False

    def __init__(self, directory: Path):
        if not available():
            raise RuntimeError("The Urdu engine is missing from this copy of the app. Install the app again.")
        library = self._library = ctypes.CDLL(str(library_path()))
        _declare(library)
        model, detector, voice = (gzip.decompress((directory / "models" / name).read_bytes())
                                  for name in ("hi-mr-ur.tzf.gz", "tinylid.bin.gz", "silero_vad.onnx.gz"))
        error = ctypes.create_string_buffer(_ERROR)
        self._model = library.tinyasr_load(model, len(model), voice, len(voice), error, _ERROR)
        if not self._model:
            raise RuntimeError(f"The Urdu model could not be loaded: {error.value.decode('utf-8', 'replace')}")
        self._detector = library.tinylid_load(detector, len(detector))
        if not self._detector or library.tinylid_set_vad(self._detector, voice, len(voice)) != 0:
            raise RuntimeError("The language detector for Urdu could not be loaded.")
        threads = max(1, min(THREADS, (os.cpu_count() or 2) // 2))
        library.tinyasr_set_threads(self._model, threads)
        library.tinylid_set_threads(self._detector, threads)

    def heard_urdu(self, samples) -> bool:
        """The detector's first choice among all languages of this app, not only the ticked ones:
        asked "German or Urdu?" about English, it would often say Urdu."""
        return self.heard(samples, list(LANGUAGE_NAMES))[0] == URDU

    def heard(self, samples, languages: list[str]) -> tuple[str | None, float]:
        """Which of `languages` is spoken and how sure that is, or (None, 0) without speech."""
        data, pointer = _samples(samples)
        found, chance = ctypes.create_string_buffer(32), ctypes.c_float()
        answer = self._library.tinylid_detect(self._detector, pointer, len(data), ",".join(languages).encode(),
                                              found, len(found), ctypes.byref(chance))
        return (found.value.decode(), chance.value) if answer == 1 else (None, 0.0)

    def transcribe(self, samples, *, language: str | None = URDU, keywords: list[str] | None = None,
                   task: str = "transcribe") -> dict:
        # language, keywords and task are accepted for interface parity: this one writes Urdu.
        data, pointer = _samples(samples)
        error = ctypes.create_string_buffer(_ERROR)
        run = self._library.tinyasr_file_new(self._model, URDU.encode(), 0, error, _ERROR)
        if not run:
            raise RuntimeError(f"Urdu could not be recognized: {error.value.decode('utf-8', 'replace')}")
        pieces: list[str] = []
        try:
            self._library.tinyasr_file_push(run, pointer, len(data))
            self._library.tinyasr_file_finish(run)
            while (answer := self._library.tinyasr_file_next(run)) is not None:
                pieces.extend(str(piece["text"]) for piece in json.loads(answer))
        finally:
            self._library.tinyasr_file_free(run)
        return {"text": " ".join(piece.strip() for piece in pieces if piece.strip()), "language": URDU}


class Companion:
    """The Urdu recognizer beside a speech model: loaded when it is first called, then kept."""

    def __init__(self, root: Path):
        self.root = root
        self._recognizer: UrduRecognizer | None = None

    def __call__(self) -> UrduRecognizer:
        if self._recognizer is None:
            from . import models

            if not available() or not models.installed(self.root, models.URDU_MODEL.id):
                raise RuntimeError("Urdu is ticked, but its recognizer is missing from this copy of Whistle. Install "
                                   "Whistle again, or untick Urdu in Settings.")
            self._recognizer = UrduRecognizer(models.verify(self.root, models.URDU_MODEL.id))
        return self._recognizer

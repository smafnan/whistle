"""Shared by every test module."""
from __future__ import annotations

import sys

import pytest

if sys.platform == "darwin":
    # The tests are about the rules, on a computer that may run every model; a Mac lacks one of them.
    from whistle import models

    models.CATALOG.clear()
    models.CATALOG.update(models.EVERY_MODEL)
    models.PREFERENCE = ("cohere", "cohere_nano", "turbo_gpu", "turbo", "parakeet", "whisper_small", "parakeet_en",
                         "whistle")
    models._GPU_ENGINES = ("gguf", "openvino")


@pytest.fixture(autouse=True)
def no_real_downloads(monkeypatch):
    """No test starts the real model downloader or asks the model hub for files.

    The app can start a download by itself, so a test that reaches one by accident must fail
    instead of going online. A test about downloads puts its own stand-in in place."""
    import huggingface_hub

    from whistle import ui

    class NoProcess:
        def __init__(self, *args, **options):
            raise AssertionError("A test reached the real model downloader (whistle.ui.QProcess).")

    def no_hub(*args, **options):
        raise AssertionError("A test reached the model hub (huggingface_hub.snapshot_download).")

    monkeypatch.setattr(ui, "QProcess", NoProcess)
    monkeypatch.setattr(huggingface_hub, "snapshot_download", no_hub)


@pytest.fixture(autouse=True)
def an_everyday_desktop(monkeypatch):
    """A screen without a real desktop, as on a test computer, has no tray; the tests are about one that has."""
    from whistle import desktop

    monkeypatch.setattr(desktop, "has_tray", lambda: True)


@pytest.fixture(autouse=True)
def sand_unless_asked(monkeypatch):
    """Every test starts in the sand design, the look that parts built without a controller have.

    The design in use is one value for the whole process; a test that chooses another
    must not change what the next test sees."""
    from whistle import designs, theme

    monkeypatch.setattr(theme, "system_theme", lambda: "dark")  # whatever this PC is set to
    designs.use("sand")
    yield
    designs.use("sand")
    if theme.active() not in (theme.DARK, theme.LIGHT):  # another design's colours were on
        theme.use(theme.DARK)


# On a Mac: keys that a Mac keyboard lacks, the default key and paste keys of other systems, and
# the Windows build of the smallest speech engine. tests/test_mac.py tries the Mac's own.
NOT_ON_A_MAC = {
    "test_settings_capture_a_key_by_pressing_it", "test_single_key_uses_the_hook_and_chords_use_registered_hotkeys",
    "test_settings_capture_runs_off_the_ui_thread_and_reports_back", "test_paste_keystrokes_are_what_they_say",
    "test_failed_hotkey_registration_keeps_preview_and_settings_available",
    "test_copy_only_puts_the_text_on_the_clipboard_and_never_types",
    "test_hands_free_overlay_names_the_key_and_survives_each_utterance",
    "test_hold_or_toggle_long_press_stops_on_release", "test_handy_style_defaults_and_parakeet_choice_round_trip",
    "test_settings_offer_every_delivery_method_and_the_write_again_shortcut",
    "test_single_keys_and_chords_are_both_valid_shortcuts", "test_key_names_map_to_virtual_keys",
    "test_paste_marks_text_private_sends_ctrl_v_and_restores_previous_formats",
    "test_a_scene_says_what_the_window_knows", "test_nonobject_runtime_manifest_reports_repair_action",
    "test_runtime_rejects_tampered_dll_even_when_manifest_forges_matching_hash",
    "test_runtime_accepts_both_architectures_only_when_frozen_hashes_match",
    "test_other_keys_pass_untouched_while_a_swallowed_trigger_is_held", "test_gguf_model_needs_a_gpu",
    "test_first_run_shows_the_guide_until_done_and_remembers_it", "test_quick_check_reports_engine_and_key",
    "test_key_names_and_advice", "test_main_window_explains_the_key_and_where_text_goes",
}


def pytest_collection_modifyitems(items):
    if sys.platform == "darwin":
        for item in items:
            if getattr(item, "originalname", item.name) in NOT_ON_A_MAC or item.name in NOT_ON_A_MAC:
                item.add_marker(pytest.mark.skip(reason="about keys or files of other systems"))

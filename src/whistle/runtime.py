"""Download verified, version-pinned public artifacts only on explicit setup."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import urllib.request
import zipfile
from pathlib import Path

from .desktop import data_directory

ENGINE_REVISION = "c7c415a3d1b3d929014bc6e866d51ebb971f7089"
MODEL_REVISION = "b358ddadd89b7a713b5aa131f23032d3cca1b251"
MODEL_SHA256 = "b6e02f048568ac5d01a2042556c658061e699acbc0aa2a1439f52f3d461dffeb"
WHEELS = {
    "AMD64": ("win_amd64", "4f5fc86abfc50d551cdb237a34b501f36d82d4b6f5911ee7bec4e9532d44dd95"),
    "ARM64": ("win_arm64", "39806d54910c207cd0ac5dc60009c8c5330072ef729711d74061faf0e99e7a6c"),
}
if sys.platform == "darwin":
    WHEELS = {"ARM64": ("macosx_11_0_arm64", "ad1cba80ede4c058692370964eec4d881a1fdc80014f7210b2d13891bad7d1c6")}
elif sys.platform.startswith("linux"):
    WHEELS |= {
        "X86_64": ("manylinux2014_x86_64", "a0fc2f682ef18525d4d18583081ac31c1f6f211abe6c0b3bee44811ed7e0347e"),
        "AARCH64": ("manylinux2014_aarch64", "f2f30a1178856025ab4bf75ef75e1bf28b8d0552cdd5614f7d06cedc1f713606"),
    }
_SUFFIX = {"win32": "dll", "darwin": "dylib"}.get(sys.platform, "so")
LIBRARY = f"libneedle.{_SUFFIX}"
LIBRARY_SHA256 = {
    "AMD64": "de2e2c39cd311fbd9971fad4736abc329ed970653674c203e149c4ef27fd1c62",
    "ARM64": "a4b13bfde65a188982c309b52133ab4ad7d0e63a9b46ba55c3b76a1d32927f7a",
    "X86_64": "8a73ef74e895d3d8f5b1ef64667fb24874b16aab53d599a2071b7e4647b1d116",
    "AARCH64": "3f8f5a009e6d447a559f40cad2cb45720f3421551d97b14f6fa2a3d315fd57d6",
}
if sys.platform == "darwin":
    LIBRARY_SHA256["ARM64"] = "6c3d79e04c48656b275feb9b4157b43fc20a6efbb5993d0aff9e6414eaef21be"


def app_directory() -> Path:
    """Where settings and models are: beside the program on Windows, else in the user's own folder."""
    if getattr(sys, "frozen", False):
        return data_directory() or Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def find_bundled_portaudio() -> None:
    """Linux: `sounddevice` asks the system for PortAudio, which many computers lack; ours is bundled."""
    if not (getattr(sys, "frozen", False) and sys.platform.startswith("linux")):
        return
    import ctypes.util

    of_the_system = ctypes.util.find_library
    bundled = Path(sys.executable).resolve().parent / "_internal" / "libportaudio.so.2"

    def find(name: str):
        return str(bundled) if name == "portaudio" and bundled.is_file() else of_the_system(name)

    ctypes.util.find_library = find


def adopt_bundled_models(root: Path, bundle: Path | None = None) -> None:
    """Make the speech models inside a packaged copy (macOS, Linux) appear in the user's folder.

    Links, not copies: they take no room, and they are renewed at every start because an AppImage
    is mounted somewhere else each time. A real file (a model downloaded later) is never replaced."""
    if bundle is None:
        if not getattr(sys, "frozen", False) or data_directory() is None:
            return
        program = Path(sys.executable).resolve().parent
        bundle = program.parent / "Resources" / "models" if sys.platform == "darwin" else program / "_internal" / "models"
    if not bundle.is_dir():
        return
    for source in bundle.rglob("*"):
        if source.is_dir():
            continue
        link = root / "models" / source.relative_to(bundle)
        if link.is_symlink():
            if os.readlink(link) == str(source):
                continue
            link.unlink()
        elif link.exists():
            continue
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(source)


def configure_environment(root: Path) -> None:
    os.environ["NEEDLE_TELEMETRY"] = "0"
    os.environ["DO_NOT_TRACK"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["NEEDLE3_LIB_PATH"] = str(root / "models" / LIBRARY)
    os.environ["NEEDLE_WHISTLE_WEIGHTS"] = str(root / "models" / "whistle.cact")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _download(url: str, target: Path, expected: str) -> None:
    if target.is_file() and sha256(target) == expected:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".partial")
    request = urllib.request.Request(url, headers={"User-Agent": "Whistle"})
    try:
        with urllib.request.urlopen(request, timeout=60) as source, partial.open("wb") as output:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                output.write(block)
        if sha256(partial) != expected:
            raise RuntimeError(f"Integrity check failed for {target.name}; setup aborted.")
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def download_runtime(root: Path) -> dict:
    if platform.machine().upper() not in WHEELS:
        raise RuntimeError("This model runs on 64-bit Windows and Linux, and on a Mac with an Apple chip.")
    tag, wheel_hash = WHEELS[platform.machine().upper()]
    wheel_name = f"cactus_needle-3.1.0-py3-none-{tag}.whl"
    wheel = root / ".cache" / wheel_name
    _download(f"https://huggingface.co/Cactus-Compute/needle3/resolve/{ENGINE_REVISION}/python/{wheel_name}",
              wheel, wheel_hash)
    models = root / "models"
    models.mkdir(parents=True, exist_ok=True)
    library = models / LIBRARY
    with zipfile.ZipFile(wheel) as archive:
        data = archive.read(f"needle/libneedle3.{_SUFFIX}")
    temporary = library.with_suffix(f".{_SUFFIX}.partial")
    temporary.write_bytes(data)
    os.replace(temporary, library)
    weights = models / "whistle.cact"
    _download(f"https://huggingface.co/Cactus-Compute/whistle/resolve/{MODEL_REVISION}/whistle.cact",
              weights, MODEL_SHA256)
    manifest = {
        "package": "cactus-needle==3.1.0", "architecture": tag,
        "engine_revision": ENGINE_REVISION, "model_revision": MODEL_REVISION,
        "model_sha256": MODEL_SHA256, "library_sha256": sha256(library),
        "wheel_sha256": wheel_hash,
    }
    (models / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def verify_runtime(root: Path) -> dict:
    models = root / "models"
    try:
        manifest = json.loads((models / "manifest.json").read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("Runtime manifest must be an object.")
        library, weights = models / LIBRARY, models / "whistle.cact"
        expected_library = LIBRARY_SHA256.get(platform.machine().upper())
        if sha256(weights) != MODEL_SHA256 or sha256(library) != expected_library:
            raise RuntimeError("Model/runtime checksum mismatch. Install Whistle again.")
        architecture = WHEELS.get(platform.machine().upper(), (None, None))[0]
        if manifest["architecture"] != architecture:
            raise RuntimeError("Runtime architecture mismatch. Install Whistle for this kind of computer.")
        return manifest
    except (OSError, ValueError, KeyError) as exc:
        raise RuntimeError("The Cactus Whistle runtime is not ready. Install Whistle again.") from exc


_crash_files = []  # open for as long as the process runs: faulthandler writes into them


def record_crashes(root: Path, part: str) -> bool:
    """On macOS and Linux: if this process crashes in native code, write down where, in
    data/crash-<part>.txt: names of functions only, never text or sound. What an earlier run
    left is kept as crash-<part>-before.txt. True when the last run ended that way."""
    if sys.platform == "win32":  # Windows also reports errors there that a library handles by itself
        return False
    import faulthandler

    path = root / "data" / f"crash-{part}.txt"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        crashed = path.is_file() and path.stat().st_size > 0
        if crashed:
            path.replace(path.with_name(f"crash-{part}-before.txt"))
        _crash_files.append(path.open("w", encoding="utf-8"))
        faulthandler.enable(_crash_files[-1])
    except OSError:
        return False
    return crashed

"""Build the packages for macOS and Linux. Run it on the system it builds for:

    python scripts/build_unix.py            the app, then its packages in releases/
    python scripts/build_unix.py --app      the app only, in dist/

macOS (Apple chip): Whistle-v<version>-macos-arm64.dmg
Linux (x86_64):     whistle_<version>_amd64.deb and Whistle-v<version>-linux-x86_64.AppImage

Needs the packages of requirements-unix.lock.txt, the bundled models
(`python -m whistle --download whistle`, `cohere_nano`, `parakeet` and `urdu`) and the Urdu engine
(`python scripts/build_tinyasr.py`). For the AppImage,
APPIMAGETOOL names the appimagetool program. Windows has its own scripts, Build.ps1 and so on.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST, WORK, RELEASES = ROOT / "dist", ROOT / "build" / "package", ROOT / "releases"
MAC = sys.platform == "darwin"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
NAME, COMMAND = "Whistle", "whistle"
COMMENT = "Dictate into any text field with one key"
FOLDERS = ("cohere-transcribe-2.0-nano", "parakeet-tdt-0.6b-v3", "tinyasr-urdu")
sys.path.insert(0, str(ROOT / "src"))


def run(*command, **options) -> None:
    print("+", *command, flush=True)
    subprocess.run([str(part) for part in command], check=True, **options)


def icons(folder: Path, sizes: tuple[int, ...]) -> None:
    """The app's own mark as PNG files, drawn by the default design."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtGui import QGuiApplication

    from whistle import designs

    application = QGuiApplication.instance() or QGuiApplication([])
    folder.mkdir(parents=True, exist_ok=True)
    for size in sizes:
        pixmap = designs.get(designs.DEFAULT).pixmap(size)
        pixmap.setDevicePixelRatio(1)
        if not pixmap.save(str(folder / f"{size}.png")):
            raise RuntimeError(f"The icon could not be drawn at {size} pixels.")
    del application


def add_models(target: Path) -> None:
    """The models every copy brings along, with the engine library of the smallest one."""
    from whistle import models
    from whistle.runtime import LIBRARY

    for model in ("whistle", "cohere_nano", "parakeet", "urdu"):
        models.verify(ROOT, model)
    target.mkdir(parents=True)
    for name in (LIBRARY, "whistle.cact", "manifest.json"):
        shutil.copy2(ROOT / "models" / name, target / name)
    for folder in FOLDERS:
        shutil.copytree(ROOT / "models" / folder, target / folder, ignore=shutil.ignore_patterns(".cache", "*.partial"))


def add_documents(target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for name in ("LICENSE", "THIRD_PARTY.md"):
        shutil.copy2(ROOT / name, target / name)
    shutil.copy2(ROOT / "docs" / "USER_GUIDE.md", target / "USER_GUIDE.md")
    run(sys.executable, ROOT / "scripts" / "collect_licenses.py", "--to", target / "licenses")


def build_app() -> Path:
    if MAC:
        iconset = WORK / f"{NAME}.iconset"
        shutil.rmtree(iconset, ignore_errors=True)
        icons(iconset, (16, 32, 64, 128, 256, 512, 1024))
        for size in (16, 32, 128, 256, 512):
            shutil.copy2(iconset / f"{size}.png", iconset / f"icon_{size}x{size}.png")
            shutil.copy2(iconset / f"{2 * size}.png", iconset / f"icon_{size}x{size}@2x.png")
        for size in (16, 32, 64, 128, 256, 512, 1024):
            (iconset / f"{size}.png").unlink()
        run("iconutil", "-c", "icns", iconset, "-o", WORK / f"{NAME}.icns")
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN", ROOT / f"{NAME}.spec", cwd=ROOT)
    if MAC:
        app = DIST / f"{NAME}.app"
        # The models go in as plain resources after PyInstaller is done: it would sign the engine
        # library again, and its checksum, which the app checks, would no longer be right.
        add_models(app / "Contents" / "Resources" / "models")
        add_documents(app / "Contents" / "Resources" / "documents")
        run("codesign", "--force", "--sign", "-", app)
        run("codesign", "--verify", "--strict", app)
        return app
    app = DIST / NAME
    add_models(app / "_internal" / "models")
    add_documents(app / "documents")
    return app


def desktop_entry(executable: str) -> str:
    return textwrap.dedent(f"""\
        [Desktop Entry]
        Type=Application
        Name={NAME}
        Comment={COMMENT}
        Exec={executable}
        Icon={COMMAND}
        Terminal=false
        Categories=Utility;AudioVideo;
        Keywords=dictation;speech;voice;
        StartupWMClass={NAME}
        """)


def deb(app: Path) -> Path:
    tree = WORK / "deb"
    shutil.rmtree(tree, ignore_errors=True)
    shutil.copytree(app, tree / "opt" / COMMAND, symlinks=True)
    (tree / "usr" / "bin").mkdir(parents=True)
    (tree / "usr" / "bin" / COMMAND).symlink_to(f"/opt/{COMMAND}/{NAME}")
    applications = tree / "usr" / "share" / "applications"
    applications.mkdir(parents=True)
    (applications / f"{COMMAND}.desktop").write_text(desktop_entry(COMMAND), encoding="utf-8")
    icons(WORK / "icons", (48, 64, 128, 256, 512))
    for size in (48, 64, 128, 256, 512):
        place = tree / "usr" / "share" / "icons" / "hicolor" / f"{size}x{size}" / "apps"
        place.mkdir(parents=True)
        shutil.copy2(WORK / "icons" / f"{size}.png", place / f"{COMMAND}.png")
    documents = tree / "usr" / "share" / "doc" / COMMAND
    documents.mkdir(parents=True)
    shutil.copy2(ROOT / "LICENSE", documents / "copyright")
    size = sum(path.lstat().st_size for path in tree.rglob("*") if not path.is_dir()) // 1024
    (tree / "DEBIAN").mkdir()
    (tree / "DEBIAN" / "control").write_text(textwrap.dedent(f"""\
        Package: {COMMAND}
        Version: {VERSION}
        Section: utils
        Priority: optional
        Architecture: amd64
        Installed-Size: {size}
        Depends: libc6 (>= 2.35), libasound2t64 | libasound2, libegl1, libgl1, libfontconfig1, libdbus-1-3, libx11-6
        Recommends: libvulkan1, mesa-vulkan-drivers, pulseaudio-utils
        Maintainer: {NAME} contributors <whistle@localhost>
        Description: {COMMENT}
         Speech is recognized on this computer; no recording leaves it.
        """), encoding="utf-8")
    result = RELEASES / f"{COMMAND}_{VERSION}_amd64.deb"
    # The models hardly shrink: a fast compression keeps installing quick.
    run("dpkg-deb", "--root-owner-group", "-Zzstd" if shutil.which("zstd") else "-Zxz", "-z3", "--build", tree, result)
    return result


def appimage(app: Path) -> Path:
    tree = WORK / f"{NAME}.AppDir"
    shutil.rmtree(tree, ignore_errors=True)
    shutil.copytree(app, tree / "app", symlinks=True)
    icons(WORK / "icons", (256,))
    shutil.copy2(WORK / "icons" / "256.png", tree / f"{COMMAND}.png")
    (tree / f"{COMMAND}.desktop").write_text(desktop_entry(COMMAND), encoding="utf-8")
    start = tree / "AppRun"
    start.write_text(f'#!/bin/sh\nexec "$(dirname "$(readlink -f "$0")")/app/{NAME}" "$@"\n', encoding="utf-8")
    start.chmod(0o755)
    result = RELEASES / f"{NAME}-v{VERSION}-linux-x86_64.AppImage"
    run(os.environ.get("APPIMAGETOOL", "appimagetool"), "--no-appstream", tree, result,
        env={**os.environ, "ARCH": "x86_64", "APPIMAGE_EXTRACT_AND_RUN": "1"})
    return result


def dmg(app: Path) -> Path:
    tree = WORK / "dmg"
    shutil.rmtree(tree, ignore_errors=True)
    tree.mkdir(parents=True)
    run("ditto", app, tree / app.name)
    (tree / "Applications").symlink_to("/Applications")
    shutil.copy2(ROOT / "docs" / "MAC.md", tree / "Read me first.txt")
    result = RELEASES / f"{NAME}-v{VERSION}-macos-arm64.dmg"
    result.unlink(missing_ok=True)
    run("hdiutil", "create", "-volname", NAME, "-srcfolder", tree, "-format", "UDZO", "-ov", result)
    return result


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    app = build_app()
    if "--app" in sys.argv:
        return
    RELEASES.mkdir(exist_ok=True)
    for package in ([dmg(app)] if MAC else [deb(app), appimage(app)]):
        digest = hashlib.sha256()
        with package.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        package.with_name(package.name + ".sha256").write_text(f"{digest.hexdigest()}  {package.name}\n")
        print(f"{package.name}: {package.stat().st_size / 1e9:.2f} GB, SHA256 {digest.hexdigest()}")
        if package.stat().st_size >= 2 << 30:
            raise SystemExit("A release file must stay under 2 GiB.")


if __name__ == "__main__":
    main()

"""Build the engine that recognizes Urdu (tinyasr, Apache-2.0) from its pinned source.

    python scripts/build_tinyasr.py            writes build/native/<library>

Needs Git and a Rust toolchain (cargo) of the system it builds for. The commit names the exact
source: Git refuses any other content under it. The library has no dependencies besides the
system's own, opens no network connection, and is shipped inside the app by the .spec file.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "https://github.com/dkaraush/tinyasr.git"
COMMIT = "c2e03f26442ab2e4b9e14c3919a85eede2f86d84"
WORK, TARGET = ROOT / "build" / "tinyasr", ROOT / "build" / "native"
LIBRARY = {"win32": "tinyasr.dll", "darwin": "libtinyasr.dylib"}.get(sys.platform, "libtinyasr.so")


def git(*arguments: str) -> str:
    return subprocess.run(["git", "-C", str(WORK), *arguments], check=True, capture_output=True, text=True).stdout.strip()


def main() -> None:
    if not (WORK / ".git").is_dir():
        WORK.mkdir(parents=True, exist_ok=True)
        git("init", "-q")
        git("sparse-checkout", "set", "src", "include")  # not the speech models of every language
    git("fetch", "-q", "--depth", "1", "--filter=blob:none", SOURCE, COMMIT)
    # The files left out are asked for by nobody; those checked out come from the same address.
    git("config", "remote.origin.url", SOURCE)
    git("config", "remote.origin.promisor", "true")
    git("checkout", "-q", "--force", COMMIT)
    if git("rev-parse", "HEAD") != COMMIT:
        raise SystemExit("The source is not the pinned one.")
    environment = dict(os.environ)
    if sys.platform == "win32":  # no Visual C++ runtime to install
        environment["RUSTFLAGS"] = "-C target-feature=+crt-static"
    if sys.platform == "darwin":
        environment["MACOSX_DEPLOYMENT_TARGET"] = "14.0"
    subprocess.run(["cargo", "rustc", "--release", "--lib", "--features", "c-api", "--crate-type", "cdylib"],
                   cwd=WORK, env=environment, check=True)
    TARGET.mkdir(parents=True, exist_ok=True)
    shutil.copy2(WORK / "target" / "release" / LIBRARY, TARGET / LIBRARY)
    shutil.copy2(WORK / "LICENSE", TARGET / "TinyASR-Apache-2.0.txt")
    print("Built", TARGET / LIBRARY)


if __name__ == "__main__":
    main()

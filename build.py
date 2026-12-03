"""Build and package StatemachineDesigner with PyInstaller (--onedir for LGPLv3)."""

import os
import platform
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

NAME = "StatemachineDesigner"
BUILD = Path("build")
DIST = Path("dist")
RELEASE = Path("release")

# "mode": "--onedir" keeps Qt/PySide6 shared libraries replaceable (LGPL-3.0).
PLATFORMS = {
    "linux": {"os": "linux", "mode": "--onedir", "archive": "tar.gz"},
    "win32": {"os": "windows", "mode": "--onedir", "archive": "zip"},
    # "darwin": {"os": "macos", "mode": "--onedir", "archive": "zip"},
}

ARCHS = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}

EXCLUDED_PYSIDE6_MODULES = (
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
)


def version():
    """Tag name (e.g. v1.0.0) on a tag build, 'dev' otherwise."""
    if os.environ.get("GITHUB_REF_TYPE") == "tag":
        return os.environ["GITHUB_REF_NAME"]
    return "dev"


def arch():
    machine = platform.machine().lower()
    return ARCHS.get(machine, machine)


def write_entrypoint():
    """Generate a top-level launcher so package-relative imports resolve cleanly."""
    BUILD.mkdir(exist_ok=True)
    entry = BUILD / "pyinstaller_entry.py"
    entry.write_text(
        "from statemachine_designer.statemachine_designer import main\n"
        "raise SystemExit(main())\n",
        encoding="utf-8",
    )
    return entry


def build(cfg):
    entry = write_entrypoint()
    sep = os.pathsep
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--windowed",
        cfg["mode"],
        "--name", NAME,
        "--paths", "src",
        "--copy-metadata", "statemachine-designer",
        "--collect-data", "jsonschema_specifications",
        f"--add-data=schemas/foundation-smd-5.schema.json{sep}schemas",
        f"--add-data=help/help.html{sep}help",
        f"--add-data=src/statemachine_designer/statemachine_designer.png{sep}statemachine_designer",
        "--icon=src/statemachine_designer/statemachine_designer.png",
        *(f"--exclude-module={mod}" for mod in EXCLUDED_PYSIDE6_MODULES),
        str(entry),
    ]
    print(f"Command: {' '.join(cmd)}")
    subprocess.run(cmd, check=True)


def bundle_licenses(bundle_dir):
    """Copy project and third-party license files into the distributed directory."""
    shutil.copy2("LICENSE", bundle_dir / "LICENSE")
    shutil.copy2("THIRD-PARTY-NOTICES.md", bundle_dir / "THIRD-PARTY-NOTICES.md")
    licenses_dest = bundle_dir / "LICENSES"
    shutil.rmtree(licenses_dest, ignore_errors=True)
    shutil.copytree("LICENSES", licenses_dest)


def package(cfg):
    bundle_dir = DIST / NAME
    bundle_licenses(bundle_dir)

    base = f"{NAME}-{version()}-{cfg['os']}-{arch()}"
    shutil.rmtree(RELEASE, ignore_errors=True)
    RELEASE.mkdir()

    if cfg["archive"] == "tar.gz":
        dest = RELEASE / f"{base}.tar.gz"
        with tarfile.open(dest, "w:gz") as tar:
            tar.add(bundle_dir, arcname=bundle_dir.name)
    elif cfg["archive"] == "zip":
        dest = RELEASE / f"{base}.zip"
        if sys.platform == "darwin":
            app_bundle = DIST / f"{NAME}.app"
            target = app_bundle if app_bundle.exists() else bundle_dir
            subprocess.run(["ditto", "-c", "-k", "--keepParent",
                            str(target), str(dest)], check=True)
        else:
            shutil.make_archive(str(RELEASE / base), "zip",
                                root_dir=DIST, base_dir=bundle_dir.name)
    else:
        raise ValueError(f"Unsupported archive format: {cfg['archive']}")

    print(f"Package: {dest}")


def main():
    cfg = PLATFORMS.get(sys.platform)
    if cfg is None:
        sys.exit(f"Unsupported platform: {sys.platform} "
                 f"(supported: {', '.join(PLATFORMS)})")
    print(f"Platform: {sys.platform} ({arch()}), version: {version()}")
    build(cfg)
    package(cfg)


if __name__ == "__main__":
    main()

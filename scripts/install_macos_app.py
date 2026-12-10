#!/usr/bin/env python3
"""Install a native macOS journal window with a configurable external agent."""

import argparse
import hashlib
import json
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path


def pin_to_dock(app):
    result = subprocess.run(
        ["defaults", "export", "com.apple.dock", "-"], capture_output=True, check=True
    )
    preferences = plistlib.loads(result.stdout)
    target = app.resolve().as_uri() + "/"
    for item in preferences.get("persistent-apps", []):
        existing = item.get("tile-data", {}).get("file-data", {}).get("_CFURLString", "")
        if existing.rstrip("/") == target.rstrip("/"):
            return
    tile = {
        "tile-data": {
            "file-data": {"_CFURLString": target, "_CFURLStringType": 15},
            "file-label": app.stem,
            "file-type": 41,
        },
        "tile-type": "file-tile",
    }
    subprocess.run(
        [
            "defaults",
            "write",
            "com.apple.dock",
            "persistent-apps",
            "-array-add",
            plistlib.dumps(tile).decode(),
        ],
        check=True,
    )
    subprocess.run(["killall", "Dock"], check=False, capture_output=True)


def main():
    root = Path(__file__).resolve().parents[1]
    support = Path.home() / "Library/Application Support/Blaze Athletics"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--app-path", type=Path, default=Path.home() / "Applications/Blaze Athletics.app"
    )
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--workspace", type=Path, default=root)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--provider", choices=("codex", "claude", "custom"))
    parser.add_argument(
        "--chat-url", help="Personal chat link, saved only in the local journal folder"
    )
    parser.add_argument("--port", type=int, default=8876)
    parser.add_argument("--pin", action="store_true", help="Keep the installed app in the Dock")
    parser.add_argument("--open", action="store_true", help="Open the installed app")
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        parser.error("Run this installer with Python 3.10 or newer.")
    if sys.platform != "darwin":
        parser.error(
            "The native window currently supports macOS. Browser tracking and journal tools remain cross-platform."
        )
    if not shutil.which("swiftc"):
        parser.error("Install Apple Command Line Tools with xcode-select --install, then retry.")
    data = (
        args.data_dir
        or (root / "data" if (root / "data/fitness.sqlite3").exists() else support / "data")
    ).resolve()
    data.mkdir(parents=True, exist_ok=True)
    data.chmod(0o700)
    app = args.app_path.expanduser().absolute()
    app.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="blaze-desktop-") as temporary:
        bundle = Path(temporary) / app.name
        contents = bundle / "Contents"
        resources = contents / "Resources"
        executable = contents / "MacOS/Blaze"
        executable.parent.mkdir(parents=True)
        resources.mkdir()
        shutil.copytree(
            root / "src",
            resources / "engine/src",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        shutil.copy2(root / "src/fitness_tracker/web/assets/blaze.icns", resources / "blaze.icns")
        info = {
            "CFBundleName": "Blaze Athletics",
            "CFBundleDisplayName": "Blaze Athletics",
            "CFBundleIdentifier": "local.blazeathletics.desktop",
            "CFBundleExecutable": "Blaze",
            "CFBundleIconFile": "blaze.icns",
            "CFBundleVersion": "2.0",
            "CFBundleShortVersionString": "2.0",
            "CFBundlePackageType": "APPL",
            "NSHighResolutionCapable": True,
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
            "LSMinimumSystemVersion": "12.0",
        }
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        config = {
            "python": str(args.python.absolute()),
            "data_dir": str(data),
            "workspace": str(args.workspace.resolve()),
            "port": args.port,
            "workspace_id": hashlib.sha256(str(data).encode()).hexdigest()[:20],
        }
        (resources / "desktop.json").write_text(json.dumps(config))
        print("Building the native window…", flush=True)
        subprocess.run(
            [
                "swiftc",
                "-O",
                "-swift-version",
                "5",
                "-target",
                platform.machine() + "-apple-macosx12.0",
                "-framework",
                "AppKit",
                "-framework",
                "WebKit",
                str(root / "native/macos/Blaze.swift"),
                "-o",
                str(executable),
            ],
            check=True,
        )
        subprocess.run(
            ["codesign", "--force", "--deep", "--sign", "-", str(bundle)],
            check=True,
            capture_output=True,
        )
        if app.exists():
            backups = support / "previous-apps"
            backups.mkdir(parents=True, exist_ok=True)
            shutil.move(
                str(app), str(backups / (datetime.now().strftime("%Y%m%d-%H%M%S-") + app.name))
            )
        shutil.copytree(bundle, app)
    if args.provider or args.chat_url is not None:
        sys.path.insert(0, str(root / "src"))
        from fitness_tracker.desktop import agent_settings

        path = data / "desktop-agent.json"
        previous = json.loads(path.read_text()) if path.exists() else {}
        config = agent_settings(
            {
                "provider": args.provider or previous.get("provider", "codex"),
                "target": args.chat_url
                if args.chat_url is not None
                else previous.get("target", ""),
            }
        )
        path.write_text(json.dumps(config))
        path.chmod(0o600)
    if args.pin:
        pin_to_dock(app)
    if args.open:
        subprocess.run(["open", str(app)], check=True)
    print(f"Installed: {app}\nJournal: {data}\nAgent settings can be changed inside the app.")


if __name__ == "__main__":
    main()

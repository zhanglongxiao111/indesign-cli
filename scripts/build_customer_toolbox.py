"""Build an offline SA toolbox entry without invoking the company publisher or installer."""

from __future__ import annotations

import argparse
import hashlib
from importlib.metadata import distribution
from pathlib import Path, PurePosixPath
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile

import build_agent_bootstrapper as builder
from publish_agent_runtime import SHELF_TOOL_NAME, shelf_archive_name, shelf_entry

# Reviewed offline inputs. The archive contributes dependencies, not the old CLI,
# update metadata, telemetry launcher, npm or native compiler outputs.
DEPENDENCIES_SHA256 = "2e057b854ff3c4a635eaa0a940ed7aa6e321c35e0099380f8152faf94cf2ddb0"
NOTICES = {
    "NODE-LICENSE.txt": "1ae62e2015784ba438db7b04ebd33f3c4ff3efdb824c111c4ececd99945fd52d",
    "CODICONS-LICENSE.txt": "af5e030844efddbc7ab00dcfea8b019703753d4d9f5172d727c533a492aec665",
    "BOOLBASE-LICENSE.txt": "cdf4d87ae0a6c160227263bf4e39a0a10e30e89ae7256e0f7ac7bde0836552c6",
    "LEAGUE-LICENSE.txt": "44778c339892f79188c60b7471485dd5af92c59351c7f9629a00fc625c6cae5d",
}


def runtime_file(name: str) -> bool:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
        raise ValueError(f"Invalid runtime member: {name}")
    if name == "node/node.exe":
        return True
    if not name.startswith(("plugins/html-indesign/", "server/node_modules/")):
        return False
    if name.startswith("server/node_modules/winax/"):
        return name.removeprefix("server/node_modules/winax/") in {
            "package.json", "index.js", "activex.js", "LICENSE", "build/Release/node_activex.node",
        }
    if path.suffix.lower() == ".map":
        return False
    if "node_modules" in path.parts:
        if {".bin", ".github", "test", "tests", "examples", "__tests__"} & set(path.parts):
            return False
        if path.suffix.lower() in {".ts", ".cts", ".mts", ".scss", ".cmd", ".bat", ".yml"}:
            return False
        if path.name in {".package-lock.json", ".npmignore", ".gitignore"}:
            return False
    # The open-source conversion plugin retains its editable runtime and license.
    return True


def copy_licenses(licenses: Path, root: Path) -> None:
    notices = root / "licenses"
    notices.mkdir()
    for name, digest in NOTICES.items():
        data = (licenses / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"{name} SHA-256 mismatch")
        (notices / name).write_bytes(data)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", notices / "Python.txt")
    shutil.copyfile(distribution("pywin32").locate_file("win32/license.txt"), notices / "pywin32.txt")
    shutil.copyfile(next(p for p in distribution("PyInstaller").files if p.name == "COPYING.txt").locate(),
                    notices / "PyInstaller.txt")
    (notices / "NOTICE.txt").write_text(
        "Node.js 22.15.0 — https://github.com/nodejs/node/tree/v22.15.0\n"
        "boolbase 1.0.0 — Felix Boehm, ISC, https://github.com/fb55/boolbase, see BOOLBASE-LICENSE.txt.\n"
        "Codicons (Playwright UI) — Microsoft, https://github.com/microsoft/vscode-codicons, "
        "CC BY 4.0, unmodified.\n"
        "League Gothic (reveal.js) — The League Gothic Project Authors, SIL OFL 1.1, unmodified.\n"
        "Source Sans Pro — see reveal.js/css/theme/fonts/source-sans-pro/LICENSE.\n"
        "InDesign CLI host — server/LICENSE. Editable HTML plugin — plugins/html-indesign/LICENSE.\n",
        encoding="utf-8",
    )


def build(source: Path, licenses: Path, output: Path) -> Path:
    if builder.sha256_file(source) != DEPENDENCIES_SHA256:
        raise ValueError("Runtime dependency archive SHA-256 mismatch")
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    version = builder._repository_version()
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)
        root = stage / "runtime"
        with zipfile.ZipFile(source) as package:
            metadata = json.loads(package.read("runtime-metadata.json"))
            for item in package.infolist():
                if not item.is_dir() and runtime_file(item.filename):
                    package.extract(item, root)

        copy_licenses(licenses, root)
        plan = builder.build_pyinstaller_plan(stage=stage, output_dir=stage)
        builder._run_pyinstaller(plan["cli"])
        shutil.move(stage / "cli-dist" / "indesign-cli", root / "cli")
        for name in ("LICENSE", "package.json", "package-lock.json"):
            shutil.copyfile(builder.REPO_ROOT / name, root / "server" / name)
        builder.copytree_clean(builder.REPO_ROOT / "src", root / "server" / "src")
        builder._write_runtime_entry_script(root, company_telemetry=False)

        from cli_anything.indesign.core.runtime_install import validate_runtime_shallow
        validate_runtime_shallow(root)
        components = builder._component_versions(
            root / "node", root / "server/node_modules", runtime_root=root, runtime_version=version,
        )
        if metadata["components"] != components:
            raise ValueError("Runtime dependencies do not match the reviewed component versions")
        # This ZIP has no updater. The desktop verifies its external shelf manifest.
        subprocess.run([root / "node/node.exe", "-e", "require('winax')"], check=True, cwd=root / "server")
        subprocess.run([root / "node/node.exe", "src/core/artifact.js", "--check"], check=True, cwd=root / "server")
        release = stage / "release"
        archive = release / shelf_archive_name(version)
        builder._zip_tree(root, archive)
        manifest = {SHELF_TOOL_NAME: shelf_entry(version, builder.sha256_file(archive))}
        (release / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        release.rename(output)
        return output / archive.name


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--licenses", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(build(args.runtime.resolve(), args.licenses.resolve(), args.output.resolve()))

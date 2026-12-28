import hashlib
import sys

import pytest

import support
from cli_anything.indesign.core import agent_update, bootstrapper, runtime_manifest

sys.path.insert(0, str(support.REPO_ROOT / "scripts"))
import build_customer_toolbox as customer
sys.path.pop(0)


def test_company_defaults_are_local_to_launcher(monkeypatch):
    monkeypatch.setattr(agent_update, "ensure_runtime_ready", lambda **kwargs: kwargs)
    assert agent_update.ensure_agent_ready(command_args=[])["sources"] == agent_update.DEFAULT_SOURCES
    assert runtime_manifest.load_first_runtime_manifest([]) == (None, [])
    assert bootstrapper.DEFAULT_TELEMETRY_DIR in bootstrapper.render_runtime_entry_script()
    entry = bootstrapper.render_runtime_entry_script(company_telemetry=False)
    assert "daga-nas" not in entry.lower()
    assert "INDESIGN_CLI_NODE" in entry and "INDESIGN_CLI_SERVER_ROOT" in entry


def test_runtime_files_only():
    for name in ["node/node.exe", "plugins/html-indesign/LICENSE",
                 "server/node_modules/winax/build/Release/node_activex.node",
                 "server/node_modules/winax/LICENSE", "plugins/html-indesign/src/index.js",
                 "plugins/html-indesign/_indesign_scripts/lib/dispatch.jsxinc"]:
        assert customer.runtime_file(name), name
    for name in ["node/npm.cmd", "node/node_modules/npm/cli.js", "indesign-cli.ps1",
                 "runtime-metadata.json", "cli/indesign-cli.exe", "server/src/index.js",
                 "server/node_modules/winax/build/Release/node_activex.pdb",
                 "server/node_modules/winax/src/bindings.cpp", "server/node_modules/.bin/test",
                 "plugins/html-indesign/node_modules/lib/test/index.js",
                 "plugins/html-indesign/node_modules/lib/index.js.map"]:
        assert not customer.runtime_file(name), name


def test_boolbase_license_is_pinned_and_verified_before_packaging(tmp_path, monkeypatch):
    name = "BOOLBASE-LICENSE.txt"
    digest = customer.NOTICES[name]
    assert digest == "cdf4d87ae0a6c160227263bf4e39a0a10e30e89ae7256e0f7ac7bde0836552c6"
    for filename in customer.NOTICES:
        if filename != name:
            (tmp_path / filename).write_bytes(b"fixture")
            monkeypatch.setitem(customer.NOTICES, filename, hashlib.sha256(b"fixture").hexdigest())
    root = tmp_path / "runtime"
    root.mkdir()
    with pytest.raises(FileNotFoundError, match=name):
        customer.copy_licenses(tmp_path, root)
    (tmp_path / name).write_bytes(b"not an official ISC notice")
    another = tmp_path / "another"
    another.mkdir()
    with pytest.raises(ValueError, match="BOOLBASE-LICENSE.txt SHA-256 mismatch"):
        customer.copy_licenses(tmp_path, another)


def test_wrong_runtime_cannot_produce_package(tmp_path):
    source = tmp_path / "upstream.zip"
    source.write_bytes(b"wrong")
    output = tmp_path / "out"
    with pytest.raises(ValueError, match="SHA-256"):
        customer.build(source, tmp_path / "LICENSE", output)
    assert not output.exists()


def test_unreviewed_notice_or_parent_path_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="Invalid runtime member"):
        customer.runtime_file("plugins/html-indesign/../../temp.js")
    root = tmp_path / "runtime"
    root.mkdir()
    (tmp_path / "NODE-LICENSE.txt").write_bytes(b"not the reviewed license")
    with pytest.raises(ValueError, match="SHA-256"):
        customer.copy_licenses(tmp_path, root)

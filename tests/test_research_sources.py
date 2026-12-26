import hashlib
import json
import sys
from pathlib import Path

import pytest

from robotops import cli, research


def test_verify_tree_uses_saved_bytes_and_detects_changes(tmp_path):
    a = tmp_path / "a.py"
    b = tmp_path / "b.md"
    a.write_text("value = 0")
    b.write_text("# Test")
    broken = tmp_path / "broken.py"
    broken.write_text("def broken(:")
    data = research.inspect(tmp_path)
    assert data["files"][0]["sha256"] == hashlib.sha256(a.read_bytes()).hexdigest()
    result = research.verify_sources(data, tmp_path)
    assert result["matched"] == 3 and result["differences"] == []
    assert result["parse_errors"] == ["broken.py"]
    a.write_text("value = 1")
    b.unlink()
    (tmp_path / "c.py").write_text("pass")
    (tmp_path / ".hidden.py").write_text("pass")
    (tmp_path / "alias.py").symlink_to(a)
    result = research.verify_sources(data, tmp_path)
    assert result["matched"] == 1
    assert result["differences"] == [
        {"file": "a.py", "reason": "changed"},
        {"file": "b.md", "reason": "missing"},
        {"file": "c.py", "reason": "added"},
    ]


def test_single_source_inspection_hash_and_parse_use_one_read(tmp_path, monkeypatch):
    p = tmp_path / "source.py"
    p.write_text("class Earlier: pass")
    read = Path.read_bytes

    def change(self):
        data = read(self)
        if self == p:
            p.write_text("class Later: pass")
        return data

    monkeypatch.setattr(Path, "read_bytes", change)
    row = research.inspect(p)["files"][0]
    assert "error" in row and "sha256" not in row


def test_verification_does_not_use_untrusted_file_names(tmp_path):
    data = {"files": [{"file": "../outside.md", "sha256": "b" * 64}]}
    assert research.verify_sources(data, tmp_path)["differences"] == [
        dict(file="../outside.md", reason="missing")
    ]
    with pytest.raises(ValueError, match="Duplicate"):
        research.verify_sources(dict(files=data["files"] * 2), tmp_path)


def test_no_unearned_matches(tmp_path):
    p = tmp_path / "input.py"
    p.write_text("pass")
    data = {"files": [{"file": p.name}]}
    assert research.verify_sources(data, p)["differences"] == [
        dict(file=p.name, reason="no_digest")
    ]
    with p.open("wb") as f:
        f.truncate(50 * 2**20 + 1)
    assert research.verify_sources(research.inspect(p), p)["matched"] == 0


def test_verification_cli(tmp_path, monkeypatch, capsys):
    p = tmp_path / "input.py"
    p.write_text("pass")
    dest = tmp_path / "index.json"
    research.export(p, dest)
    monkeypatch.setattr(
        sys, "argv", ["robotctl", "verify", "--index", str(dest), "--root", str(p)]
    )
    cli.dispatch()
    assert json.loads(capsys.readouterr().out)["matched"] == 1
    p.write_text("pass # changed")
    with pytest.raises(SystemExit) as error:
        cli.dispatch()
    assert error.value.code == 2
    assert json.loads(capsys.readouterr().out)["differences"][0]["reason"] == "changed"

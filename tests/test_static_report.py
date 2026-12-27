"""Open a saved audit in a clean directory with no catalog, models or external assets."""

import sys
from pathlib import Path

import pytest

from robotops import cli, report
from robotops.util import read, write


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "catalog", lambda: pytest.fail("opened catalog"))
    path = tmp_path / "audit"
    items = []
    for i, name in enumerate(["arm", "grip", "clean"]):
        item = dict(
            id=name,
            family="Unit" if i != 1 else "Sample",
            clock="recorded",
            n=50,
            fingerprint="private-tag",
            checks=[
                dict(key="clock", status="PASS", frames=[], count=0, note="ticks"),
                dict(key="joint", status="SKIP", frames=[], count=0, note="no limit"),
            ],
        )
        if i == 0:
            item["checks"].append(
                dict(
                    key="hand <sensor>",
                    status="WARN",
                    frames=[*range(15), 41, 45, 46],
                    count=18,
                    note="</script><i id='leak'>bad</i>",
                )
            )
        if i != 2:
            item["checks"].append(
                dict(
                    key="empty", status="FAIL", frames=[], count=0, note="whole episode"
                )
            )
        item["result_sha256"] = report._digest(item)
        write(path / f"episodes/{i}.json", item)
        items.append(item)
    write(path / "selection.json", dict(deep=False, ids=[r["id"] for r in items]))
    report.summary(items, path, len(items), False)
    return path


def run(monkeypatch, folder, dest, *options):
    monkeypatch.setattr(
        sys, "argv", ["robotctl", "report", str(folder), str(dest), *options]
    )
    cli.main()


def test_rebuild_without_writing_into_original(folder, tmp_path, monkeypatch):
    def snapshot():
        return {
            p: (p.stat().st_mtime_ns, p.read_bytes())
            for p in folder.rglob("*")
            if p.is_file()
        }

    before = snapshot()
    dest = tmp_path / "report with spaces.html"
    run(monkeypatch, folder, dest)
    assert snapshot() == before
    assert dest.read_bytes() == (folder / "index.html").read_bytes()
    html = dest.read_text()
    assert "private-tag" not in html and "</script><i" not in html
    assert "0–14, 41, 45–46" in html
    assert "FAIL" in html and "WARN" in html
    assert "http://" not in html and "https://" not in html


@pytest.mark.parametrize("only", [True, False])
def test_review_json(folder, tmp_path, monkeypatch, only):
    dest = tmp_path / "copy.json"
    run(monkeypatch, folder, dest, *(["--issues-only"] if only else []))
    doc = read(dest)
    assert doc["format"] == "robotops.audit-review.v1"
    assert doc["audit"]["total"] == 3 and doc["audit"]["without_digest"] == 0
    assert doc["filters"]["status"] == ("ISSUES" if only else "ALL")
    assert len(doc["episodes"]) == (2 if only else 3)
    for ep in doc["episodes"]:
        assert set(ep) == {"id", "n", "family", "clock", "checks"}
        assert all(c["status"] in ("WARN", "FAIL") for c in ep["checks"]) == only
    checks = [c for ep in doc["episodes"] for c in ep["checks"]]
    assert next(c for c in checks if c["status"] == "WARN")["frames"][-1] == 46
    assert "fingerprint" not in dest.read_text()


@pytest.mark.parametrize(
    "failure",
    [
        "overwrite",
        "directory",
        "inside",
        "symlink",
        "bad_hash",
        "bad_suffix",
        "incomplete",
        "wrong_option",
    ],
)
def test_refuse_invalid_export(folder, tmp_path, monkeypatch, failure):
    target = tmp_path / "result.html"
    keeper = tmp_path / "notes"
    keeper.write_text("original")
    if failure == "overwrite":
        target.write_text("keep")
    if failure == "directory":
        target.mkdir()
    if failure == "inside":
        target = folder / "episodes/extra.json"
    if failure == "symlink":
        target.symlink_to(keeper)
    if failure == "bad_hash":
        f = folder / "episodes/0.json"
        write(f, dict(read(f), id="alt"))
    if failure == "bad_suffix":
        target = tmp_path / "out.dat"
    if failure == "incomplete":
        f = folder / "summary.json"
        write(f, dict(read(f), completed=1))
    initial = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    with pytest.raises(SystemExit) as err:
        run(
            monkeypatch,
            folder,
            target,
            *(["--issues-only"] if failure == "wrong_option" else []),
        )
    assert err.value.code == 2
    assert initial == {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}


def test_offline_browser_filter_and_download(folder, tmp_path, monkeypatch):
    sync = pytest.importorskip("playwright.sync_api")
    dest = tmp_path / "review.html"
    run(monkeypatch, folder, dest)
    with sync.sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).is_file():
            pytest.skip("no local Chromium")
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=320, height=820))
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(dest.as_uri())
        page.select_option("#status", "ISSUES")
        assert page.locator("details:visible").count() == 2
        page.select_option("#family", "Unit")
        assert page.locator("details:visible").count() == 1
        page.select_option("#status", "WARN")
        page.fill("#q", "sensor")
        page.locator("summary:visible").click()
        sync.expect(page.locator("details:visible")).to_contain_text("0–14, 41, 45–46")
        assert page.locator("#leak").count() == 0
        with page.expect_download() as event:
            page.click("#download")
        record = read(event.value.path())
        assert len(record["episodes"]) == 1
        assert record["episodes"][0]["checks"] == [
            read(folder / "episodes/0.json")["checks"][2]
        ]
        page.fill("#q", "no-match")
        assert page.locator("#download").is_disabled()
        page.click("#reset")
        assert page.locator("details:visible").count() == 3
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert not errors
        browser.close()


@pytest.mark.parametrize("ext", ["html", "json"])
def test_omit_notes_removes_text_from_the_file(folder, tmp_path, monkeypatch, ext):
    dest = tmp_path / f"share.{ext}"
    run(monkeypatch, folder, dest, "--omit-notes")
    raw = dest.read_text()
    assert "no limit" not in raw and "whole episode" not in raw and "leak" not in raw
    assert "arm" in raw and "empty" in raw
    if ext == "json":
        data = read(dest)
        assert not data["audit"]["notes_included"]
        assert all(not c["note"] for e in data["episodes"] for c in e["checks"])
    else:
        assert "Check notes were omitted" in raw


def test_existing_file_created_during_export_is_preserved(
    folder, tmp_path, monkeypatch
):
    from robotops import audit_view

    dest = tmp_path / "late.json"
    original = audit_view.os.link

    def compete(temp, out):
        dest.write_text("other writer")
        return original(temp, out)

    monkeypatch.setattr(audit_view.os, "link", compete)
    with pytest.raises(SystemExit) as err:
        run(monkeypatch, folder, dest)
    assert err.value.code == 2 and dest.read_text() == "other writer"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["audit", "late.json"]


def test_report_language_only_applies_to_the_shell(folder, tmp_path, monkeypatch):
    from robotops import preferences
    from robotops.audit_view import render

    monkeypatch.setattr(preferences, "FILE", tmp_path / "preferences.json")
    item = read(folder / "episodes/0.json")
    note = "⟦Settings‖설정⟧ Camera · 카메라"
    item["checks"][-1]["note"] = note
    summary = read(folder / "summary.json")
    for language, label in [("en", "Recording details"), ("ko", "시연별 결과")]:
        preferences.update({"language": language})
        page = render([item], summary, 0)
        assert f'lang="{language}"' in page
        assert label in page
        assert note in page
        assert "⟦Recording details" not in page

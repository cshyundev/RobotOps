import json
import os

import pytest

from robotops import research


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "연습.py"
    p.write_text("class Robot:\n    pass\n")
    return p


def test_export_pair_in_different_parents(project, tmp_path):
    dest = tmp_path / "index/data.json"
    html = tmp_path / "docs/index.html"
    research.export(project, dest, html)
    data = json.loads(dest.read_text())
    assert data == research.inspect(project)
    assert html.read_text() == research.render(data)
    with pytest.raises(FileExistsError):
        research.export(project, dest)
    assert data == json.loads(dest.read_text())


@pytest.mark.parametrize("case", ["broken", "nested", "reverse", "same", "bad_parent"])
def test_invalid_targets_never_publish_partial_results(project, tmp_path, case):
    dest = tmp_path / "index.json"
    html = tmp_path / "view.html"
    if case == "broken":
        dest.symlink_to(tmp_path / "missing")
    if case == "nested":
        html = dest / html.name
    if case == "reverse":
        dest = html / dest.name
    if case == "same":
        html = dest
    if case == "bad_parent":
        html = project / html.name
    with pytest.raises((ValueError, OSError)):
        research.export(project, dest, html)
    assert not dest.exists() and not html.exists()
    assert dest.is_symlink() == (case == "broken")


@pytest.mark.parametrize("replace", [True, False])
def test_competing_writer_wins_without_destroying_previous_work(
    project, tmp_path, monkeypatch, replace
):
    link = os.link
    dest = tmp_path / "index.json"
    html = tmp_path / "index.html"
    order = []

    def competing(src, dst):
        order.append(dst)
        if len(order) == 2:
            if replace:
                order[0].unlink()
                order[0].write_text("replacement")
            dst.write_text("winner")
        link(src, dst)

    monkeypatch.setattr(os, "link", competing)
    with pytest.raises(FileExistsError):
        research.export(project, dest, html)
    assert len(order) == 2
    assert order[1].read_text() == "winner"
    if replace:
        assert order[0].read_text() == "replacement"
    else:
        assert not order[0].exists()
    assert sorted(tmp_path.iterdir()) == sorted(
        [project, order[1]] + ([order[0]] if replace else [])
    )


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {},
        {"files": None},
        {"files": ["f"]},
        {"files": [{"file": 42}]},
        {"files": [{"file": "a", "imports": [None]}]},
        {"files": [{"file": "a", "definitions": [{"name": "f", "line": 3, "end": 2}]}]},
        {
            "files": [
                {"file": "a", "definitions": [{"name": "f", "line": True, "end": 2}]}
            ]
        },
        {"files": [{"file": "a", "sections": ["title"]}]},
        {"files": [{"file": "a", "terms": {"inference": [0]}}]},
        {"files": [{"file": "a", "links": [[]]}]},
        {"files": [{"file": "a", "error": {}}]},
    ],
)
def test_invalid_lookup_explains_format(data):
    with pytest.raises(ValueError, match="index"):
        research.lookup(data)

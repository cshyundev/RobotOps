import pytest

from robotops.research import inspect, lookup, render


def test_qualified_names_and_errors(tmp_path):
    (tmp_path / "model.PY").write_text(
        "class A:\n    async def run(self):\n        def inner(): pass\n        return inner()\n"
    )
    (tmp_path / "broken.py").write_text("def f(")
    (tmp_path / "notes.md").write_text(
        "# </script><script>bad()</script>\n##  관찰\nhttps://githubXcom/example\n"
    )
    (tmp_path / ".hidden").mkdir()
    (tmp_path / ".hidden" / "demo.py").write_text("def nope(): pass")
    (tmp_path / "alias.py").symlink_to("model.PY")
    data = inspect(tmp_path)
    assert len(data["files"]) == 3
    assert lookup(data, "A.run model.py", "method")["items"][0]["location"] == "L2–4"
    assert lookup(data, "run", "function")["items"][0]["name"] == "A.run.inner"
    assert lookup(data, "", "error")["count"] == 1
    assert lookup(data, "", "link")["count"] == 0
    assert lookup(data, "관찰", "section")["items"][0]["location"] == "p1 · L2"
    assert len(lookup(data, "", limit=1)["items"]) == 1
    assert "</script><script>bad()" not in render(data)
    with pytest.raises(ValueError):
        lookup(data, "", limit=0)


def test_legacy_index_and_pages():
    data = dict(
        source="package",
        files=[dict(file="a.py", definitions=[dict(name="foo", line=7, end=9)])],
    )
    found = lookup(data, "foo", kind="definition")
    assert found["count"] == 1 and found["items"][0]["location"] == "L7–9"
    assert lookup(data, "", offset=1, limit=1)["items"] == found["items"]


def test_non_utf8_python(tmp_path):
    f = tmp_path / "test.py"
    f.write_bytes("# coding: latin-1\ndef café(): pass".encode("latin-1"))
    assert lookup(inspect(f), "café")["count"] == 1

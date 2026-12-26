"""Offline evidence index for a local source tree, Markdown or user-supplied PDF."""

import ast
import json
import os
import re
from pathlib import Path

from .util import sha

KINDS = (
    "file",
    "class",
    "function",
    "method",
    "import",
    "section",
    "link",
    "term",
    "error",
)


def definitions(tree):
    stack = []
    items = []

    class Visitor(ast.NodeVisitor):
        def visit_ClassDef(self, node):
            self.declaration(node, "class")

        def visit_FunctionDef(self, node):
            self.declaration(
                node, "method" if stack and stack[-1][1] == "class" else "function"
            )

        visit_AsyncFunctionDef = visit_FunctionDef

        def declaration(self, node, kind):
            stack.append((node.name, kind))
            items.append(
                dict(
                    name=node.name,
                    qualified=".".join(v[0] for v in stack),
                    kind=kind,
                    line=node.lineno,
                    end=node.end_lineno,
                )
            )
            self.generic_visit(node)
            stack.pop()

    Visitor().visit(tree)
    return items


def sources(path):
    if path.is_file():
        if path.suffix.lower() not in (".md", ".py", ".pdf"):
            raise ValueError("Expected Python, Markdown or PDF")
        yield path
        return
    for root, dirs, names in os.walk(path):
        dirs[:] = sorted(
            k
            for k in dirs
            if not k.startswith(".")
            and k not in ("node_modules", "build", "dist", "__pycache__")
        )
        for name in sorted(names):
            p = Path(root) / name
            if (
                not name.startswith(".")
                and p.suffix.lower() in (".py", ".md", ".pdf")
                and not p.is_symlink()
                and p.is_file()
            ):
                yield p


def inspect(path):
    path = path.expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(path)
    files = sorted(sources(path))
    result = []
    for p in files:
        label = p.name if path.is_file() else str(p.relative_to(path))
        item = dict(file=label)
        try:
            if p.stat().st_size > 50 * 2**20:
                result.append(dict(file=label, skipped="over 50 MiB"))
                continue
            item["sha256"] = sha(p)
            if p.suffix.lower() == ".py":
                tree = ast.parse(p.read_bytes())
                item["definitions"] = definitions(tree)
                item["imports"] = sorted(
                    {
                        x.module
                        for x in ast.walk(tree)
                        if isinstance(x, ast.ImportFrom) and x.module
                    }
                    | {
                        k.name
                        for x in ast.walk(tree)
                        if isinstance(x, ast.Import)
                        for k in x.names
                    }
                )
            else:
                if p.suffix.lower() == ".pdf":
                    from pypdf import PdfReader

                    pages = [page.extract_text() or "" for page in PdfReader(p).pages]
                else:
                    pages = [p.read_text(encoding="utf-8-sig")]
                item["sections"] = [
                    dict(page=i + 1, line=j + 1, text=line[:150])
                    for i, txt in enumerate(pages)
                    for j, line in enumerate(txt.splitlines())
                    if re.match(
                        r"^(#{1,6} |[0-9]+[. ]+\s*[A-Z]|Abstract|References)", line
                    )
                ][:250]
                item["links"] = sorted(
                    set(
                        re.findall(
                            r"https?://(?:github\.com|arxiv\.org|huggingface\.co)/[\w./-]+",
                            " ".join(pages),
                        )
                    )
                )[:100]
                item["terms"] = {
                    term: [
                        i + 1 for i, x in enumerate(pages) if term.lower() in x.lower()
                    ]
                    for term in [
                        "dataset",
                        "action",
                        "state",
                        "normalization",
                        "observation",
                        "ablation",
                        "limitation",
                        "training",
                        "inference",
                    ]
                }
        except Exception as ex:
            item["error"] = str(ex)
        result.append(item)
    return dict(source=path.name, files=result)


def entries(index):
    for f in index["files"]:
        path = f["file"]

        def item(kind, name, location=""):
            return dict(file=path, kind=kind, name=name, location=location)

        yield item("file", path)
        if f.get("skipped") or f.get("error"):
            yield item("error", f.get("skipped") or f["error"])
        for d in f.get("definitions", []):
            yield item(
                d.get("kind", "definition"),
                d.get("qualified", d["name"]),
                f"L{d['line']}–{d['end']}",
            )
        for module in f.get("imports", []):
            yield item("import", module)
        for section in f.get("sections", []):
            yield item(
                "section", section["text"], f"p{section['page']} · L{section['line']}"
            )
        for url in f.get("links", []):
            yield item("link", url)
        for term, pages in f.get("terms", {}).items():
            if pages:
                yield item(
                    "term",
                    term,
                    "p"
                    + ", ".join(map(str, pages[:16]))
                    + (" …" if len(pages) > 16 else ""),
                )


def lookup(index, query="", kind=None, offset=0, limit=40):
    if offset < 0 or not 1 <= limit <= 200:
        raise ValueError("Use offset >= 0 and limit 1..200")
    if kind is not None and kind not in (*KINDS, "definition"):
        raise ValueError("Unknown record kind")
    terms = query.casefold().split()
    found = []
    for row in entries(index):
        if kind and row["kind"] != kind:
            continue
        text = " ".join((row["name"], row["file"])).casefold()
        if all(k in text for k in terms):
            found.append(row)
    return dict(count=len(found), offset=offset, items=found[offset : offset + limit])


def render(index):
    template = (Path(__file__).parent / "web" / "research.html").read_text()
    payload = json.dumps(
        dict(source=index["source"], rows=list(entries(index))),
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("<", r"\u003c")
    return template.replace("__RESEARCH_DATA__", payload)

"""Offline evidence index for a local source tree, Markdown or user-supplied PDF."""

import ast
import hashlib
import io
import json
import os
import re
import tempfile
from contextlib import ExitStack
from pathlib import Path

from .report_ui import template as render_template
from .util import file_stamp, sha

MAX_BYTES = 50 * 2**20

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
    if not path.is_dir():
        raise ValueError(f"Expected a source directory or file: {path}")

    def failed(exc):
        raise exc

    for root, dirs, names in os.walk(path, onerror=failed):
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


def _imports(tree):
    modules = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            dots = "." * node.level
            names = (
                [dots + node.module]
                if node.module
                else [dots + alias.name for alias in node.names]
            )
        else:
            continue
        for name in names:
            modules.setdefault(name, set()).add(node.lineno)
    return {name: sorted(lines) for name, lines in sorted(modules.items())}


_LINK = re.compile(r"https?://(?:github\.com|arxiv\.org|huggingface\.co)/[\w./-]+")
_TITLE = re.compile(r"^(#{1,6}\s+|[0-9]+[. ]+\s*[A-Z]|Abstract|References)")


def _document(pages, markdown):
    sections = []
    locations = {}
    for page, txt in enumerate(pages, 1):
        fence = None
        for number, line in enumerate(txt.splitlines(), 1):
            if markdown:
                block = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
                if block:
                    token, rest = block.groups()
                    if not fence:
                        fence = token
                    elif token.startswith(fence) and not rest.strip():
                        fence = None
                    continue
                if fence or line.startswith(("    ", "\t")):
                    continue
                line = line.lstrip(" ")
            if len(sections) < 250 and _TITLE.match(line):
                sections.append(dict(page=page, line=number, text=line[:150]))
            if len(locations) < 100:
                for match in _LINK.finditer(line):
                    url = match.group().rstrip(".")
                    locations.setdefault(url, [page, number])
                    if len(locations) == 100:
                        break
    return sections, locations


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
            before = file_stamp(p)
            if p.stat().st_size > MAX_BYTES:
                result.append(dict(file=label, skipped="over 50 MiB"))
                continue
            raw = p.read_bytes()
            if len(raw) > MAX_BYTES or file_stamp(p) != before:
                raise ValueError("Source changed during inspection")
            item["sha256"] = hashlib.sha256(raw).hexdigest()
            if p.suffix.lower() == ".py":
                tree = ast.parse(raw)
                item["definitions"] = definitions(tree)
                item["import_lines"] = _imports(tree)
                item["imports"] = list(item["import_lines"])
            else:
                if p.suffix.lower() == ".pdf":
                    from pypdf import PdfReader

                    pages = [
                        page.extract_text() or ""
                        for page in PdfReader(io.BytesIO(raw)).pages
                    ]
                else:
                    pages = [raw.decode("utf-8-sig")]
                item["sections"], item["link_locations"] = _document(
                    pages, p.suffix.lower() == ".md"
                )
                item["links"] = sorted(item["link_locations"])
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


def verify_sources(index, path):
    """Compare local files by content. Never open paths taken from the index."""
    if not isinstance(index, dict) or not isinstance(index.get("files"), list):
        raise ValueError("Expected a source index with a files list")
    saved = {}
    for i, item in enumerate(index["files"]):
        _validate_file(item, i)
        name = item["file"]
        if name in saved:
            raise ValueError(f"Duplicate file in source index: {name}")
        saved[name] = item
    path = Path(path).expanduser().resolve(strict=True)
    single = path.is_file()
    current = {p.name if single else str(p.relative_to(path)): p for p in sources(path)}
    matched = 0
    differences = []
    for name in sorted(current.keys() | saved.keys()):
        if name not in saved:
            reason = "added"
        elif name not in current:
            reason = "missing"
        elif not saved[name].get("sha256"):
            reason = "no_digest"
        else:
            p = current[name]
            try:
                before = file_stamp(p)
                if p.stat().st_size > MAX_BYTES:
                    reason = "over_limit"
                elif sha(p) != saved[name]["sha256"] or before != file_stamp(p):
                    reason = "changed"
                else:
                    matched += 1
                    continue
            except OSError:
                reason = "unreadable"
        differences.append(dict(file=name, reason=reason))
    return dict(
        matched=matched,
        differences=differences,
        parse_errors=sorted(name for name, item in saved.items() if "error" in item),
    )


def export(path, dest, html=None):
    """Stage complete files beside each destination, then link without clobbering."""
    targets = [Path(dest).expanduser()]
    if html is not None:
        targets.append(Path(html).expanduser())
    for target in targets:
        if target.is_symlink() or target.exists():
            raise FileExistsError(target)
    if len(targets) == 2:
        a, b = (p.resolve() for p in targets)
        if a.is_relative_to(b) or b.is_relative_to(a):
            raise ValueError("Choose separate JSON and HTML files")
    data = inspect(Path(path))
    with ExitStack() as stack:
        staged = []
        for i, target in enumerate(targets):
            target.parent.mkdir(exist_ok=True, parents=True)
            f = stack.enter_context(
                tempfile.NamedTemporaryFile(
                    dir=target.parent, mode="w", encoding="utf-8"
                )
            )
            if i == 0:
                json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
            else:
                f.write(render(data))
            f.flush()
            staged.append((Path(f.name), target))
        published = []
        try:
            for pending, target in staged:
                os.link(pending, target)
                published.append((pending, target))
        except BaseException:
            for pending, target in reversed(published):
                try:
                    if os.path.samestat(pending.stat(), target.lstat()):
                        target.unlink()
                except FileNotFoundError:
                    pass
            raise


def _positive(x):
    return type(x) is int and x > 0


def _text(value):
    return isinstance(value, str) and bool(value)


def _validate_file(item, i):
    """Validate fields consumed by both the CLI and the offline browser."""

    def require(ok, field):
        if not ok:
            raise ValueError(f"Invalid source index at files[{i}].{field}")

    require(isinstance(item, dict) and _text(item.get("file")), "file")
    for field in ("definitions", "sections", "imports", "links"):
        require(isinstance(item.get(field, []), list), field)
    for field in ("error", "skipped"):
        if field in item:
            require(isinstance(item[field], str), field)
    for field in ("imports", "links"):
        require(all(map(_text, item.get(field, []))), field)
    for key, names in (("import_lines", "imports"), ("link_locations", "links")):
        locations = item.get(key, {})
        require(
            isinstance(locations, dict)
            and locations.keys() <= set(item.get(names, [])),
            key,
        )
        for location in locations.values():
            require(
                isinstance(location, list)
                and location
                and all(map(_positive, location))
                and (key != "link_locations" or len(location) == 2),
                key,
            )
    for d in item.get("definitions", []):
        require(
            isinstance(d, dict)
            and _text(d.get("name"))
            and ("qualified" not in d or _text(d["qualified"]))
            and d.get("kind", "definition")
            in ("class", "method", "function", "definition")
            and _positive(d.get("line"))
            and _positive(d.get("end"))
            and d["end"] >= d["line"],
            "definitions",
        )
    for s in item.get("sections", []):
        require(
            isinstance(s, dict)
            and _text(s.get("text"))
            and _positive(s.get("line"))
            and _positive(s.get("page")),
            "sections",
        )
    terms = item.get("terms", {})
    require(
        isinstance(terms, dict)
        and all(
            _text(k) and isinstance(v, list) and all(map(_positive, v))
            for k, v in terms.items()
        ),
        "terms",
    )


def entries(index):
    if not isinstance(index, dict) or not isinstance(index.get("files"), list):
        raise ValueError("Expected a source index with a files list")
    for i, f in enumerate(index["files"]):
        _validate_file(f, i)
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
            lines = f.get("import_lines", {}).get(module, [])
            yield item("import", module, ", ".join(f"L{line}" for line in lines))
        for section in f.get("sections", []):
            yield item(
                "section", section["text"], f"p{section['page']} · L{section['line']}"
            )
        for url in f.get("links", []):
            loc = f.get("link_locations", {}).get(url)
            yield item("link", url, f"p{loc[0]} · L{loc[1]}" if loc else "")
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
    template = render_template(
        (Path(__file__).parent / "web" / "research.html").read_text()
    )
    payload = json.dumps(
        dict(source=index["source"], rows=list(entries(index))),
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("<", r"\u003c")
    return template.replace("__RESEARCH_DATA__", payload)

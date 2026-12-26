"""Offline evidence index for a local source tree, Markdown or user-supplied PDF."""

import ast
import re

from .util import sha


def inspect(path):
    path = path.expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(path)
    files = (
        [path]
        if path.is_file()
        else sorted(
            p
            for p in path.rglob("*")
            if p.is_file()
            and not p.is_symlink()
            and p.suffix.lower() in (".py", ".md", ".pdf")
            and not any(
                x.startswith(".")
                or x in ["node_modules", "dist", "build", "__pycache__"]
                for x in p.relative_to(path).parts
            )
        )
    )
    result = []
    for p in files:
        label = p.name if path.is_file() else str(p.relative_to(path))
        if p.stat().st_size > 50 * 2**20:
            result.append(dict(file=label, skipped="over 50 MiB"))
            continue
        item = dict(file=label, sha256=sha(p))
        try:
            if p.suffix == ".py":
                tree = ast.parse(p.read_text())
                item["definitions"] = [
                    dict(name=x.name, line=x.lineno, end=x.end_lineno)
                    for x in ast.walk(tree)
                    if isinstance(
                        x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                    )
                ]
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
                    pages = [p.read_text()]
                item["sections"] = [
                    dict(page=i + 1, line=j + 1, text=line[:150])
                    for i, txt in enumerate(pages)
                    for j, line in enumerate(txt.splitlines())
                    if re.match(
                        r"^(#{1,5} |[0-9]+[. ]+\s*[A-Z]|Abstract|References)", line
                    )
                ][:250]
                item["links"] = sorted(
                    set(
                        re.findall(
                            r"https?://(?:github.com|arxiv.org|huggingface.co)/[\w./-]+",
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

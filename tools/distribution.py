"""Offline distribution checks. Only --refresh queries package metadata."""

import argparse
import hashlib
import json
import re
import subprocess
import tomllib
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from email.parser import BytesParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = ROOT / "licenses/inventory.json"
THREE = {
    "robotops/web/THREE-LICENSE.txt": "852e0e8699169bf9f6fdc6bda3e682d078dcbc738b5d33e74df594721bff271d",
    "robotops/web/three.min.js": "170c6789f43217c96b3170f4b42fafe135de7f7cd48497a4218f9757ee1d49fa",
}
NOTICES = ("LICENSE", "THIRD_PARTY_NOTICES.md")
SUPPLEMENTS = {"kernels==0.19.3", "tokenizers==0.23.3"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def project():
    return tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]


def declared(info):
    if info.get("license_expression"):
        return info["license_expression"]
    names = [
        c.split(" :: ")[-1]
        for c in info.get("classifiers", [])
        if c.startswith("License :: ") and c != "License :: OSI Approved"
    ]
    label = (
        " OR ".join(names) or (info.get("license") or "").strip().split("\n")[0][:120]
    )
    return label or "REVIEW (no declaration)"


def lookup(key):
    name, version = key.split("==")
    with urllib.request.urlopen(
        f"https://pypi.org/pypi/{name}/{version}/json", timeout=20
    ) as r:
        return declared(json.load(r)["info"])


def inventory(refresh=False):
    data = json.loads(INVENTORY.read_text()) if INVENTORY.exists() else {}
    lock = tomllib.loads((ROOT / "uv.lock").read_text())["package"]
    keys = sorted(
        p["name"] + "==" + p["version"] for p in lock if "registry" in p["source"]
    )
    if refresh:
        with ThreadPoolExecutor(6) as pool:
            data["python"] = dict(zip(keys, pool.map(lookup, keys)))
    require(
        keys == sorted(data.get("python", {})),
        "Review dependency changes and refresh licenses/inventory.json",
    )
    js = json.loads((ROOT / "frontend/package-lock.json").read_text())["packages"]
    rust = tomllib.loads((ROOT / "native/Cargo.lock").read_text())["package"]
    cargo = sorted(p["name"] + "==" + p["version"] for p in rust if "source" in p)
    if refresh:
        data["cargo"] = {
            p["name"] + "==" + p["version"]: p["license"] for p in crates()
        }
    require(
        cargo == sorted(data.get("cargo", {})),
        "Review Rust notices and refresh inventory",
    )
    expected = dict(
        python=data["python"],
        cargo=data["cargo"],
        frontend={
            n.removeprefix("node_modules/") + "==" + p["version"]: p["license"]
            for n, p in js.items()
            if n
        },
        viewer={"three==0.160.0": "MIT"},
        video={
            "av==19.1.0+robotops.2": "BSD-3-Clause",
            "ffmpeg==9.1": "LGPL-2.1-or-later",
            "dav1d==1.5.5": "BSD-2-Clause",
        },
    )
    require(
        "av==" + next(p for p in lock if p["name"] == "av")["version"]
        in expected["video"],
        "Review video build",
    )
    for file, digest in THREE.items():
        require(
            hashlib.sha256((ROOT / file).read_bytes()).hexdigest() == digest,
            f"Review {file} and its license",
        )
    if refresh:
        INVENTORY.write_text(json.dumps(expected, indent=2, sort_keys=True) + "\n")
    require(refresh or expected == data, "Review inventory drift")
    return expected


def crates():
    raw = subprocess.check_output(
        ["cargo", "metadata", "--format-version=1", "--locked", "--offline"],
        cwd=ROOT / "native",
    )
    return [p for p in json.loads(raw)["packages"] if p["source"]]


def check_wheel(path):
    with zipfile.ZipFile(path) as z:
        (metadata,) = [n for n in z.namelist() if n.endswith(".dist-info/METADATA")]
        meta = BytesParser().parsebytes(z.read(metadata))
        require(
            meta.get("License-Expression") == "LicenseRef-MITNC-1.0"
            and meta.get("Version") == project()["version"],
            "Wheel metadata mismatch",
        )
        for name in NOTICES:
            for prefix in (
                "robotops/",
                metadata.removesuffix("METADATA") + "licenses/",
            ):
                require(
                    z.read(prefix + name) == (ROOT / name).read_bytes(),
                    f"Wrong {name} in wheel",
                )
        for file in THREE:
            require(
                z.read(file) == (ROOT / file).read_bytes(), f"Wrong {file} in wheel"
            )
        require(
            not any(
                n.endswith((".dylib", ".so", ".safetensors", ".pt"))
                for n in z.namelist()
            ),
            "Unexpected native code or weights in application wheel",
        )


def check_video(site):
    files = [
        p
        for p in site.rglob("*")
        if p.is_file() and (".so" in p.name or p.suffix == ".dylib")
    ]
    codecs = []
    for path in files:
        require(
            not re.search(r"x26[45]", path.name, re.I),
            f"Unexpected codec file {path.name}",
        )
        if "libavcodec" in path.name or path.name.startswith(("_bundle.", "cv2.")):
            raw = path.read_bytes()
            for flag in (
                b"--enable-gpl",
                b"--enable-nonfree",
                b"libx264",
                b"libx265",
                b"x264_encoder",
                b"x265_encoder",
            ):
                # PyAV documents encoder examples in its compiled docstrings.
                if path.name.startswith("_bundle.") and flag in (
                    b"libx264",
                    b"libx265",
                ):
                    continue
                require(flag not in raw, f"Review {path.name} for {flag!r}")
            if "libavcodec" in path.name:
                codecs.append(str(path.relative_to(site)))
    require(
        any(p.startswith("av/") for p in codecs), "Missing local PyAV codec library"
    )
    return sorted(codecs)


def notice_files(root):
    return sorted(
        p
        for p in root.rglob("*")
        if p.is_file()
        and (
            "licenses" in p.relative_to(root).parts
            or re.match(r"(licen[sc]e|copying|copyright|authors|notice)", p.name, re.I)
        )
    )


def python_notices(site, lock):
    seen = set()
    for folder in sorted(site.rglob("*.dist-info")):
        if folder.relative_to(site).parts[0:2] == ("numcodecs", "tests"):
            continue  # metadata fixture only
        m = BytesParser().parsebytes((folder / "METADATA").read_bytes())
        name = re.sub("[-_.]+", "-", m["Name"].lower())
        key = name + "==" + m["Version"]
        if name == "robotops-local":
            require(m["Version"] == project()["version"], "Stale app")
            continue
        if folder.parent == site:
            require(
                key in lock["python"] or key in lock["video"],
                f"Unreviewed runtime dependency {key}",
            )
            seen.add(name)
        files = notice_files(folder)
        if not files and key in SUPPLEMENTS:
            require("Apache" in str(m), f"Review missing notice for {key}")
            files = [ROOT / "licenses/Apache-2.0.txt"]
        if name == "av":
            require(
                {"BUILD.txt", "COPYING.LGPLv2.1", "dav1d-COPYING", "LICENSE.txt"}
                <= {p.name for p in files},
                "Missing FFmpeg/PyAV notices",
            )
        yield key, files
    require({"av", "opencv-python-headless"} <= seen, "Missing video distributions")


def bundle(resources, rust, lock):
    stdlib = resources / "runtime/lib/python3.12"
    site = stdlib / "site-packages"
    for name in NOTICES:
        for dest in (resources, site, site / "robotops"):
            require(
                (dest / name).read_bytes() == (ROOT / name).read_bytes(),
                f"Missing or changed {name}",
            )
    for file in THREE:
        require((site / file).read_bytes() == (ROOT / file).read_bytes(), file)
    report = {"codecs": check_video(site), "notices": {}}
    rows = [
        ("Python 3.12", [stdlib / "LICENSE.txt"]),
        ("Three.js r160", [site / "robotops/web/THREE-LICENSE.txt"]),
        *python_notices(site, lock),
    ]
    if rust:
        for crate in crates():
            key = crate["name"] + "==" + crate["version"]
            require(lock["cargo"][key] == crate["license"], key)
            folder = Path(crate["manifest_path"]).parent
            rows.append(
                (
                    "cargo " + key,
                    [f for f in notice_files(folder) if f.parent == folder],
                )
            )
    with (resources / "ThirdPartyNotices.txt").open("w", encoding="utf8") as out:
        for key, files in rows:
            require(files, f"No notice found for {key}")
            report["notices"][key] = [p.name for p in files]
            print(f"\n===== {key} =====", file=out)
            for p in files:
                require(p.stat().st_size > 0 and not p.is_symlink(), f"Bad notice {p}")
                print(f"\n--- {p.name} ---\n", p.read_text(errors="replace"), file=out)
    (resources / "ThirdPartyInventory.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--wheel", type=Path)
    parser.add_argument(
        "--stage", type=Path, help="Unsigned staging Resources directory"
    )
    parser.add_argument("--rust", action="store_true")
    args = parser.parse_args()
    lock = inventory(args.refresh)
    if args.wheel:
        check_wheel(args.wheel)
    if args.stage:
        bundle(args.stage, args.rust, lock)


if __name__ == "__main__":
    main()

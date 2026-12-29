import json
import zipfile

import pytest

from tools import distribution as d


def test_inventory_matches_locks_and_vendored_files(tmp_path, monkeypatch):
    lock = d.inventory()
    assert "MIT" in lock["viewer"].values()
    changed = tmp_path / "inventory.json"
    lock["python"].popitem()
    changed.write_text(json.dumps(lock))
    monkeypatch.setattr(d, "INVENTORY", changed)
    with pytest.raises(ValueError, match="dependency changes"):
        d.inventory()


def test_wheel_verification_rejects_modified_notice(tmp_path):
    for changed in (False, True):
        path = tmp_path / "artifact.whl"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr(
                "test.dist-info/METADATA",
                f"Version: {d.project()['version']}\nLicense-Expression: LicenseRef-MITNC-1.0\n",
            )
            for n in d.NOTICES:
                z.write(d.ROOT / n, "test.dist-info/licenses/" + n)
                z.writestr(
                    "robotops/" + n,
                    b"modified" if changed else (d.ROOT / n).read_bytes(),
                )
            for n in d.THREE:
                z.write(d.ROOT / n, n)
        if changed:
            with pytest.raises(ValueError, match="LICENSE"):
                d.check_wheel(path)
        else:
            d.check_wheel(path)


@pytest.mark.parametrize(
    "marker", [b"libx264", b"x265_encoder_open", b"--enable-gpl", b"--enable-nonfree"]
)
def test_codec_gate_checks_binaries_and_names(tmp_path, marker):
    lib = tmp_path / "av/libavcodec.so.63"
    lib.parent.mkdir()
    lib.write_bytes(marker)
    with pytest.raises(ValueError, match="Review"):
        d.check_video(tmp_path)
    lib.write_bytes(b"clean")
    assert d.check_video(tmp_path) == ["av/libavcodec.so.63"]
    (tmp_path / "libx265.1.dylib").touch()
    with pytest.raises(ValueError, match="Unexpected codec"):
        d.check_video(tmp_path)

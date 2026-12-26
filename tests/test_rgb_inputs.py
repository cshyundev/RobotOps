import h5py
import numpy as np
import pytest
import zarr

from robotops import load_dataset, validate
from robotops.playback import Playback


@pytest.fixture(params=["npz", "h5", "zarr"])
def rgb_log(tmp_path, request):
    def save(rgb):
        path = tmp_path / ("example." + request.param)
        fields = dict(timestamp=np.arange(len(rgb)) / 30, rgb=rgb)
        if request.param == "npz":
            np.savez(path, **fields)
        elif request.param == "h5":
            with h5py.File(path, "w") as f:
                for k, arr in fields.items():
                    f[k] = arr
        else:
            group = zarr.open_group(str(path), mode="w")
            for k, arr in fields.items():
                group[k] = arr
        return load_dataset(path)[0]

    return save


def camera_check(e):
    return next(row for row in validate(e) if row["key"] == "video.rgb")


@pytest.mark.parametrize("dtype", ["f2", "f4", ">f8"])
def test_unit_float_rgb_uses_full_intensity(rgb_log, dtype):
    rgb = np.zeros((3, 4, 6, 3), dtype=dtype)
    rgb[1] = [1, 0.5, 0]
    e = rgb_log(rgb)
    assert camera_check(e)["status"] == "PASS"
    assert e.frame(1).getpixel((0, 0)) == (255, 128, 0)
    cursor = Playback()
    try:
        assert cursor.frame(e, 1, "rgb").tobytes() == e.frame(1).tobytes()
    finally:
        cursor.close()
    np.testing.assert_array_equal(e.cameras["rgb"], rgb, strict=True)


def test_rgb_scale_is_stable_across_dark_frames(rgb_log):
    rgb = np.zeros((3, 4, 6, 3), np.float32)
    rgb[0] = [1, 0, 1]
    rgb[2] = [4.8, 240, 100]
    e = rgb_log(rgb)
    assert e.frame(0).getpixel((0, 0)) == (1, 0, 1)
    assert e.frame(2).getpixel((0, 0)) == (5, 240, 100)


def test_invalid_float_rgb_reports_rows_and_preserves_other_images(rgb_log):
    rgb = np.full((5, 3, 4, 3), 0.5, np.float32)
    rgb[1:, 0, 0, 1] = [np.nan, np.inf, -1, 256]
    e = rgb_log(rgb)
    result = camera_check(e)
    assert result["status"] == "FAIL" and result["frames"] == [1, 2, 3, 4]
    assert e.frame(0).getpixel((0, 0)) == (128, 128, 128)
    for i in range(1, 5):
        with pytest.raises(ValueError, match="RGB"):
            e.frame(i)


def test_no_integer_wraparound(rgb_log):
    rgb = np.zeros((3, 4, 6, 3), np.int16)
    rgb[1, 1, 2] = [255, -8, 4096]
    e = rgb_log(rgb)
    assert camera_check(e)["frames"] == [1]
    with pytest.raises(ValueError, match="RGB"):
        e.frame(1)


def test_zero_width_rgb_is_invalid(tmp_path):
    path = tmp_path / "bad.npz"
    np.savez(path, rgb=np.zeros((2, 3, 0, 3), np.uint8))
    e = load_dataset(path)[0]
    assert camera_check(e)["status"] == "FAIL"
    with pytest.raises(ValueError, match="RGB"):
        e.frame(0)


def test_boolean_frame_is_not_nearly_black(rgb_log):
    rgb = np.zeros((3, 4, 6, 3), bool)
    rgb[2] = [True, False, True]
    e = rgb_log(rgb)
    assert e.frame(2).getpixel((0, 0)) == (255, 0, 255)
    assert camera_check(e)["status"] == "PASS"

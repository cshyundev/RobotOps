import json

import numpy as np
import pytest

from robotops import wire
from robotops.viewer import clean


def test_python_fallback(monkeypatch):
    monkeypatch.setattr(wire, "numeric", None)
    x = np.arange(300).reshape(-1, 3)
    assert json.loads(wire.arrays({"x": clean(x, packed=True)})) == {"x": clean(x)}


@pytest.mark.skipif(wire.numeric is None, reason="native module was not built")
def test_native_array_json():
    rng = np.random.default_rng(81)
    values = rng.integers(0, 2**64, size=(320, 11), dtype=np.uint64).view(float)
    values[0, :7] = [-0.0, 0.0, 1e308, 5e-324, np.inf, -np.inf, np.nan]
    for v in [values, values.T, values.ravel(), values[::-2], values[:0]]:
        block = clean(v, packed=True)
        assert isinstance(block, np.ndarray) == bool(v.size)
        name = '얇은 "선"\n\\'
        actual = json.loads(wire.arrays({name: block}))[name]
        assert actual == clean(v)
    assert np.signbit(json.loads(wire.arrays(clean(values, packed=True)))[0][0])
    with pytest.raises(ValueError):
        wire.numeric(b"abc", 1)
    with pytest.raises(ValueError):
        wire.arrays({"unhandled": [np.inf]})

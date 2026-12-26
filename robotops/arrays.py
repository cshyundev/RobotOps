"""Sequential scans of whole arrays returned by np.load, including large NPY files."""

import numpy as np


def samples(array):
    # Walking the full mmap keeps every page resident on some operating systems.
    # Read a single contiguous sample at a time without touching the mapped view.
    if (
        not isinstance(array, np.memmap)
        or array.nbytes <= 32 * 2**20
        or not array.flags.c_contiguous
    ):
        yield from array
        return
    shape = array.shape[1:]
    size = array.size // len(array)
    with open(array.filename, "rb") as f:
        f.seek(array.offset)
        for _ in range(len(array)):
            yield np.fromfile(f, dtype=array.dtype, count=size).reshape(shape)


def finite(array):
    return array.dtype.kind in "biu" or all(
        np.isfinite(x).all() for x in samples(array)
    )

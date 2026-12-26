"""OpenCV worker. Read raw RGB and write a single NPY array, one result at a time.

Keep OpenCV isolated from the viewer's FFmpeg libraries, especially on macOS.
"""

import json
import sys

import numpy as np


def frames(stream, width, height, count):
    size = width * height * 3
    for _ in range(count):
        data = stream.read(size)
        if len(data) != size:
            raise ValueError("Incomplete RGB frame")
        yield np.frombuffer(data, dtype=np.uint8).reshape(height, width, 3)


def generate(task, images, box=None, foreground_disks=None):
    import cv2 as cv

    cv.setNumThreads(1)
    if task == "segment":
        if not box:
            raise ValueError("Provide box x,y,w,h")
        for j, im in enumerate(images):
            img = np.asarray(im)
            mask = np.zeros(img.shape[:2], np.uint8)
            if foreground_disks:
                x, y, w, h = box
                roi = mask[y : y + h, x : x + w]
                roi[:] = cv.GC_PR_BGD
                cx, cy, r = foreground_disks[j]
                cv.circle(roi, (cx - x, cy - y), 2 * r, cv.GC_PR_FGD, -1)
                cv.circle(roi, (cx - x, cy - y), r, cv.GC_FGD, -1)
                cv.grabCut(img, mask, None, None, None, 4, cv.GC_INIT_WITH_MASK)
            else:
                cv.grabCut(img, mask, tuple(box), None, None, 4, cv.GC_INIT_WITH_RECT)
            yield np.isin(mask, [1, 3])
        return
    if task not in ("flow", "track"):
        raise ValueError(task)
    gray = (cv.cvtColor(np.asarray(im), cv.COLOR_RGB2GRAY) for im in images)
    a = next(gray)
    if task == "track":
        pts = cv.goodFeaturesToTrack(a, 128, 0.01, 8)
        if pts is None:
            raise ValueError("No corners")
        ok = np.ones(len(pts), bool)
        yield np.c_[pts[:, 0], ok]
    for b in gray:
        if task == "flow":
            yield cv.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
        else:
            pts, status, _ = cv.calcOpticalFlowPyrLK(a, b, pts, None)
            # A patch can still overlap the image when its center has left.
            x, y = pts[:, 0].T
            ok &= (
                (status.ravel() > 0)
                & (x >= 0)
                & (y >= 0)
                & (x < b.shape[1])
                & (y < b.shape[0])
            )
            yield np.c_[pts[:, 0], ok]
        a = b


def write_results(target, rows, expected):
    count = 0
    shape = None
    for row in rows:
        if not np.isfinite(row).all():
            raise ValueError("Non-finite prediction")
        if shape is None:
            shape = row.shape
            dtype = row.dtype
            np.lib.format.write_array_header_1_0(
                target,
                dict(shape=(expected, *shape), fortran_order=False, descr=dtype.str),
            )
        if row.shape != shape or row.dtype != dtype:
            raise ValueError("Inconsistent prediction shape")
        target.write(row.tobytes())
        count += 1
    if count != expected:
        raise ValueError("Unexpected prediction count")


if __name__ == "__main__":
    task = sys.argv[1]
    w, h, n, box, disks = json.loads(sys.argv[2])
    rgb = frames(sys.stdin.buffer, w, h, n)
    write_results(
        sys.stdout.buffer, generate(task, rgb, box, disks), n - (task == "flow")
    )

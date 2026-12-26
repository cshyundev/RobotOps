"""Small deterministic synthetic episode for trying the viewer offline."""

import time
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .checks import validate
from .data import Episode, Source


def sample():
    """A puck transfer with an intentionally low three-frame confidence signal."""
    src = Source("demo-transfer", "Demo", "원판 옮기기 · 합성 데이터", Path("demo.npz"))
    n = 120
    t = np.arange(n) / 30

    def ease(start, end):
        x = np.clip((np.arange(n) - start) / (end - start), 0.0, 1.0)
        return x * x * (3 - 2 * x)

    move = ease(30, 86)
    z = 0.02 + 0.09 * (1 - ease(0, 22) + ease(28, 42) - ease(73, 88) + ease(94, 118))
    tcp = np.column_stack([0.10 + 0.36 * move, 0.20 + 0.08 * np.sin(move * np.pi), z])
    gap = 0.09 - 0.032 * (ease(20, 28) - ease(89, 97))
    quality = 0.96 + 0.015 * np.cos(t * 5)
    quality[57:60] = [0.62, 0.42, 0.60]
    state = dict(tracking_confidence=quality, gripper_width_m=gap, tcp_xyz=tcp)
    images = np.empty((n, 240, 400, 3), dtype=np.uint8)
    board = Image.new("RGB", (800, 480), "#18242c")
    draw = ImageDraw.Draw(board)
    for x in range(40, 800, 48):
        draw.line((x, 0, x, 480), fill="#263840")
    for y in range(0, 480, 48):
        draw.line((0, y, 800, y), fill="#263840")
    draw.rounded_rectangle((32, 30, 768, 450), radius=25, outline="#4b626a", width=3)
    for x in (158, 642):
        draw.ellipse(
            (x - 63, 260 - 63, x + 63, 260 + 63),
            fill="#213d41",
            outline="#5cdab3",
            width=4,
        )
    for i, (px, py, pz) in enumerate(tcp):
        frame = board.copy()
        d = ImageDraw.Draw(frame)
        x = int(158 + 484 * (px - 0.10) / 0.36)
        y = int(260 - (py - 0.20) * 1300)
        shift = int(12 + pz * 160)
        half = int(gap[i] * 770)
        d.ellipse(
            (x - 48 + shift, y - 48 + shift, x + 48 + shift, y + 48 + shift),
            fill="#101a23",
        )
        d.ellipse((x - 44, y - 40, x + 44, y + 50), fill="#b56531")
        d.ellipse(
            (x - 44, y - 44, x + 44, y + 44), fill="#f6af54", outline="#ffcd82", width=3
        )
        d.ellipse((x - 17, y - 17, x + 17, y + 17), fill="#db8937")
        d.rounded_rectangle((x - 25, -30, x + 25, y - 69), radius=12, fill="#617a8a")
        d.rounded_rectangle(
            (x - 102, y - 116, x + 102, y - 64), radius=12, fill="#aabfca"
        )
        d.rounded_rectangle((x - 49, y - 109, x + 49, y - 74), radius=7, fill="#304753")
        for x0 in (x - half - 25, x + half):
            d.rounded_rectangle((x0, y - 78, x0 + 25, y + 24), radius=6, fill="#eff4f4")
        d.ellipse(
            (x - 9, y - 100, x + 9, y - 82),
            fill="#ff8267" if quality[i] < 0.7 else "#65deb1",
        )
        images[i] = np.asarray(frame.resize((400, 240), Image.Resampling.LANCZOS))
    labels = [
        dict(start_ms=a, end_ms=b, label=word)
        for a, b, word in [
            (0, 1000, "접근 및 집기"),
            (1000, 2900, "이동"),
            (2900, 4000, "내려놓기"),
        ]
    ]
    return Episode(src, t, "nominal", state, {"top": images}, {"TCP": tcp}, labels)


def report(e):
    checks = validate(e)
    items = [
        dict(**c, id=e.src.id, title=e.src.title, available=True)
        for c in checks
        if c["status"] in ("WARN", "FAIL")
    ]
    details = dict(
        total=1,
        completed=1,
        deep=False,
        rows=len(e),
        checks=dict(Counter(c["status"] for c in checks)),
        updated=time.time(),
        issues=items,
        unreadable=0,
        presentation_episodes=0,
    )
    return dict(
        jobs=[],
        reports={"Validation": details},
        errors=["데모 · 합성 데이터에서 57~59행의 추적 신뢰도를 낮췄습니다."],
    )

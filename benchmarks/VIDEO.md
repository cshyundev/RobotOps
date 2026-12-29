# Video runtime comparison for 0.42.0

RobotOps `f225d3a` with PyPI av 19.1.0 versus `1f2d9f5` with av 19.1.0+robotops.2. Apple M5, macOS arm64, Python 3.12.13, FFmpeg 9.1 and dav1d 1.5.5. Both used the same playback code. The replacement omits libx264 and libx265. RobotOps reads H.264 with the native FFmpeg decoder.

## Correctness

Four local episodes supplied seven real camera streams. Five H.264 streams contained 4,948 frames, one MPEG-4 Part 2 stream 288 and one AV1 stream 400. The two builds produced equal per-stream SHA-256 digests covering all 5,636 RGB frames, dimensions, PTS and time bases. Source hashes matched before and after decoding and across builds. Image digests matched for all 1,848 playback probes including non-sequential access.

A separate Debian Bookworm Linux ARM64 container built and installed the video wheel. An offline container with read-only file mounts reproduced all seven RGB and timestamp digests. This check covers decoding only. Linux x86-64, CUDA and a physical remote server were outside this run.

## Timing

Warm file cache, new playback cursor per stream and mode, 64 MiB rewind allowance, frame zero before timing. Four separate processes per build in ABBA BAAB order. Each stream contributed 120 forward frames, 24 seeded random seeks and 120 reverse frames per round. Includes decoding and conversion to a PIL image. Excludes hashing, initial indexing, browser transport and rendering. Times in milliseconds per requested frame.

| Operation | Requests per build | Median before → after | p95 before → after | Total duration change |
| --- | ---: | ---: | ---: | ---: |
| Forward | 3,360 | 1.004 → 1.004 | 3.486 → 3.393 | −0.07% |
| Seek | 672 | 38.567 → 38.539 | 86.470 → 86.776 | +0.02% |
| Reverse | 3,360 | 0.891 → 0.891 | 7.099 → 7.048 | −0.75% |

Per-round sums ranged from 9.77–10.21 s before and 9.95–10.10 s after. Peak process RSS ranged from 308–318 MiB before and 303–305 MiB after (timing runs). Treat small changes as machine-specific variation. The first candidate used dav1d 1.5.2 and took 8.8% longer for forward AV1 reads. Matching 1.5.5 reduced the observed difference to +0.33%. The final build adds a one-time native compilation during setup. Other codecs, hardware acceleration and encoding performance were outside this comparison.

## Reproduction

Use separate locked environments with identical read-only roots. Point `BENCH` to the absolute path of [video.py](video.py) from the new checkout. Run each command from each checkout with the same video-backed episode IDs. Keep recordings and private paths out of Git.

```sh
PYTHONPATH=. .venv/bin/python "$BENCH" --verify "$@" > "$RESULTS/parity.json"
PYTHONPATH=. .venv/bin/python "$BENCH" "$@" > "$RESULTS/timing-$ROUND.json"
```

Compare `rows` in the parity JSON. Pool `ms` by mode across the four timing files for each version. Use linearly interpolated percentiles and the ratio of total elapsed times.

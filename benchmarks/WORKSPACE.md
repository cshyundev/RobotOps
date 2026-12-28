# Workspace performance on the 0.41 line

Local development comparison of `135226e` and `c32ea32`. Both checkouts used
the same Mac, Python 3.12.13 environment, Rust extension and Chromium with
SwiftShader. The tests used temporary workspaces, registered the same inputs
and ran `workspace verify` on each release. The OS file cache stayed enabled.
Each cell shows median / P95 in milliseconds for one run. P95 uses the sample
at zero-based index `floor(0.95 × (n − 1))`. Small samples are directional.

| Operation | Samples per build | Before | After |
| --- | ---: | ---: | ---: |
| VIO first request for each JPEG | 40 | 14.47 / 15.32 | 7.04 / 7.35 |
| VIO repeat requests | 40 | 3.39 / 3.58 | 1.19 / 1.46 |
| Sample a motion episode in a combined release | 16 | 36.33 / 37.02 | 3.24 / 3.52 |
| Save a VIO camera layout | 16 | 36.62 / 36.91 | 1.86 / 3.28 |
| Save a notes-only layout | 16 | 0.68 / 0.79 | 0.75 / 0.84 |
| Open VIO from Datasets through first displayed row | 10 | 331.8 / 334.6 | 25.5 / 26.1 |
| Return to Datasets | 10 | 45.5 / 48.5 | 24.5 / 25.0 |
| Mobile UMI four-camera full-quality seek | 40 | 33.3 / 37.2 | 33.6 / 38.5 |

## Measurement procedure

- The VIO input had 284 keyframes and 67,145,381 source bytes. Open the pinned
  episode, request row 0, then time HTTP responses for rows 1–40 twice. Within
  one Python process, sample successive rows of a motion NPZ combined with that
  scene, then save 16 revisions of each layout. These timings include the first
  interactive cache fill. Separate CLI processes do not share the cache.
- In a 1280 × 800 Chromium window, alternate between Datasets and the VIO
  viewer eleven times. Discard the first round trip from latency samples.
  Wait for the board's camera group to report row 0, or the list item to attach
  on return. This includes browser automation polling. Document requests over
  all eleven round trips including initial load fell from 23 to 1.
- Register the 833-row Mobile UMI recording via the catalog. From row 0,
  measure `setFrame` through the camera group's `data-frame` mutation for
  each of rows 1–40. HTTP requests fell from 160 to 40. Local seek latency
  stayed roughly flat. A separate sequential playback check advanced through
  row 75 on both builds with matching image and playhead rows.
- For the same 40 rows, the ordered JPEG payloads of all 160 stills matched
  byte for byte by SHA-256 after removing batch headers. Full-quality response
  bodies totaled 10,397,489 bytes before and 10,398,129 after. Playback previews
  totaled 3,980,772 bytes, including batch headers, a 61.7% reduction against
  the original stills. This excludes transport overhead, speculative requests
  and the final full-quality refresh when paused.

## Resource and verification limits

The server retains at most 48 MiB or 320 compressed previews, whichever limit
is reached first. Transient image buffers, up to four encoding workers, video
decoder state and one speculative browser row use additional memory. Interactive
digest reuse is limited to 32,768 file identities and layout metadata to 128
entries. Explicit verification still reads file contents. Real WAN latency,
network filesystem timestamp behavior and peak RSS were not measured.

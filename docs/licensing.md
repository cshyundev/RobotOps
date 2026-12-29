# Distribution checks

## Video build

`uv sync --frozen` builds the local `av` dependency from [three SHA-256 pinned archives](../video/backend.py). macOS requires Apple silicon, Xcode Command Line Tools, curl and pkg-config. For [Linux](agent-setup.md) include NASM on x86. The first build downloads upstream sources. For offline builds set `ROBOTOPS_VIDEO_SOURCES` to an absolute directory with all three original filenames and pre-cache the build requirements in [video/pyproject.toml](../video/pyproject.toml). This variable also prevents archive downloads. Use `ROBOTOPS_BUILD_JOBS` to limit parallel FFmpeg and dav1d compilation.

`uv build --wheel video -o dist` builds the matching host wheel. Install it alongside the application wheel. Never substitute the stock PyPI wheel. The CLI uses the same decoding API. FFmpeg is dynamically linked and built without GPL, nonfree or automatically discovered codecs. The dav1d AV1 decoder is linked into FFmpeg. PyAV's version has a local suffix. To replace FFmpeg, rebuild the shared libraries with the same ABI and install the matching sonames beside `av/_bundle*.so` in a private environment. Rebuild and sign a fresh app for Mac changes.

Before conveying binaries, provide corresponding sources and build instructions alongside them, including any changes. Preserve users' library replacement and debugging rights. Review OpenCV's separate FFmpeg build, native dependencies, compiler runtimes, patents and any applicable distribution terms. See [FFmpeg's checklist](https://ffmpeg.org/legal.html).

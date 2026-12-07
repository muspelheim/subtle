#!/bin/sh
# The Windows installer, cross-compiled in Docker (packaging/build.Dockerfile), from
# the Windows core in build/core/subtle-core (packaging/build_core.py, run on Windows).
# On the way it adds the image's LGPL ffmpeg.exe to the core (also left in build/ffmpeg
# for run.cmd) and gathers build/legal: Subtle's licence, THIRD-PARTY-NOTICES.txt
# (FFmpeg, the core's Python parts, the shell's Rust crates, the downloaded models), the
# licence texts, and the sources of the LGPL parts. The installer puts it in legal\.
# Out: build/installers/Subtle_<version>_x64-setup.exe
set -e
cd "$(dirname "$0")/.."
test -x build/core/subtle-core/subtle-core.exe || { echo "no Windows core in build/core/subtle-core" >&2; exit 1; }
test -f build/core/subtle-core/THIRD-PARTY-PYTHON.txt || { echo "the core has no THIRD-PARTY-PYTHON.txt: build it again" >&2; exit 1; }
soxr="$(sed -n 's/^soxr==//p' requirements.txt)"
mkdir -p build/installers
docker run --rm -v "$PWD":/src -v subtle-cargo:/usr/local/cargo/registry -v subtle-target:/target \
  -v subtle-xwin:/root/.cache/cargo-xwin -e CARGO_TARGET_DIR=/target -e SOXR="$soxr" -w /src/app subtle-build sh -c '
    trap "chown -R '"$(id -u):$(id -g)"' /src/app /src/build" EXIT
    set -e
    test -f "/opt/sources/soxr-$SOXR.tar.gz" || { echo "requirements.txt has soxr $SOXR, the image the source of $(ls /opt/sources): rebuild the image with SOXR=$SOXR" >&2; exit 1; }
    cp /opt/ffmpeg/ffmpeg.exe /src/build/core/subtle-core/
    mkdir -p /src/build/ffmpeg && cp /opt/ffmpeg/ffmpeg.exe /src/build/ffmpeg/
    legal=/src/build/legal
    rm -rf "$legal" && mkdir -p "$legal/licenses" "$legal/sources"
    {
      printf "%s\n" "Subtle, Copyright (C) 2026 Yauheni Padniuk (Appkin)" "" \
        "Subtle is free software: you can redistribute it and/or modify it under the terms of" \
        "the GNU General Public License as published by the Free Software Foundation, either" \
        "version 3 of the License, or (at your option) any later version." "" \
        "Subtle is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;" \
        "without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR" \
        "PURPOSE. See the GNU General Public License below for more details." "" ""
      cat /src/LICENSE
    } >"$legal/LICENSE.txt"
    cp /opt/ffmpeg/ffmpeg-*.tar.xz "/opt/sources/soxr-$SOXR.tar.gz" "$legal/sources/"
    tar -xJf /opt/ffmpeg/ffmpeg-*.tar.xz -C "$legal/licenses" --strip-components=1 --wildcards \
      "*/COPYING.LGPLv2.1" "*/COPYING.LGPLv3" "*/COPYING.GPLv3"
    cargo about generate --locked --fail -c /src/packaging/about.toml -m /src/app/Cargo.toml \
      -o /tmp/rust.txt /src/packaging/about.hbs
    ffmpeg_src="$(basename /opt/ffmpeg/ffmpeg-*.tar.xz)"
    {
      printf "%s\r\n" "SUBTLE: THIRD-PARTY NOTICES" "" \
        "Subtle is built on the open-source software below. Each part comes under its own" \
        "licence, whose text follows its entry or is in the licenses folder beside this file." \
        "Subtle itself is under the GNU General Public License 3.0 or later: LICENSE.txt." "" \
        "The parts under the GNU Lesser General Public License, and their source as shipped:" \
        "  FFmpeg     core\\ffmpeg.exe; source: sources\\$ffmpeg_src" \
        "  libsoxr    in core\\_internal\\soxr (python-soxr); source: sources\\soxr-$SOXR.tar.gz" \
        "  pynput     core\\_internal\\pynput, its source files as they run" \
        "Licence texts: licenses\\COPYING.LGPLv2.1, licenses\\COPYING.LGPLv3, licenses\\COPYING.GPLv3" "" \
        "FFMPEG (core\\ffmpeg.exe)" \
        "------------------------------------------------------------------------------"
      sed "s/\$/\r/" /opt/ffmpeg/configure.txt
      printf "%s\r\n" "" \
        "The ffmpeg program of FFmpeg (ffmpeg.org), which reads the audio of the files you" \
        "transcribe. No GPL or non-free part is in it. Licence: GNU Lesser General Public" \
        "License 2.1 or later (licenses\\COPYING.LGPLv2.1). It is a program of its own: put" \
        "your own build in place of core\\ffmpeg.exe and Subtle uses that." ""
      sed "s/\r\$//; s/\$/\r/" /src/build/core/subtle-core/THIRD-PARTY-PYTHON.txt
      sed "s/\r\$//; s/\$/\r/" /tmp/rust.txt
      sed "s/\r\$//; s/\$/\r/" /src/packaging/legal/downloaded.txt
    } >"$legal/THIRD-PARTY-NOTICES.txt"
    sed -i "s/\r\$//; s/\$/\r/" "$legal/LICENSE.txt"
    bundle=/target/x86_64-pc-windows-msvc/release/bundle/nsis
    rm -rf "$bundle"
    cargo tauri build --runner cargo-xwin --target x86_64-pc-windows-msvc
    cp "$bundle"/*-setup.exe /src/build/installers/'
ls -la build/installers

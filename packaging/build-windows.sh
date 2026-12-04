#!/bin/sh
# The Windows installer, cross-compiled in Docker (packaging/build.Dockerfile), from
# the Windows core in build/core/subtle-core (packaging/build_core.py, run on Windows).
# Out: build/installers/Subtle_<version>_x64-setup.exe
set -e
cd "$(dirname "$0")/.."
test -x build/core/subtle-core/subtle-core.exe || { echo "no Windows core in build/core/subtle-core" >&2; exit 1; }
mkdir -p build/installers
docker run --rm -v "$PWD":/src -v subtle-cargo:/usr/local/cargo/registry -v subtle-target:/target \
  -v subtle-xwin:/root/.cache/cargo-xwin -e CARGO_TARGET_DIR=/target -w /src/app subtle-build sh -c '
    bundle=/target/x86_64-pc-windows-msvc/release/bundle/nsis
    rm -rf "$bundle"
    cargo tauri build --runner cargo-xwin --target x86_64-pc-windows-msvc && cp "$bundle"/*-setup.exe /src/build/installers/
    status=$?
    chown -R '"$(id -u):$(id -g)"' /src/app /src/build
    exit $status'
ls -la build/installers

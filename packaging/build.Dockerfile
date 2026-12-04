# Builds Subtle's shell: the Linux .deb natively, the Windows setup.exe by
# cross-compiling (cargo-xwin + NSIS, as tauri.app/distribute/windows-installer
# describes). Nothing is installed on the build machine itself.
#   docker build -f packaging/build.Dockerfile -t subtle-build packaging
# trixie: NSIS 3.11 (bookworm's 3.08 lacks Win\\RestartManager.nsh, which Tauri's template includes).
FROM rust:1-trixie

RUN apt-get update && apt-get install -y --no-install-recommends \
        nsis lld llvm clang \
        libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev libxdo-dev libssl-dev \
        file patchelf \
    && rm -rf /var/lib/apt/lists/*
RUN rustup target add x86_64-pc-windows-msvc
# Prebuilt tools, pinned like hotseat's CI.
ARG BINSTALL=1.26.2
RUN curl -fsSL "https://github.com/cargo-bins/cargo-binstall/releases/download/v${BINSTALL}/cargo-binstall-x86_64-unknown-linux-musl.tgz" \
        | tar xz -C /usr/local/cargo/bin \
    && cargo binstall --no-confirm --locked tauri-cli@2.13.0 cargo-xwin

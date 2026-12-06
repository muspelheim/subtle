#!/bin/sh
# FFmpeg for the File page (subtle/files.py): an LGPL build of the ffmpeg program for
# Windows, cross-compiled with mingw-w64 in the build image (build.Dockerfile). It only
# reads audio: the demuxers of the containers people record meetings in and the decoders
# of the audio inside them, then resamples to 16 kHz mono. No GPL or non-free part
# (x264, x265...), no external library, no network.
#
#   ffmpeg.sh VERSION SHA256 OUT
#
# OUT gets ffmpeg.exe, the source it was built from (ffmpeg-VERSION.tar.xz, which the
# LGPL asks to be offered beside the program) and configure.txt, the exact options.
set -eu
version="$1" sha256="$2" out="$3"
work="$(mktemp -d)"
tarball="ffmpeg-$version.tar.xz"
curl -fsSL -o "$work/$tarball" "https://ffmpeg.org/releases/$tarball"
echo "$sha256  $work/$tarball" | sha256sum -c -
tar -xJf "$work/$tarball" -C "$work"
mkdir -p "$out"
cp "$work/$tarball" "$out/"

demuxers="mov,matroska,mp3,ogg,flac,wav,w64,aac,ac3,eac3,dts,asf,aiff,caf,amr,avi,flv,mpegts"
decoders="aac,aac_latm,mp3,mp3float,mp2,mp2float,opus,vorbis,flac,alac,ac3,eac3,dca,wmav1,wmav2,amrnb,amrwb"
decoders="$decoders,pcm_s16le,pcm_s16be,pcm_s24le,pcm_s24be,pcm_s32le,pcm_s32be,pcm_f32le,pcm_f32be,pcm_f64le,pcm_u8,pcm_alaw,pcm_mulaw,adpcm_ima_wav,adpcm_ms"
parsers="aac,aac_latm,ac3,dca,flac,mpegaudio,opus,vorbis,amr"
set -- --target-os=mingw32 --arch=x86_64 --cross-prefix=x86_64-w64-mingw32- --enable-cross-compile \
  --pkg-config=false --disable-autodetect --disable-everything --disable-network \
  --disable-doc --disable-debug --disable-ffprobe --disable-ffplay --disable-avdevice --disable-swscale \
  --enable-static --disable-shared --extra-ldflags=-static \
  --enable-protocol=file,pipe --enable-demuxer="$demuxers" --enable-decoder="$decoders" \
  --enable-parser="$parsers" --enable-muxer=pcm_f32le --enable-encoder=pcm_f32le \
  --enable-filter=aresample,aformat,anull --enable-swresample
cd "$work/ffmpeg-$version"
./configure "$@"
make -j"$(nproc)" ffmpeg.exe
x86_64-w64-mingw32-strip -o "$out/ffmpeg.exe" ffmpeg.exe
printf '%s\n' "FFmpeg $version, configured with:" "$*" >"$out/configure.txt"
rm -rf "$work"

#!/usr/bin/env bash
# Downloads a portable static ffmpeg build into ./tools (Linux x86_64).
# macOS: run `brew install ffmpeg` instead — kick_tool.py will find it in PATH.
# Windows: download ffmpeg from https://ffmpeg.org/download.html and add it to PATH.
set -euo pipefail

cd "$(dirname "$0")"
mkdir -p tools

if [ -x tools/ffmpeg ]; then
  echo "tools/ffmpeg already present — skipping download."
  ./tools/ffmpeg -version | head -n 1
  exit 0
fi

OS="$(uname -s)"
if [ "$OS" = "Darwin" ]; then
  echo "macOS detected: please run  brew install ffmpeg"
  echo "(kick_tool.py will then find ffmpeg in your PATH — no local copy needed.)"
  exit 0
fi

URL="https://github.com/BtbN/ffmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz"
TMP="$(mktemp -d)"
echo "Downloading ffmpeg (static Linux build)..."
curl -fL --progress-bar -o "$TMP/ffmpeg.tar.xz" "$URL"
tar -xf "$TMP/ffmpeg.tar.xz" -C "$TMP"
SRC="$(find "$TMP" -maxdepth 1 -type d -name 'ffmpeg-*linux64-gpl' | head -n 1)"
cp "$SRC/bin/ffmpeg" "$SRC/bin/ffprobe" tools/
chmod +x tools/ffmpeg tools/ffprobe
rm -rf "$TMP"

echo "Installed:"
./tools/ffmpeg -version | head -n 1

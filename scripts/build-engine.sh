#!/usr/bin/env bash
set -euo pipefail

version=$1
revision=$2
platform=$3
output=$4
sdk=/opt/flutter
# Flutter's native x64 configuration sets the headless ANGLE defaults.
# ARM64 needs an explicit CPU because Flutter GN defaults to x64 on Linux.
case "$platform" in
  linux/arm64) gn_target=(--target-os=linux --linux-cpu=arm64) ;;
  linux/amd64) gn_target=() ;;
  *) printf 'Unsupported platform %s\n' "$platform" >&2; exit 2 ;;
esac

# Verify the requested stable SDK and engine pairing before switching revisions.
"$sdk/bin/flutter" precache --linux
"$sdk/bin/flutter" --version --machine > /tmp/flutter-version.json
python3 - "$version" "$revision" <<'PY'
import json
import sys
from pathlib import Path

version, revision = sys.argv[1:]
actual = json.loads(Path("/tmp/flutter-version.json").read_text())
if (actual["frameworkVersion"], actual["engineRevision"]) != (version, revision):
    raise SystemExit(
        f"Expected Flutter {version} with engine {revision}. "
        f"SDK reports {actual['frameworkVersion']} with {actual['engineRevision']}."
    )
PY

cd "$sdk"
git fetch --depth=1 https://github.com/flutter/flutter.git "$revision"
git checkout --detach FETCH_HEAD
test "$(git rev-parse HEAD)" = "$revision"

export DEPOT_TOOLS_UPDATE=0 DEPOT_TOOLS_METRICS=0
export PATH="/opt/depot_tools:$PATH"
git init -q /opt/depot_tools
git -C /opt/depot_tools fetch --depth=1 \
  https://chromium.googlesource.com/chromium/tools/depot_tools.git \
  6b4124cfaa6b07ec7c2669ea7280ff554468aec8
git -C /opt/depot_tools checkout -q --detach FETCH_HEAD

# Keep the upstream dependency list and omit SDKs for unrelated platforms.
python3 - <<'PY'
from pathlib import Path

standard = Path("engine/scripts/standard.gclient").read_text()
entry = '"custom_deps": {},'
if standard.count(entry) != 1:
    raise SystemExit("The upstream gclient template changed.")
Path(".gclient").write_text(standard.replace(
    entry,
    entry + '''
    "custom_vars": {
      "download_android_deps": False,
      "download_fuchsia_deps": False,
      "download_esbuild": False,
    },''',
))
PY
gclient sync --no-history --jobs 10
test "$(git rev-parse HEAD)" = "$revision"

cd engine/src
build=out/headless_release
./flutter/tools/gn "${gn_target[@]}" \
  --runtime-mode=release --target-dir=headless_release \
  --embedder-for-target --disable-desktop-embeddings --no-build-glfw-shell \
  --prebuilt-dart-sdk --no-enable-unittests --no-lto
"$sdk/third_party/ninja/ninja" -C "$build" -j "$(nproc)" \
  flutter/shell/platform/embedder:flutter_engine

install -d "$output"
install -m 0644 "$build/libflutter_engine.so" "$build/flutter_embedder.h" "$output/"
install -m 0644 flutter/LICENSE "$output/LICENSE"
install -m 0644 flutter/sky/packages/sky_engine/LICENSE "$output/THIRD_PARTY_NOTICES"
checksum=$(sha256sum "$output/libflutter_engine.so" | cut -d ' ' -f 1)
cat > "$output/engine.json" <<JSON
{
  "builtWithFlutterVersion": "$version",
  "engineRevision": "$revision",
  "platform": "$platform",
  "profile": "headless-v1",
  "sha256": "$checksum"
}
JSON

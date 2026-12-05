# Flutter Headless Engine

Release builds of the official Flutter C embedder library for headless Linux. Use the library to run an AOT-compiled Flutter application from your own native host. The host can supply a software-rendering callback to receive pixel buffers without a display server. The library is built from the [upstream Flutter source](https://github.com/flutter/flutter/tree/master/engine) with desktop embeddings disabled.

## Install a release

Download the [release](../../releases) with the exact Flutter SDK version you use to compile your app. Select `linux-amd64` for x86-64 or `linux-arm64` for AArch64. Each version tag includes both architectures.

For example, to install the Linux ARM64 archive for Flutter 3.50.1 from its release assets, run the following in a Linux shell.

```bash
tag=3.50.1
archive=engine-4d35714800b9266b6693a58e1225ecd7e9e45ed7-headless-v1-linux-arm64.tar.xz
gh release download "$tag" --repo heyarny/flutter-headless-engine \
  --pattern "$archive" --pattern "$archive.sha256"
sha256sum --check "$archive.sha256"
mkdir -p engine
tar -xJf "$archive" -C engine
```

Each archive contains `libflutter_engine.so`, the matching `flutter_embedder.h` C API, an `engine.json` manifest, and upstream license notices. The manifest records the exact engine commit, build SDK version, and library checksum. Compare its `engineRevision` with `flutter --version --machine` to check compatibility. Point your embedder at your app's matching AOT library, Flutter assets, and ICU data. The Flutter SDK is needed at build time. An application host can run with the packaged engine and app files alone on a compatible glibc-based Linux system. The builds target Ubuntu 24.04.

See the [Flutter custom engine embedders guide](https://github.com/flutter/flutter/blob/master/docs/engine/Custom-Flutter-Engine-Embedders.md) for the host API and renderer setup.

## Build locally

On a native Linux host with Docker Buildx, use the stable SDK version and its associated framework and engine commits. The Docker builder checks out the matching Flutter SDK from the [official repository](https://github.com/flutter/flutter), verifies the framework commit and SDK engine revision, and checks out the exact engine source. Buildx exports the library and headers to disk.

```bash
version=3.50.1
framework=ae9b586f34a8443573f82ef57c3bf914a908cbf7
revision=4d35714800b9266b6693a58e1225ecd7e9e45ed7
arch=arm64  # Use amd64 on x86-64.

docker buildx build --platform "linux/$arch" --target engine-artifact \
  --build-arg "FLUTTER_VERSION=$version" --build-arg "FLUTTER_REVISION=$framework" \
  --build-arg "ENGINE_REVISION=$revision" \
  --output "type=local,dest=dist/linux-$arch" .
```

To look up the commits for another SDK, run `python3 scripts/flutter_release.py select --version VERSION`. The build verifies the metadata, loads the library using the platform linker, and checks that the Flutter embedder exposes its AOT C API. Tooling tests run with `python3 -m unittest discover -s tests -v`.

## Release automation

The [release workflow](.github/workflows/release.yml) checks the official stable Flutter tags daily. It selects the oldest unpublished Flutter SDK version starting at 3.50.1. For a new engine commit, each native runner builds and verifies one library. When a previous Flutter release has both architectures for the same engine commit and build profile, the workflow verifies their checksums and attaches the existing archives byte for byte. The publish job creates one GitHub Release under the exact Flutter version tag and records the engine commit in its notes. If a published release is missing required files, the workflow reports them so the release can be repaired.

For an on-demand build, run **Release headless Flutter engine** from the repository's **Actions** tab. Supply a stable Flutter SDK version of 3.50.1 or newer to select it explicitly. The manual workflow defaults to uploading workflow artifacts. Enable **publish** to publish the release. Choose a runner label through the `ENGINE_AMD64_RUNNER` or `ENGINE_ARM64_RUNNER` repository variable if the default native runner needs more disk or CPU. Custom Linux runners need Docker Buildx.

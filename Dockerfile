# syntax=docker/dockerfile:1

FROM mcr.microsoft.com/devcontainers/base:noble AS build
ARG TARGETOS
ARG TARGETARCH
ARG FLUTTER_VERSION
ARG FLUTTER_REVISION
ARG ENGINE_REVISION

ENV CI=true
RUN apt-get update \
    && apt-get install -y --no-install-recommends binutils ca-certificates clang cmake curl \
       git g++ libgtk-3-dev libglu1-mesa ninja-build pkg-config python3 unzip xz-utils zip \
    && rm -rf /var/lib/apt/lists/*

COPY scripts/flutter_release.py scripts/build-engine.sh /build-tools/
RUN git clone --depth=1 --branch "$FLUTTER_VERSION" https://github.com/flutter/flutter.git /opt/flutter \
    && test "$(git -C /opt/flutter rev-parse HEAD)" = "$FLUTTER_REVISION" \
    && bash /build-tools/build-engine.sh "$FLUTTER_VERSION" "$ENGINE_REVISION" "$TARGETOS/$TARGETARCH" /engine \
    && python3 /build-tools/flutter_release.py verify "$ENGINE_REVISION" "$TARGETOS/$TARGETARCH" /engine

FROM scratch AS engine-artifact
COPY --from=build /engine/ /

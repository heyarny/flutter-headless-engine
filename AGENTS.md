# Flutter Headless Engine

This repository builds the upstream Flutter release embedder for headless Linux. See the [README](README.md) for artifacts, engine compatibility, and release operation.

- Use official stable Flutter tags and verify the SDK and engine commits. Build the exact engine revision reported by the selected SDK and keep the published header and notices from that revision.
- Keep the release profile headless. Validate each library on its matching native Linux architecture and gate publishing on both AMD64 and ARM64 passing.
- Tag each release with the exact Flutter version. Reuse the verified AMD64 and ARM64 archives when the engine revision and build profile match.
- Keep archive names and `engine.json` compatible within a build profile. Change the profile ID when changing the artifact contract or intentionally rebuilding a published revision.
- Keep GitHub release permissions in the publish job. Use an unpublished workflow run for release tooling verification.
- Run `python3 -m unittest discover -s tests -v`, `bash -n scripts/build-engine.sh`, and `docker buildx build --check .` after changing build tooling. Use a native build to verify compiler and engine changes.

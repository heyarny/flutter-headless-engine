"""Select official stable Flutter releases and check Linux build artifacts."""

import argparse
import ctypes
import hashlib
import json
import platform
import re
import subprocess
import tarfile
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.request import urlopen


UPSTREAM_GIT = "https://github.com/flutter/flutter.git"
UPSTREAM_RAW = "https://raw.githubusercontent.com/flutter/flutter"
MIN_VERSION = "3.50.1"
PLATFORMS = ("linux/amd64", "linux/arm64")
PROFILE = "headless-v1"
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")


@dataclass(frozen=True)
class ReleasePlan:
    version: str
    framework: str
    revision: str
    artifact: str
    reuse_from: str = ""


def version_key(version):
    return tuple(map(int, version.split(".")))


def stable_tags(refs):
    """Read numeric Git tags, preferring a peeled commit for annotated tags."""
    tags = {}
    for line in refs.splitlines():
        commit, ref = line.split()
        tag = ref.removeprefix("refs/tags/")
        version = tag.removesuffix("^{}")
        if VERSION.fullmatch(version) and (tag != version or version not in tags):
            tags[version] = commit
    return tags


def engine_revision(framework_hash):
    url = f"{UPSTREAM_RAW}/{framework_hash}/bin/internal/engine.version"
    with urlopen(url, timeout=30) as response:
        revision = response.read().decode("ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError(f"Missing pinned engine revision for {framework_hash}")
    return revision


def release_inventory(pages):
    """Read uploaded assets from published stable-version releases."""
    return {
        release["tag_name"]: {
            asset["name"] for asset in release["assets"] if asset["state"] == "uploaded"
        }
        for page in pages
        for release in page
        if not release["draft"] and not release["prerelease"]
        and VERSION.fullmatch(release["tag_name"])
    }


def select_release(tags, published, requested="", *, allow_published=False, resolve=engine_revision):
    minimum = version_key(MIN_VERSION)
    if requested:
        if requested not in tags:
            raise ValueError(f"No official stable Flutter tag for {requested}")
        if version_key(requested) < minimum:
            raise ValueError(f"Flutter {requested} is below the minimum supported version {MIN_VERSION}")
        versions = [requested]
    else:
        versions = sorted(
            (version for version in tags if version_key(version) >= minimum), key=version_key
        )

    for version in versions:
        framework = tags[version]
        revision = resolve(framework)
        artifact = f"engine-{revision}-{PROFILE}"
        archives = {f"{artifact}-{target.replace('/', '-')}.tar.xz" for target in PLATFORMS}
        required_assets = archives | {f"{archive}.sha256" for archive in archives}
        if version in published:
            missing = required_assets - published[version]
            if missing:
                filenames = ", ".join(sorted(missing))
                raise ValueError(f"Published release {version} is missing required assets: {filenames}")
            if not (requested and allow_published):
                continue

        reusable = (tag for tag, assets in published.items() if required_assets <= assets)
        reuse_from = min(reusable, key=version_key, default="")
        return ReleasePlan(version, framework, revision, artifact, reuse_from)
    return None


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_metadata(revision, target, metadata, library_checksum):
    if (metadata["engineRevision"], metadata["platform"], metadata["profile"]) != (
        revision, target, PROFILE
    ):
        raise ValueError("Engine metadata does not match the requested build")
    if metadata["sha256"] != library_checksum:
        raise ValueError("Engine library checksum mismatch")


def verify_archive(revision, target, archive):
    """Check an archive and its embedded library without extracting any files."""
    checksum = archive.with_name(f"{archive.name}.sha256").read_text().strip()
    if checksum != f"{sha256(archive)}  {archive.name}":
        raise ValueError(f"Archive checksum mismatch for {archive.name}")
    with tarfile.open(archive, "r:xz") as package:
        manifest = package.getmember("./engine.json")
        library = package.getmember("./libflutter_engine.so")
        if not (manifest.isfile() and library.isfile()):
            raise ValueError(f"Missing engine metadata or library in {archive.name}")
        with package.extractfile(manifest) as stream:
            metadata = json.load(stream)
        with package.extractfile(library) as stream:
            library_checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        verify_metadata(revision, target, metadata, library_checksum)
    print(f"Verified {target} archive for engine {revision}")


def verify_engine(revision, target, directory):
    host = {"x86_64": "linux/amd64", "aarch64": "linux/arm64"}.get(platform.machine())
    if platform.system() != "Linux" or host != target:
        raise ValueError(f"Expected a native {target} verification host")
    library = directory / "libflutter_engine.so"
    metadata = json.loads((directory / "engine.json").read_text())
    verify_metadata(revision, target, metadata, sha256(library))
    for filename in ("flutter_embedder.h", "LICENSE", "THIRD_PARTY_NOTICES"):
        if (directory / filename).stat().st_size == 0:
            raise ValueError(f"Engine package contains an empty {filename}")
    dependencies = subprocess.check_output(["readelf", "-d", library], text=True)
    if re.search(r"NEEDED.*lib(?:gtk|gdk|X11|wayland)", dependencies, re.IGNORECASE):
        raise ValueError("Engine links a desktop display library")
    engine = ctypes.CDLL(str(library.resolve()))
    for symbol in ("FlutterEngineRun", "FlutterEngineGetProcAddresses"):
        getattr(engine, symbol)
    runs_aot = engine.FlutterEngineRunsAOTCompiledDartCode
    runs_aot.argtypes = []
    runs_aot.restype = ctypes.c_bool
    if not runs_aot():
        raise ValueError("Engine cannot run AOT-compiled Dart code")
    print(f"Verified {target} AOT engine {revision}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    select = commands.add_parser("select")
    select.add_argument("--version", default="")
    select.add_argument("--releases", type=Path)
    select.add_argument("--allow-published", action="store_true")
    verify = commands.add_parser("verify")
    verify.add_argument("revision")
    verify.add_argument("platform", choices=PLATFORMS)
    verify.add_argument("directory", type=Path)
    archive = commands.add_parser("verify-archive")
    archive.add_argument("revision")
    archive.add_argument("platform", choices=PLATFORMS)
    archive.add_argument("archive", type=Path)
    args = parser.parse_args()

    if args.command == "verify":
        verify_engine(args.revision, args.platform, args.directory)
        return
    if args.command == "verify-archive":
        verify_archive(args.revision, args.platform, args.archive)
        return

    refs = subprocess.check_output(
        ["git", "ls-remote", "--exit-code", "--tags", UPSTREAM_GIT, "refs/tags/[0-9]*"],
        text=True, timeout=60,
    )
    published = release_inventory(json.loads(args.releases.read_text())) if args.releases else {}
    release = select_release(
        stable_tags(refs), published, args.version, allow_published=args.allow_published
    )
    if release:
        for key, value in asdict(release).items():
            print(f"{key}={value}")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, subprocess.SubprocessError, tarfile.TarError, ValueError) as error:
        raise SystemExit(str(error)) from error

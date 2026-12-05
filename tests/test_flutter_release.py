import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

from scripts.flutter_release import (
    ReleasePlan,
    release_inventory,
    select_release,
    stable_tags,
    verify_archive,
)


REV_A = "a" * 40
REV_B = "b" * 40
ARTIFACT_A = f"engine-{REV_A}-headless-v1"
ARTIFACT_B = f"engine-{REV_B}-headless-v1"
ARM_ARCHIVE = f"{ARTIFACT_A}-linux-arm64.tar.xz"
AMD_ARCHIVE = f"{ARTIFACT_A}-linux-amd64.tar.xz"
ASSETS = {ARM_ARCHIVE, AMD_ARCHIVE, f"{ARM_ARCHIVE}.sha256", f"{AMD_ARCHIVE}.sha256"}
ASSETS_B = {name.replace(ARTIFACT_A, ARTIFACT_B) for name in ASSETS}

REFS = """\
new     refs/tags/3.50.10
patch   refs/tags/3.50.2
object  refs/tags/3.50.1
stable  refs/tags/3.50.1^{}
old     refs/tags/3.49.0
beta    refs/tags/3.51.0-0.1.pre
"""


def github_release(tag, assets, *, draft=False, prerelease=False):
    return {
        "tag_name": tag,
        "assets": [{"name": name, "state": "uploaded"} for name in assets],
        "draft": draft,
        "prerelease": prerelease,
    }


class ReleaseSelectionTest(unittest.TestCase):
    def setUp(self):
        self.tags = stable_tags(REFS)
        self.revisions = {"stable": REV_A, "patch": REV_A, "new": REV_B, "old": REV_A}

    def test_read_numeric_lightweight_and_annotated_tags(self):
        self.assertEqual(self.tags, {
            "3.50.10": "new", "3.50.2": "patch", "3.50.1": "stable", "3.49.0": "old",
        })

    def test_inventory_uses_uploaded_assets_from_stable_release_pages(self):
        stable = github_release("3.50.1", ASSETS)
        stable["assets"].append({"name": "incomplete.tar.xz", "state": "starter"})
        pages = [
            [stable, github_release("3.50.2", ASSETS, draft=True)],
            [github_release("3.50.3", ASSETS, prerelease=True),
             github_release("3.50.4-pre", ASSETS),
             github_release("3.50.10", set())],
        ]
        self.assertEqual(release_inventory(pages), {"3.50.1": ASSETS, "3.50.10": set()})

    def test_schedule_chooses_oldest_unpublished_sdk_version(self):
        self.assertEqual(
            select_release(self.tags, {}, resolve=self.revisions.__getitem__),
            ReleasePlan("3.50.1", "stable", REV_A, ARTIFACT_A),
        )

    def test_schedule_selects_a_new_tag_and_reuses_both_architectures(self):
        plan = select_release(
            self.tags, {"3.50.1": ASSETS}, resolve=self.revisions.__getitem__
        )
        self.assertEqual(plan, ReleasePlan("3.50.2", "patch", REV_A, ARTIFACT_A, "3.50.1"))

    def test_release_reuse_requires_all_assets_on_one_release(self):
        published = {
            "3.49.0": {AMD_ARCHIVE, f"{AMD_ARCHIVE}.sha256"},
            "3.49.1": {ARM_ARCHIVE, f"{ARM_ARCHIVE}.sha256"},
        }
        self.assertEqual(
            select_release(self.tags, published, resolve=self.revisions.__getitem__),
            ReleasePlan("3.50.1", "stable", REV_A, ARTIFACT_A),
        )

    def test_changed_engine_commit_needs_fresh_binaries(self):
        self.assertEqual(
            select_release(
                self.tags, {"3.50.1": ASSETS, "3.50.2": ASSETS},
                resolve=self.revisions.__getitem__,
            ),
            ReleasePlan("3.50.10", "new", REV_B, ARTIFACT_B),
        )

    def test_schedule_does_no_work_when_all_supported_sdk_releases_are_complete(self):
        self.assertIsNone(select_release(
            self.tags, {"3.50.1": ASSETS, "3.50.2": ASSETS, "3.50.10": ASSETS_B},
            resolve=self.revisions.__getitem__,
        ))

    def test_incomplete_release_reports_every_missing_asset(self):
        published = {"3.50.1": {ARM_ARCHIVE, f"{ARM_ARCHIVE}.sha256"}}
        for requested in ("", "3.50.1"):
            with self.subTest(requested=requested), self.assertRaises(ValueError) as error:
                select_release(self.tags, published, requested, resolve=self.revisions.__getitem__)
            self.assertIn("Published release 3.50.1 is missing required assets", str(error.exception))
            self.assertIn(f"{AMD_ARCHIVE}, {AMD_ARCHIVE}.sha256", str(error.exception))

    def test_schedule_rejects_an_existing_release_with_assets_for_a_different_engine(self):
        with self.assertRaisesRegex(ValueError, "Published release 3.50.1 is missing"):
            select_release(self.tags, {"3.50.1": ASSETS_B}, resolve=self.revisions.__getitem__)

    def test_manual_selection_rejects_versions_below_the_supported_minimum(self):
        def unexpected_resolution(_):
            self.fail("Engine lookup must not run for an unsupported SDK version")

        with self.assertRaisesRegex(ValueError, "Flutter 3.49.0.*minimum supported version 3.50.1"):
            select_release(self.tags, {}, "3.49.0", resolve=unexpected_resolution)

    def test_manual_selection_accepts_the_minimum_supported_version(self):
        self.assertEqual(
            select_release(self.tags, {}, "3.50.1", resolve=self.revisions.__getitem__),
            ReleasePlan("3.50.1", "stable", REV_A, ARTIFACT_A),
        )

    def test_manual_selection_can_check_an_already_published_release(self):
        published = {"3.50.1": ASSETS}
        self.assertIsNone(select_release(
            self.tags, published, "3.50.1", resolve=self.revisions.__getitem__
        ))
        self.assertEqual(
            select_release(
                self.tags, published, "3.50.1", allow_published=True,
                resolve=self.revisions.__getitem__,
            ),
            ReleasePlan("3.50.1", "stable", REV_A, ARTIFACT_A, "3.50.1"),
        )

    def test_manual_selection_rejects_prerelease_and_missing_tags(self):
        for version in ("3.51.0-0.1.pre", "3.52.0"):
            with self.subTest(version=version), self.assertRaisesRegex(
                ValueError, "No official stable Flutter tag"
            ):
                select_release(self.tags, {}, version, resolve=self.revisions.__getitem__)


class ArchiveVerificationTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def archive(self, target, *, library_checksum=None):
        library = f"test library for {target}".encode()
        metadata = {
            "builtWithFlutterVersion": "3.50.1",
            "engineRevision": REV_A,
            "platform": target,
            "profile": "headless-v1",
            "sha256": library_checksum or hashlib.sha256(library).hexdigest(),
        }
        archive = self.directory / f"{ARTIFACT_A}-{target.replace('/', '-')}.tar.xz"
        with tarfile.open(archive, "w:xz") as package:
            for name, content in (("engine.json", json.dumps(metadata).encode()),
                                  ("libflutter_engine.so", library)):
                member = tarfile.TarInfo(f"./{name}")
                member.size = len(content)
                package.addfile(member, io.BytesIO(content))
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        archive.with_name(f"{archive.name}.sha256").write_text(f"{digest}  {archive.name}\n")
        return archive

    def test_validates_both_platform_archives_regardless_of_build_sdk(self):
        for target in ("linux/amd64", "linux/arm64"):
            with self.subTest(target=target):
                archive = self.archive(target)
                original = archive.read_bytes()
                verify_archive(REV_A, target, archive)
                self.assertEqual(archive.read_bytes(), original)

    def test_rejects_archive_with_wrong_engine_or_platform(self):
        archive = self.archive("linux/arm64")
        for revision, target in ((REV_B, "linux/arm64"), (REV_A, "linux/amd64")):
            with self.subTest(revision=revision, target=target), self.assertRaisesRegex(
                ValueError, "Engine metadata does not match the requested build"
            ):
                verify_archive(revision, target, archive)

    def test_rejects_library_checksum_mismatch(self):
        archive = self.archive("linux/arm64", library_checksum="0" * 64)
        with self.assertRaisesRegex(ValueError, "Engine library checksum mismatch"):
            verify_archive(REV_A, "linux/arm64", archive)

    def test_rejects_archive_checksum_mismatch(self):
        archive = self.archive("linux/amd64")
        with archive.open("ab") as stream:
            stream.write(b"corrupt archive")
        with self.assertRaisesRegex(ValueError, "Archive checksum mismatch"):
            verify_archive(REV_A, "linux/amd64", archive)


if __name__ == "__main__":
    unittest.main()

"""发布元数据脚本与工作流契约的离线测试。"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


import release_metadata


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "release_metadata.py"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
ABC_SHA256 = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


class ReleaseMetadataTests(unittest.TestCase):
    def setUp(self) -> None:
        (ROOT / "tmp").mkdir(exist_ok=True)
        self.temp_dir = tempfile.TemporaryDirectory(
            prefix="release metadata ", dir=ROOT / "tmp"
        )
        self.addCleanup(self.temp_dir.cleanup)
        self.sandbox = Path(self.temp_dir.name)

    def write_pubspec(self, version: str) -> Path:
        path = self.sandbox / "pubspec.yaml"
        path.write_text(f"name: better_woa\nversion: {version}\n", encoding="utf-8")
        return path

    def write_zip(self, data: bytes = b"abc", name: str = "fake.zip") -> Path:
        path = self.sandbox / name
        path.write_bytes(data)
        return path

    def run_cli(self, *args: object) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *(str(arg) for arg in args)],
            cwd=self.sandbox,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def test_stable_tag_outputs_version_and_channel(self) -> None:
        pubspec = self.write_pubspec("1.0.1+1")
        output = self.sandbox / "github-output.txt"
        result = self.run_cli(
            "--pubspec", pubspec,
            "--tag", "v1.0.1",
            "--validate-only",
            "--github-output", output,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            output.read_text(encoding="utf-8"),
            "version=1.0.1\nchannel=stable\nis_stable=true\n",
        )

    def test_beta_tag_outputs_beta_version_and_channel(self) -> None:
        pubspec = self.write_pubspec("1.0.0+1")
        output = self.sandbox / "github-output.txt"
        result = self.run_cli(
            "--pubspec", pubspec,
            "--tag", "v1.0.0-beta1",
            "--validate-only",
            "--github-output", output,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            output.read_text(encoding="utf-8"),
            "version=1.0.0-beta1\nchannel=beta\nis_stable=false\n",
        )

    def test_beta_tag_with_dot_is_accepted(self) -> None:
        pubspec = self.write_pubspec("1.0.0+1")
        result = self.run_cli(
            "--pubspec", pubspec,
            "--tag", "v1.0.0-beta.1",
            "--validate-only",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_invalid_tags_are_rejected(self) -> None:
        pubspec = self.write_pubspec("1.0.0+1")
        cases = {
            "1.0.0": "缺少 v",
            "v1.0": "缺少 patch",
            "v01.0.0": "前导零",
            "v1.0.0-alpha1": "不支持 alpha",
            "v1.0.0-rc1": "不支持 rc",
            "v1.0.0-beta": "beta 缺数字",
            "v1.0.0-beta01": "beta 前导零",
            "v1.0.0+build1": "tag 不带构建元数据",
        }
        for tag, label in cases.items():
            with self.subTest(tag=tag, label=label):
                result = self.run_cli("--pubspec", pubspec, "--tag", tag, "--validate-only")
                self.assertEqual(result.returncode, 2, result.stderr)

    def test_tag_version_must_match_pubspec(self) -> None:
        pubspec = self.write_pubspec("1.0.1+1")
        result = self.run_cli("--pubspec", pubspec, "--tag", "v1.0.0", "--validate-only")
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_invalid_pubspec_versions_are_rejected(self) -> None:
        cases = ("abc", "01.2.3", "1.02.3", "1.2.03", "1.2", "1.2.3+", "1.2.3+abc")
        for version in cases:
            with self.subTest(version=version):
                pubspec = self.write_pubspec(version)
                result = self.run_cli("--pubspec", pubspec, "--tag", "v1.2.3", "--validate-only")
                self.assertEqual(result.returncode, 2, result.stderr)

    def test_multiple_pubspec_version_lines_are_rejected(self) -> None:
        pubspec = self.sandbox / "pubspec.yaml"
        pubspec.write_text("version: 1.0.0+1\nversion: 1.0.0+2\n", encoding="utf-8")
        result = self.run_cli("--pubspec", pubspec, "--tag", "v1.0.0", "--validate-only")
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_validate_only_does_not_create_files(self) -> None:
        pubspec = self.write_pubspec("1.0.0+1")
        before = {path.name for path in self.sandbox.iterdir()}
        result = self.run_cli("--pubspec", pubspec, "--tag", "v1.0.0", "--validate-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual({path.name for path in self.sandbox.iterdir()}, before)

    def test_validate_only_rejects_generation_arguments(self) -> None:
        pubspec = self.write_pubspec("1.0.0+1")
        zip_path = self.write_zip()
        common = ("--pubspec", pubspec, "--tag", "v1.0.0", "--validate-only")
        cases = (
            ("--zip", zip_path),
            ("--installer", self.sandbox / "setup.exe"),
            ("--commit", COMMIT),
            ("--output-dir", self.sandbox / "out"),
        )
        for extra in cases:
            with self.subTest(extra=extra):
                result = self.run_cli(*common, *extra)
                self.assertEqual(result.returncode, 2, result.stderr)

    def test_generation_requires_zip_commit_and_output_dir(self) -> None:
        pubspec = self.write_pubspec("1.0.0+1")
        zip_path = self.write_zip()
        output_dir = self.sandbox / "out"
        cases = (
            ("--commit", COMMIT, "--output-dir", output_dir),
            ("--zip", zip_path, "--output-dir", output_dir),
            ("--zip", zip_path, "--commit", COMMIT),
        )
        for args in cases:
            with self.subTest(args=args):
                result = self.run_cli("--pubspec", pubspec, "--tag", "v1.0.0", *args)
                self.assertEqual(result.returncode, 2, result.stderr)

    def test_invalid_commit_is_rejected(self) -> None:
        pubspec = self.write_pubspec("1.0.0+1")
        zip_path = self.write_zip()
        result = self.run_cli(
            "--pubspec", pubspec,
            "--tag", "v1.0.0",
            "--zip", zip_path,
            "--commit", "0123456",
            "--output-dir", self.sandbox / "out",
        )
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_missing_zip_returns_file_error(self) -> None:
        pubspec = self.write_pubspec("1.0.0+1")
        result = self.run_cli(
            "--pubspec", pubspec,
            "--tag", "v1.0.0",
            "--zip", self.sandbox / "missing.zip",
            "--commit", COMMIT,
            "--output-dir", self.sandbox / "out",
        )
        self.assertEqual(result.returncode, 3, result.stderr)

    def test_non_utf8_pubspec_returns_file_error(self) -> None:
        pubspec = self.sandbox / "pubspec.yaml"
        pubspec.write_bytes(b"version: 1.0.0+\xff\n")
        result = self.run_cli("--pubspec", pubspec, "--tag", "v1.0.0", "--validate-only")
        self.assertEqual(result.returncode, 3, result.stderr)

    def test_same_size_zip_change_during_hash_is_rejected(self) -> None:
        zip_path = self.write_zip(b"abc")
        original_open = Path.open

        class MutatingReader:
            def __init__(self, stream) -> None:
                self.stream = stream

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, traceback) -> None:
                self.stream.close()
                with original_open(zip_path, "wb") as output:
                    output.write(b"xyz")
                os.utime(zip_path, ns=(1_000_000_000, 1_000_000_000))

            def read(self, size: int = -1) -> bytes:
                return self.stream.read(size)

        def mutating_open(path, mode="r", *args, **kwargs):
            stream = original_open(path, mode, *args, **kwargs)
            if path == zip_path and mode == "rb":
                return MutatingReader(stream)
            return stream

        with mock.patch.object(Path, "open", new=mutating_open):
            with self.assertRaises(release_metadata.ReleaseError) as raised:
                release_metadata.sha256_file(zip_path)
        self.assertEqual(raised.exception.code, 3)

    def test_generation_writes_hash_json_and_checksums(self) -> None:
        pubspec = self.write_pubspec("1.0.1+1")
        zip_path = self.write_zip(b"abc", "input with spaces.zip")
        output_dir = self.sandbox / "out with spaces"
        result = self.run_cli(
            "--pubspec", pubspec,
            "--tag", "v1.0.1",
            "--zip", zip_path,
            "--commit", COMMIT,
            "--output-dir", output_dir,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

        asset = "Better_WOA-1.0.1-win-x64.zip"
        metadata_path = output_dir / "release.json"
        sums_path = output_dir / "SHA256SUMS.txt"
        metadata_bytes = metadata_path.read_bytes()
        self.assertFalse(metadata_bytes.startswith(b"\xef\xbb\xbf"))
        self.assertTrue(metadata_bytes.endswith(b"\n"))
        self.assertNotIn(b"\r\n", metadata_bytes)
        self.assertEqual(
            json.loads(metadata_bytes),
            {
                "schema": 1,
                "product": "Better_WOA",
                "version": "1.0.1",
                "channel": "stable",
                "commit": COMMIT,
                "platform": "windows",
                "arch": "x64",
                "asset": asset,
                "sha256": ABC_SHA256,
                "size": 3,
            },
        )
        self.assertEqual(
            sums_path.read_bytes(),
            f"{ABC_SHA256}  {asset}\n".encode("utf-8"),
        )

    def write_installer(self, data: bytes = b"setup") -> Path:
        return self.write_zip(data, "fake-setup.exe")

    def test_generation_with_zip_and_installer_writes_both_metadata_files(self) -> None:
        pubspec = self.write_pubspec("1.0.1+1")
        zip_path = self.write_zip(b"abc", "fake.zip")
        installer_path = self.write_installer()
        output_dir = self.sandbox / "out"
        result = self.run_cli(
            "--pubspec", pubspec,
            "--tag", "v1.0.1",
            "--zip", zip_path,
            "--installer", installer_path,
            "--commit", COMMIT,
            "--output-dir", output_dir,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        metadata = json.loads((output_dir / "installer.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata, {
            "schema": 1,
            "product": "Better_WOA",
            "version": "1.0.1",
            "channel": "stable",
            "commit": COMMIT,
            "platform": "windows",
            "arch": "x64",
            "installer_type": "inno",
            "asset": "Better_WOA-1.0.1-win-x64-setup.exe",
            "sha256": hashlib.sha256(b"setup").hexdigest(),
            "size": 5,
        })
        assets = [
            (hashlib.sha256(b"setup").hexdigest(),
             "Better_WOA-1.0.1-win-x64-setup.exe"),
            (ABC_SHA256, "Better_WOA-1.0.1-win-x64.zip"),
        ]
        expected = "".join(f"{digest}  {name}\n" for digest, name in sorted(assets, key=lambda item: item[1]))
        self.assertEqual((output_dir / "SHA256SUMS.txt").read_text(encoding="utf-8"), expected)

    def test_missing_installer_returns_file_error(self) -> None:
        pubspec = self.write_pubspec("1.0.0+1")
        result = self.run_cli(
            "--pubspec", pubspec,
            "--tag", "v1.0.0",
            "--zip", self.write_zip(),
            "--installer", self.sandbox / "missing-setup.exe",
            "--commit", COMMIT,
            "--output-dir", self.sandbox / "out",
        )
        self.assertEqual(result.returncode, 3, result.stderr)

    def test_same_size_installer_change_during_hash_is_rejected(self) -> None:
        installer_path = self.write_installer(b"abc")
        original_open = Path.open

        class MutatingReader:
            def __init__(self, stream) -> None:
                self.stream = stream

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, traceback) -> None:
                self.stream.close()
                with original_open(installer_path, "wb") as output:
                    output.write(b"xyz")
                os.utime(installer_path, ns=(1_000_000_000, 1_000_000_000))

            def read(self, size: int = -1) -> bytes:
                return self.stream.read(size)

        def mutating_open(path, mode="r", *args, **kwargs):
            stream = original_open(path, mode, *args, **kwargs)
            if path == installer_path and mode == "rb":
                return MutatingReader(stream)
            return stream

        with mock.patch.object(Path, "open", new=mutating_open):
            with self.assertRaises(release_metadata.ReleaseError) as raised:
                release_metadata.sha256_file(installer_path)
        self.assertEqual(raised.exception.code, 3)

    def test_zip_only_generation_removes_stale_installer_metadata(self) -> None:
        pubspec = self.write_pubspec("1.0.0+1")
        zip_path = self.write_zip()
        output_dir = self.sandbox / "out"
        output_dir.mkdir()
        stale = output_dir / "installer.json"
        stale.write_text("stale installer metadata", encoding="utf-8")
        result = self.run_cli(
            "--pubspec", pubspec,
            "--tag", "v1.0.0",
            "--zip", zip_path,
            "--commit", COMMIT,
            "--output-dir", output_dir,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(stale.exists())
        self.assertEqual(
            (output_dir / "SHA256SUMS.txt").read_text(encoding="utf-8"),
            f"{ABC_SHA256}  Better_WOA-1.0.0-win-x64.zip\n",
        )

    def test_github_output_is_appended(self) -> None:
        pubspec = self.write_pubspec("1.0.0+1")
        output = self.sandbox / "github-output.txt"
        output.write_text("existing=value\n", encoding="utf-8")
        result = self.run_cli(
            "--pubspec", pubspec,
            "--tag", "v1.0.0",
            "--validate-only",
            "--github-output", output,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            output.read_text(encoding="utf-8"),
            "existing=value\nversion=1.0.0\nchannel=stable\nis_stable=true\n",
        )

    def test_existing_output_files_are_replaced_atomically(self) -> None:
        pubspec = self.write_pubspec("1.0.0+1")
        zip_path = self.write_zip()
        output_dir = self.sandbox / "out"
        output_dir.mkdir()
        old_metadata = output_dir / "release.json"
        old_sums = output_dir / "SHA256SUMS.txt"
        old_metadata.write_text("old metadata" * 100, encoding="utf-8")
        old_sums.write_text("old sums" * 100, encoding="utf-8")

        result = self.run_cli(
            "--pubspec", pubspec,
            "--tag", "v1.0.0",
            "--zip", zip_path,
            "--commit", COMMIT,
            "--output-dir", output_dir,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(old_metadata.read_text(encoding="utf-8"))["version"], "1.0.0")
        self.assertEqual(
            old_sums.read_text(encoding="utf-8"),
            f"{ABC_SHA256}  Better_WOA-1.0.0-win-x64.zip\n",
        )
        self.assertEqual(
            {path.name for path in output_dir.iterdir()},
            {"release.json", "SHA256SUMS.txt"},
        )
        self.assertFalse((output_dir / "installer.json").exists())

    def test_beta_generation_with_installer_uses_beta_channel_and_names(self) -> None:
        pubspec = self.write_pubspec("1.0.0+2")
        output_dir = self.sandbox / "out"
        result = self.run_cli(
            "--pubspec", pubspec,
            "--tag", "v1.0.0-beta2",
            "--zip", self.write_zip(b"abc", "fake.zip"),
            "--installer", self.write_installer(),
            "--commit", COMMIT,
            "--output-dir", output_dir,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        release = json.loads((output_dir / "release.json").read_text(encoding="utf-8"))
        installer = json.loads((output_dir / "installer.json").read_text(encoding="utf-8"))
        self.assertEqual(release["version"], "1.0.0-beta2")
        self.assertEqual(release["channel"], "beta")
        self.assertEqual(release["asset"], "Better_WOA-1.0.0-beta2-win-x64.zip")
        self.assertEqual(installer["version"], "1.0.0-beta2")
        self.assertEqual(installer["channel"], "beta")
        self.assertEqual(installer["installer_type"], "inno")
        self.assertEqual(installer["asset"], "Better_WOA-1.0.0-beta2-win-x64-setup.exe")


class WorkflowContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        cls.build = (ROOT / ".github" / "workflows" / "build-verify-package.yml").read_text(encoding="utf-8")
        cls.build_header, _, cls.build_jobs = cls.build.partition("\njobs:\n")

    def test_ci_is_reusable_and_runs_release_metadata_tests(self) -> None:
        self.assertIn("workflow_call:", self.ci)
        self.assertIn("python tools/test_release_metadata.py", self.ci)

    def test_build_workflow_has_read_only_top_level_permission(self) -> None:
        self.assertIn("permissions:\n  contents: read", self.build_header)
        self.assertNotIn("contents: write", self.build_header)

    def test_tag_build_reuses_ci_and_allows_skipped_test_for_non_tag(self) -> None:
        self.assertIn("uses: ./.github/workflows/ci.yml", self.build_jobs)
        self.assertIn("needs.test.result == 'success'", self.build_jobs)
        self.assertIn("needs.test.result == 'skipped'", self.build_jobs)

    def test_release_job_runs_for_tags_and_stays_draft(self) -> None:
        release_job = self.build_jobs.partition("\n  release:\n")[2]
        self.assertTrue(release_job)
        self.assertIn("if: needs.build.outputs.is_tag == 'true'", release_job)
        self.assertIn("draft: true", release_job)
        self.assertIn(
            "prerelease: ${{ needs.build.outputs.channel == 'beta' }}",
            release_job,
        )
        self.assertNotIn("if: needs.build.outputs.is_stable == 'true'", release_job)

    def test_release_action_is_pinned_and_beta_is_prerelease(self) -> None:
        release_job = self.build_jobs.partition("\n  release:\n")[2]
        self.assertIn(
            "softprops/action-gh-release@3bb12739c298aeb8a4eeaf626c5b8d85266b0e65",
            release_job,
        )
        self.assertIn("body_path: release-notes.md", release_job)
        self.assertIn("if: needs.build.outputs.is_tag == 'true'", release_job)
        self.assertIn(
            "prerelease: ${{ needs.build.outputs.channel == 'beta' }}",
            release_job,
        )
        self.assertNotIn("generate_release_notes: true", release_job)
        self.assertNotIn("steps.version.outputs.is_stable == 'true'", release_job)


if __name__ == "__main__":
    unittest.main(verbosity=2)

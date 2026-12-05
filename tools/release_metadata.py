"""校验发布版本并生成发布元数据。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys


VERSION_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:\+(0|[1-9][0-9]*))?$"
)
TAG_RE = re.compile(
    r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-beta\.?(0|[1-9][0-9]*))?$"
)
COMMIT_RE = re.compile(r"^[0-9a-fA-F]{40}$")
CHUNK_SIZE = 1024 * 1024


class ReleaseError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def read_pubspec_version(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ReleaseError(3, f"无法读取 pubspec：{path}（{exc}）") from exc

    matches = []
    for line in text.splitlines():
        match = re.match(r"^version\s*:\s*(.*?)\s*$", line)
        if match:
            matches.append(match.group(1))

    if len(matches) != 1:
        raise ReleaseError(2, f"pubspec 必须且只能包含一行 version：{path}")
    if not VERSION_RE.fullmatch(matches[0]):
        raise ReleaseError(2, f"pubspec 版本格式非法：{matches[0]!r}")
    return matches[0]


def parse_release_tag(tag: str, pubspec_version: str) -> tuple[str, str, bool]:
    pubspec_base = pubspec_version.split("+", 1)[0]
    match = TAG_RE.fullmatch(tag)
    if not match:
        raise ReleaseError(2, f"tag 格式非法：{tag!r}")
    tag_base = ".".join(match.group(1, 2, 3))
    if tag_base != pubspec_base:
        raise ReleaseError(
            2,
            f"tag 版本 {tag_base} 与 pubspec 版本 {pubspec_base} 不一致",
        )
    channel = "beta" if match.group(4) is not None else "stable"
    return tag[1:], channel, channel == "stable"


def sha256_file(path: Path) -> tuple[str, int]:
    try:
        before = path.stat()
        before_state = (
            before.st_dev,
            before.st_ino,
            before.st_size,
            before.st_mtime_ns,
            before.st_ctime_ns,
        )
        if not path.is_file():
            raise ReleaseError(3, f"资产不存在或不是文件：{path}")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while True:
                chunk = stream.read(CHUNK_SIZE)
                if not chunk:
                    break
                digest.update(chunk)
        after = path.stat()
        after_state = (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        )
    except ReleaseError:
        raise
    except OSError as exc:
        raise ReleaseError(3, f"无法读取资产：{path}（{exc}）") from exc

    if not path.exists() or after_state != before_state:
        raise ReleaseError(3, f"资产在哈希计算期间发生变化：{path}")
    return digest.hexdigest(), before.st_size


def atomic_write_text(path: Path, content: str) -> None:
    temp_path = path.with_name(f".{path.name}.tmp")
    try:
        temp_path.write_text(content, encoding="utf-8", newline="\n")
        temp_path.replace(path)
    except OSError as exc:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise ReleaseError(3, f"无法写入文件：{path}（{exc}）") from exc


def append_github_outputs(path: Path, version: str, channel: str, is_stable: bool) -> None:
    content = (
        f"version={version}\n"
        f"channel={channel}\n"
        f"is_stable={'true' if is_stable else 'false'}\n"
    )
    try:
        with path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
    except OSError as exc:
        raise ReleaseError(3, f"无法写入 GitHub Actions 输出：{path}（{exc}）") from exc


def generate_metadata(
    zip_path: Path,
    commit: str,
    output_dir: Path,
    version: str,
    channel: str,
    installer_path: Path | None = None,
) -> None:
    zip_digest, zip_size = sha256_file(zip_path)
    assets = [(zip_digest, zip_size, f"Better_WOA-{version}-win-x64.zip", "release.json", None)]
    if installer_path is not None:
        installer_digest, installer_size = sha256_file(installer_path)
        assets.append((
            installer_digest,
            installer_size,
            f"Better_WOA-{version}-win-x64-setup.exe",
            "installer.json",
            "inno",
        ))

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ReleaseError(3, f"无法创建输出目录：{output_dir}（{exc}）") from exc

    if installer_path is None:
        try:
            (output_dir / "installer.json").unlink(missing_ok=True)
        except OSError as exc:
            raise ReleaseError(3, f"无法清理旧安装器元数据：{output_dir}（{exc}）") from exc

    checksums = []
    for digest, size, asset, json_name, installer_type in assets:
        metadata = {
            "schema": 1,
            "product": "Better_WOA",
            "version": version,
            "channel": channel,
            "commit": commit,
            "platform": "windows",
            "arch": "x64",
        }
        if installer_type is not None:
            metadata["installer_type"] = installer_type
        metadata.update({"asset": asset, "sha256": digest, "size": size})
        atomic_write_text(
            output_dir / json_name,
            json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        )
        checksums.append((asset, f"{digest}  {asset}\n"))
    atomic_write_text(
        output_dir / "SHA256SUMS.txt",
        "".join(line for _, line in sorted(checksums)),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="校验发布版本并生成发布元数据")
    parser.add_argument("--pubspec", required=True, type=Path)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--zip", type=Path)
    parser.add_argument("--installer", type=Path)
    parser.add_argument("--commit")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--github-output", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.validate_only and any(
        value is not None for value in (args.zip, args.installer, args.commit, args.output_dir)
    ):
        parser.error("--validate-only 不得与 --zip、--installer、--commit、--output-dir 同时使用")
    if not args.validate_only and any(
        value is None for value in (args.zip, args.commit, args.output_dir)
    ):
        parser.error("生成模式必须提供 --zip、--commit、--output-dir")
    if args.commit is not None and not COMMIT_RE.fullmatch(args.commit):
        parser.error("--commit 必须是 40 位十六进制 SHA")

    try:
        pubspec_version = read_pubspec_version(args.pubspec)
        version, channel, is_stable = parse_release_tag(args.tag, pubspec_version)
        if args.github_output is not None:
            append_github_outputs(args.github_output, version, channel, is_stable)
        if not args.validate_only:
            generate_metadata(
                args.zip, args.commit, args.output_dir, version, channel, args.installer
            )
    except ReleaseError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return exc.code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

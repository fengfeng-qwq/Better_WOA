# -*- coding: utf-8 -*-
"""公开快照不再含旧 Git 历史：fixture 必须存在、哈希固定、基线用例不得再调用 git show。"""
import hashlib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "bridge" / "fixtures" / "history"
SOURCES = (
    "bridge/test_delay_duration.py",
    "bridge/test_family_shadow.py",
    "bridge/test_frame_vote_flow.py",
    "bridge/test_profile_source.py",
    "bridge/test_pure_helpers.py",
    "bridge/test_staff_shortcut.py",
    "bridge/test_stand_fresh_frame.py",
    "bridge/test_tower_shadow.py",
)
fails = []


def check(ok, message):
    print(("  ok   " if ok else "  FAIL ") + message)
    if not ok:
        fails.append(message)


manifest = {}
for line in (FIXTURES / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
    digest, name = line.split("  ", 1)
    manifest[name] = digest

for name, digest in sorted(manifest.items()):
    path = FIXTURES / name
    got = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""
    check(got == digest, f"fixture 哈希固定：{name}")

check(len(manifest) == 7, "必须正好有 7 个去重后的历史 fixture")
for source in SOURCES:
    text = (ROOT / source).read_text(encoding="utf-8")
    check("ab_git" not in text, f"{source} 不再依赖 ab_git")
    check('"show"' not in text and "'show'" not in text, f"{source} 不再调用 git show")
    check("git show" not in text.lower(), f"{source} 不再声称从 git show 取基线")

print("\n%s" % ("ALL HISTORY-FIXTURE TESTS PASS" if not fails else "FAILED: %r" % fails))
sys.exit(1 if fails else 0)

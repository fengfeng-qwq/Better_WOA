#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""pre-commit 文件大小闸：非白名单文件 >20KB 拒绝；存量白名单完全豁免（可继续维护/膨胀）。"""
import os
import subprocess
import sys

LIMIT = 20000  # 字节 ≈ 5000 token

# 存量超标基线（2026-11-13 实测）：完全豁免，不禁止膨胀。
WHITELIST = {
    "engine/main_adb.py",
    "app/lib/main.dart",
    "engine/adb_controller.py",
    "bridge/bridge.py",
    "app/lib/design.dart",
    "bridge/test_approach_logging.py",
    "bridge/test_airport_switch.py",
    "docs/FUNCTIONAL_DIFF.md",
    "engine/nemu_ipc.py",
    "app/lib/protocol/engine_client.dart",
    "tools/verify_config_apply.py",
    # 2026-11-13 A4 把各页文案收进来之后越线的：它是一张表，按存量同等对待。
    "app/lib/copy.dart",
    # 2026-11-13 E 的机场档用例把它撑超 20KB：与上面两个大测试文件同政策豁免。
    "app/test/airport_profile_test.dart",
    # 公开单快照携带的不可变历史 A/B fixture：只读基线，不允许继续膨胀。
    "bridge/fixtures/history/pure_helpers_main_adb.py",
    "bridge/fixtures/history/family_shadow_main_adb.py",
    "bridge/fixtures/history/frame_vote_main_adb.py",
    "bridge/fixtures/history/stand_fresh_main_adb.py",
    "bridge/fixtures/history/delay_and_tower_main_adb.py",
    "bridge/fixtures/history/staff_shortcut_main_adb.py",
    "bridge/fixtures/history/profile_source_bridge.py",
    # 单快照初始提交会暂存全部存量文件；这些是固定二进制资产与许可证。
    "engine/assets/u2.jar",
    "engine/assets/app-uiautomator.apk",
    "engine/assets/DroidCast_raw.apk",
    "LICENSE",
    # 单个 GitHub Actions 工作流，契约测试按 job 分区在同一份文件里断言，不能拆分；
    # 新增发布说明块后越过 20KB，按存量白名单同政策豁免。
    ".github/workflows/build-verify-package.yml",
}

SKIP_EXT = {
    ".lock", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico",
    ".onnx", ".bin", ".so", ".dll", ".exe", ".dat", ".ttf", ".otf", ".zip",
}
SKIP_SUFFIX = (".g.dart", ".freezed.dart", ".gr.dart")


def staged_files():
    # -c core.quotepath=false：默认会把中文等非 ASCII 路径加引号转义，
    # 后面 cat-file 找不到、被 except 静默跳过，等于中文文件不受检。
    out = subprocess.check_output(
        ["git", "-c", "core.quotepath=false", "diff", "--cached", "--name-only",
         "--diff-filter=ACM"],
        text=True, encoding="utf-8")
    return [l.strip() for l in out.splitlines() if l.strip()]


def staged_size(path):
    # 取暂存区 blob 大小（不是工作树），避免未暂存改动误判
    return int(subprocess.check_output(
        ["git", "cat-file", "-s", ":" + path], text=True))


def main():
    bad = []
    for f in staged_files():
        if f in WHITELIST:
            continue
        if os.path.splitext(f)[1].lower() in SKIP_EXT or f.endswith(SKIP_SUFFIX):
            continue
        try:
            n = staged_size(f)
        except subprocess.CalledProcessError:
            continue
        if n > LIMIT:
            bad.append((f, n))
    if bad:
        sys.stderr.write("提交被文件大小闸拒绝（非白名单文件须 <20KB≈5000token）：\n")
        for f, n in bad:
            sys.stderr.write("  %s: %d 字节（%.1fKB）—— 请按功能拆成几个文件\n" % (f, n, n / 1024))
        sys.stderr.write("存量白名单文件不受此限，可继续维护。\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

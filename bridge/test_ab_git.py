# -*- coding: utf-8 -*-
"""ab_git.git_exe() 自己的用例（纯逻辑，不碰设备、不联网）。

这个模块是「反证旧写法」那七个用例的唯一 git 入口，它自己原先没有用例 ——
也就是说「WOA_GIT 优先」和「找不到时说人话」两条全靠一次性脚本口头验过。
这里钉三条：

  1. `WOA_GIT` 指到一个**存在的**文件时必须返回它，哪怕 PATH 与候选表里也各有货；
  2. 三处来源全都不可用时必须抛 `RuntimeError`，且消息里点出 `WOA_GIT`
     （不是返回空串、不是 `FileNotFoundError`、也不是静默退回裸名字 "git"）；
  3. 正常机器上返回的那个路径 `os.path.exists()` 必须为真。

跑法：`python bridge/test_ab_git.py`，非零退出码即失败。
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
sys.path.insert(0, HERE)
from core import paths  # noqa: E402
import ab_git  # noqa: E402

# 假 git 的落点跟着仓库约定走（paths.tmp_dir()），别写死某台机器的目录 ——
# 写死 E:\Better_WOA\tmp 的话 CI runner 上第一步 open() 就炸。
TMP_DIR = tempfile.mkdtemp(prefix="woa_abgit_", dir=paths.tmp_dir())
TMP_FAKE = os.path.join(TMP_DIR, "fake_git.exe")
ORIG_CANDIDATES = ab_git.CANDIDATES
fails = []


def cleanup_tmp():
    shutil.rmtree(TMP_DIR, ignore_errors=True)


def check(ok, msg):
    print(("  ok   " if ok else "  FAIL ") + msg)
    if not ok:
        fails.append(msg)


def with_env(woa_git, which_result, candidates):
    """在指定环境下调用 git_exe()，返回 (结果或异常, 是否抛异常)。"""
    real_env = os.environ.get("WOA_GIT")
    real_which = ab_git.shutil.which
    real_cand = ab_git.CANDIDATES
    try:
        if woa_git is None:
            os.environ.pop("WOA_GIT", None)
        else:
            os.environ["WOA_GIT"] = woa_git
        ab_git.shutil.which = lambda name: which_result
        ab_git.CANDIDATES = candidates
        try:
            return ab_git.git_exe(), None
        except BaseException as e:              # 原样带回，交给调用方判类型
            return e, e
    finally:
        # 三样都必须还原：同进程里还有别的用例要靠真实环境找 git
        if real_env is None:
            os.environ.pop("WOA_GIT", None)
        else:
            os.environ["WOA_GIT"] = real_env
        ab_git.shutil.which = real_which
        ab_git.CANDIDATES = real_cand


print("=== 1) WOA_GIT 点名优先，压过 PATH 与候选表 ===")
open(TMP_FAKE, "w").close()
try:
    other = sys.executable                      # 一个确实存在、但不是 git 的文件
    got, err = with_env(TMP_FAKE, other, (other,))
    check(err is None and got == TMP_FAKE,
          "WOA_GIT 存在时必须返回它（实得 %r，异常 %r）" % (got, err))
finally:
    os.remove(TMP_FAKE)

print("=== 2) 三处来源全不可用：抛 RuntimeError 且点名 WOA_GIT ===")
got, err = with_env(os.path.join(TMP_DIR, "definitely_no_git_here.exe"), None, ())
check(isinstance(err, RuntimeError),
      "要抛 RuntimeError，不是返回空串/裸名字（实得 %r）" % (got,))
check(isinstance(err, RuntimeError) and "WOA_GIT" in str(err),
      "消息里要写出 WOA_GIT 这个出路（实得 %r）" % (str(got)[:120],))
check(not isinstance(got, str), "失败路径绝不能返回一个可用的字符串（实得 %r）" % (got,))

print("=== 3) 正常机器上返回的必须是个存在的路径 ===")
got, err = with_env(None, None, ab_git.CANDIDATES)
check(err is None and isinstance(got, str) and os.path.exists(got),
      "本机应该能找到 git（实得 %r 异常 %r）" % (got, err))
check(ab_git.CANDIDATES == ORIG_CANDIDATES, "候选表已被还原（不是被前面用例留下的空表）")

cleanup_tmp()
print("\n%s" % ("ALL AB-GIT TESTS PASS" if not fails else "FAILED: %r" % fails))
sys.exit(1 if fails else 0)

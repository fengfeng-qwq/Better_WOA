# -*- coding: utf-8 -*-
r"""nemu_ipc 启用失败时的诊断输出。

用户只会说「IPC 不可用」，所以失败那一下必须自己说清楚：serial 推成了哪个实例号、
vms 里有哪些实例、每个目录下探过哪些位置、保活状态读到没有。

还钉一条安全约束：诊断行**不能含 ⚠️/「超时」**。main_adb.py 把这些词算进
consecutive_timeout_count，启动期连打几条就可能误触发防卡死的紧急找领奖。

不碰设备、不碰真机目录：vms 扫描与目录回退全部打桩。
跑法：.venv/Scripts/python.exe bridge/test_nemu_diagnostics.py
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))

import emulator_discovery  # noqa: E402
from nemu_ipc import NemuIpcHelper  # noqa: E402

fails = []
DLL = "external_renderer_ipc.dll"


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class FakeCtrl:
    def __init__(self, serial="127.0.0.1:16416", mumu_path=""):
        self.device_serial = serial
        self.mumu_path = mumu_path
        self.adb_path = ""
        self._nemu_folder_callback = None
        self.notified = []

    def get_screenshot(self, force_method=None):
        return None


def run_screenshot(ctrl):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        img = NemuIpcHelper(ctrl).get_screenshot()
    return img, buf.getvalue()


tmp_root = tempfile.mkdtemp(prefix="woa_nemu_diag_")
orig_vms = emulator_discovery.get_mumu_serials_from_vms
orig_scan = emulator_discovery.get_mumu_nemu_folders_for_serial
try:
    inst_dir = os.path.join(tmp_root, "MuMuPlayer-12.0")
    os.makedirs(inst_dir, exist_ok=True)
    emulator_discovery.get_mumu_serials_from_vms = lambda: [
        ("127.0.0.1:16384", "MuMuPlayer-12.0-0", inst_dir),
        ("127.0.0.1:16416", "MuMuPlayer-15.0-1", inst_dir),
    ]
    emulator_discovery.get_mumu_nemu_folders_for_serial = lambda s: []

    print("--- 1) 目录里没有 dll：要说清 serial、实例、vms 清单")
    img, out = run_screenshot(FakeCtrl("127.0.0.1:16416"))
    check(img is None, "拿不到图时返回 None")
    check("未启用 nemu_ipc" in out, "有一句总因")
    check("serial=127.0.0.1:16416" in out, "带上设备 serial：\n%s" % out.strip())
    check("MuMuPlayer-15.0-1" in out, "列出 vms 里的实例名")
    check("没有 %s" % DLL in out or "没有 " + DLL in out, "说清是缺 dll")
    check("nx_main/sdk" in out, "列出探过的相对位置")

    print("--- 2) 诊断行不能喂防卡死（不许有 ⚠️ 和「超时」）")
    check("⚠️" not in out, "输出里没有 ⚠️")
    check("超时" not in out, "输出里没有「超时」")

    print("--- 3) 只打印一次")
    h = NemuIpcHelper(FakeCtrl("127.0.0.1:16416"))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        h.get_screenshot()
        h.get_screenshot()
    n = buf.getvalue().count("未启用 nemu_ipc")
    check(n == 1, "连续两次失败只打一遍诊断（实得 %d）" % n)

    print("--- 4) 端口不在 MuMu 段内：不许甩锅成「没找到 MuMu」")
    img, out = run_screenshot(FakeCtrl("127.0.0.1:5555"))
    check(img is None, "返回 None")
    check("16384+32n" in out, "直接说端口段不对：\n%s" % out.strip())

    print("--- 5) serial 在 vms 里找不到时要说出来")
    img, out = run_screenshot(FakeCtrl("127.0.0.1:16576"))
    check("vms 里没有 serial=127.0.0.1:16576" in out, "点名没匹配到：\n%s" % out.strip())
    check("实例号 6" in out, "顺带给出按端口算出的实例号")

    print("--- 6) 有 dll 但加载不了：要说「加载失败」而不是「没找到」")
    fake = os.path.join(tmp_root, "fake_install")
    fp = os.path.join(fake, "nx_main", "sdk", DLL)
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    with open(fp, "wb") as f:
        f.write(b"not a dll")
    emulator_discovery.get_mumu_serials_from_vms = lambda: [
        ("127.0.0.1:16416", "MuMuPlayer-15.0-1", fake)]
    img, out = run_screenshot(FakeCtrl("127.0.0.1:16416"))
    check(img is None, "返回 None")
    check("DLL 加载失败" in out, "诊断区分「有文件但加载不了」：\n%s" % out.strip())
    check("⚠️" not in out and "超时" not in out, "这一段也不许喂防卡死")
finally:
    emulator_discovery.get_mumu_serials_from_vms = orig_vms
    emulator_discovery.get_mumu_nemu_folders_for_serial = orig_scan
    shutil.rmtree(tmp_root, ignore_errors=True)

print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)
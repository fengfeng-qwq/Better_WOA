# -*- coding: utf-8 -*-
r"""MuMu 实例目录名与保活配置：ROM 版本段不再钉死 12.0。

背景：MuMu 6.x 的安卓 15 实例目录叫 `MuMuPlayer-15.0-1`，旧正则只认 `-12.0-`，
于是 adb 扫描拿不到实例号（兜底成 0），保活检查也永远读不到配置。

钉住四条：
1. 12.0 / 15.0 / Global / 明日方舟专版 的名字都要解出同一个尾部编号，且 11 不能解成 1；
2. 没有 .nemu 端口记录时按 16384+32*id 兜底，15.0 的实例也要算得出来；
3. 保活配置按真实目录名去找，读到 false/true/没读到 三种状态要能区分；
4. 多开时不能串号：实例 1 开着保活不能影响实例 0 的判断。

不碰设备、不碰真机上的 MuMu 目录（全部临时目录树 + 打桩）。
跑法：.venv/Scripts/python.exe bridge/test_mumu_vm_naming.py
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))

import emulator_discovery  # noqa: E402
from emulator_discovery import _mumu_id_from_name, get_mumu_serials_from_vms  # noqa: E402
from nemu_ipc import NemuIpcHelper  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class FakeCtrl:
    device_serial = "127.0.0.1:16416"
    mumu_path = ""
    adb_path = ""
    _nemu_folder_callback = None

    def get_screenshot(self, force_method=None):
        return None


def write_keepalive(root, vm_name, value):
    p = os.path.join(root, "vms", vm_name, "configs")
    os.makedirs(p, exist_ok=True)
    with open(os.path.join(p, "customer_config.json"), "w", encoding="utf-8") as f:
        json.dump({"customer": {"app_keptlive": value}}, f)


tmp_root = tempfile.mkdtemp(prefix="woa_mumu_naming_")
orig_bases = emulator_discovery._get_mumu_base_dirs
try:
    print("--- 1) 实例目录名 -> 编号")
    cases = [
        ("MuMuPlayer-12.0-0", 0),
        ("MuMuPlayer-15.0-1", 1),
        ("MuMuPlayer-15.0-11", 11),
        ("MuMuPlayerGlobal-12.0-3", 3),
        ("muMuPlayer-15.0-4", 4),
        ("YXArkNights-12.0-2", 2),
        ("myandrovm", None),
        ("MuMuPlayer-15.0-", None),
        ("MuMuPlayer-15.0-abc", None),
    ]
    for name, want in cases:
        got = _mumu_id_from_name(name)
        check(got == want, "%r -> %r（期望 %r）" % (name, got, want))

    print("--- 2) 没有 .nemu 端口记录时按 16384+32*id 兜底（15.0 实例）")
    base = os.path.join(tmp_root, "install")
    os.makedirs(os.path.join(base, "vms", "MuMuPlayer-15.0-1"), exist_ok=True)
    os.makedirs(os.path.join(base, "vms", "MuMuPlayer-12.0-0"), exist_ok=True)
    emulator_discovery._get_mumu_base_dirs = lambda: [base]
    got = get_mumu_serials_from_vms()
    serials = {name: serial for serial, name, _d in got}
    check(serials.get("MuMuPlayer-15.0-1") == "127.0.0.1:16416",
          "15.0 实例算出 16416：%r" % serials.get("MuMuPlayer-15.0-1"))
    check(serials.get("MuMuPlayer-12.0-0") == "127.0.0.1:16384",
          "12.0 实例照旧 16384：%r" % serials.get("MuMuPlayer-12.0-0"))

    print("--- 3) 保活配置按真实目录名找")
    write_keepalive(base, "MuMuPlayer-15.0-1", "false")
    h = NemuIpcHelper(FakeCtrl())
    check(h._check_keep_alive(base, 1) is True, "读到 false -> 放行")
    check(h._keepalive_state == "off", "状态 off（得到 %r）" % h._keepalive_state)

    write_keepalive(base, "MuMuPlayer-15.0-1", "true")
    h = NemuIpcHelper(FakeCtrl())
    check(h._check_keep_alive(base, 1) is False, "读到 true -> 拦住")
    check(h._keepalive_state == "on", "状态 on（得到 %r）" % h._keepalive_state)

    h = NemuIpcHelper(FakeCtrl())
    check(h._check_keep_alive(base, 7) is True, "没有该实例的配置 -> 放行")
    check(h._keepalive_state == "unknown", "状态 unknown（得到 %r）" % h._keepalive_state)

    print("--- 4) 多开不能串号")
    write_keepalive(base, "MuMuPlayer-15.0-0", "false")
    h = NemuIpcHelper(FakeCtrl())
    check(h._check_keep_alive(base, 0) is True, "实例 1 开着保活，不影响实例 0")
    check(h._keepalive_state == "off", "实例 0 读的是自己那份：%r" % h._keepalive_state)
    h = NemuIpcHelper(FakeCtrl())
    check(h._check_keep_alive(base, 1) is False, "实例 1 仍然被拦住")

    print("--- 5) 没有 vms 目录时不能炸")
    h = NemuIpcHelper(FakeCtrl())
    check(h._check_keep_alive(os.path.join(tmp_root, "nope"), 0) is True, "目录不存在 -> 放行")
    check(h._keepalive_state == "unknown", "状态 unknown")
finally:
    emulator_discovery._get_mumu_base_dirs = orig_bases
    shutil.rmtree(tmp_root, ignore_errors=True)

print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)
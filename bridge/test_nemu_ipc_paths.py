# -*- coding: utf-8 -*-
r"""nemu_ipc 的 DLL 落点发现：MuMu 6.x 把 external_renderer_ipc.dll 换到了新位置。

钉住三件事：
1. 只落在 nx_main/sdk（MuMu 6.x 主程序目录）的 dll 必须被认出来 —— 这是改之前会漏的；
2. nx_device 下按 ROM 分目录（12.0 / 15.0），新的排前面；
3. 老位置 shell/sdk 仍然认，别把老用户砍了。

不碰设备、不碰真机上的 MuMu 安装目录：全部用临时目录树。
跑法：.venv/Scripts/python.exe bridge/test_nemu_ipc_paths.py
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))

import nemu_ipc  # noqa: E402
from nemu_ipc import NemuIpcHelper, find_ipc_dlls, find_ipc_rom_dirs  # noqa: E402
import emulator_discovery  # noqa: E402

fails = []
DLL = "external_renderer_ipc.dll"


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def make_tree(base, rels):
    """按相对路径造一棵只有空文件的假 MuMu 目录树。"""
    for rel in rels:
        fp = os.path.join(base, *rel.split("/"))
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        with open(fp, "wb") as f:
            f.write(b"\0")
    return base


def rel_paths(folder, found):
    return sorted(os.path.relpath(p, folder).replace("\\", "/") for p in found)


class FakeCtrl:
    def __init__(self, serial="127.0.0.1:16416", mumu_path="", adb_path=""):
        self.device_serial = serial
        self.mumu_path = mumu_path
        self.adb_path = adb_path
        self.notified = []
        self._nemu_folder_callback = self.notified.append

    def get_screenshot(self, force_method=None):
        return None


tmp_root = tempfile.mkdtemp(prefix="woa_nemu_paths_")
try:
    print("--- 1) 只有 nx_main/sdk（MuMu 6.x 的新落点）")
    d = make_tree(os.path.join(tmp_root, "a"), ["nx_main/sdk/" + DLL])
    got = find_ipc_dlls(d)
    check(rel_paths(d, got) == ["nx_main/sdk/" + DLL], "能探到 nx_main/sdk：%s" % rel_paths(d, got))

    print("--- 2) nx_device 多 ROM：新的在前")
    d = make_tree(os.path.join(tmp_root, "b"), [
        "nx_device/12.0/shell/sdk/" + DLL,
        "nx_device/15.0/shell/sdk/" + DLL,
    ])
    got = rel_paths(d, find_ipc_dlls(d))
    check(set(got) == {"nx_device/12.0/shell/sdk/" + DLL, "nx_device/15.0/shell/sdk/" + DLL},
          "两份都探到：%s" % got)
    # find_ipc_dlls 返回绝对路径且新→旧，用 ROM 目录名验顺序
    roms = [p.split(os.sep)[len(d.split(os.sep)) + 1] for p in find_ipc_dlls(d)]
    check(roms == ["15.0", "12.0"], "排序按 ROM 版本降序：%s" % roms)
    romdirs = [os.path.basename(p) for p in find_ipc_rom_dirs(d)]
    check(romdirs == ["15.0", "12.0"], "connect 用的 ROM 目录列表也降序：%s" % romdirs)

    print("--- 3) 三处同时存在时的总顺序")
    d = make_tree(os.path.join(tmp_root, "c"), [
        "shell/sdk/" + DLL,
        "nx_device/12.0/shell/sdk/" + DLL,
        "nx_device/9.0/shell/sdk/" + DLL,
        "nx_main/sdk/" + DLL,
    ])
    order = [os.path.relpath(p, d).replace("\\", "/") for p in find_ipc_dlls(d)]
    check(order[0] == "nx_main/sdk/" + DLL, "nx_main 排第一：%s" % order)
    check(order[1] == "nx_device/12.0/shell/sdk/" + DLL, "12.0 在 9.0 之前（按版本号不是按字符串）：%s" % order)
    check(order[-1] == "shell/sdk/" + DLL, "老位置垫底仍然认：%s" % order)

    print("--- 4) 反向：什么都没有的目录不能返回任何东西")
    d = os.path.join(tmp_root, "d")
    os.makedirs(os.path.join(d, "nx_main"), exist_ok=True)
    check(find_ipc_dlls(d) == [], "只有空 nx_main 目录 -> []")
    check(find_ipc_dlls(os.path.join(tmp_root, "not_exist")) == [], "目录不存在 -> []")

    print("--- 5) 走 find_folder_and_id：手动指定的 MuMu 路径只有新落点也要认")
    d = make_tree(os.path.join(tmp_root, "e"), ["nx_main/sdk/" + DLL])
    ctrl = FakeCtrl(mumu_path=d)
    folder, index = NemuIpcHelper(ctrl).find_folder_and_id()
    check(folder == os.path.abspath(d), "返回我们给的目录：%r" % folder)
    check(index == 1, "16416 -> instance_id 1：%r" % index)
    check(ctrl.notified == [os.path.abspath(d)], "回填回调触发了一次：%s" % ctrl.notified)

    print("--- 6) 机器上没有 dll 时必须返回 None，且不去扫真机")
    orig_vms = emulator_discovery.get_mumu_serials_from_vms
    orig_folders = emulator_discovery.get_mumu_nemu_folders_for_serial
    emulator_discovery.get_mumu_serials_from_vms = lambda: []
    emulator_discovery.get_mumu_nemu_folders_for_serial = lambda s: []
    try:
        d = os.path.join(tmp_root, "f")
        os.makedirs(d, exist_ok=True)
        ctrl = FakeCtrl(mumu_path=d)
        folder, index = NemuIpcHelper(ctrl).find_folder_and_id()
        check((folder, index) == (None, None), "空目录树 -> (None, None)")
        ctrl = FakeCtrl(mumu_path=os.path.join(tmp_root, "e"), serial="127.0.0.1:7555")
        check(NemuIpcHelper(ctrl).find_folder_and_id() == (None, None),
              "端口不是 16xxx 时不猜实例号")
    finally:
        emulator_discovery.get_mumu_serials_from_vms = orig_vms
        emulator_discovery.get_mumu_nemu_folders_for_serial = orig_folders

    print("--- 7) emulator_discovery 的 dll 探测与 nemu_ipc 用同一张表")
    d = make_tree(os.path.join(tmp_root, "g"), [
        "nx_device/12.0/shell/sdk/" + DLL,
        "nx_main/sdk/" + DLL,
    ])
    got = emulator_discovery._find_dll_in_folder(d)
    check(got == os.path.join(d, "nx_main", "sdk", DLL),
          "发现模块也优先给新构建：%r" % (got,))
finally:
    shutil.rmtree(tmp_root, ignore_errors=True)

print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)

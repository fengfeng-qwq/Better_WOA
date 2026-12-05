# -*- coding: utf-8 -*-
r"""配置目录独立到 %APPDATA%\Better_WOA，以及从老目录的一次性复制。

以前 Flutter 版与 Tk 版共用 `%APPDATA%\WOA_AutoBot\config.json`，出事过两次
（整份覆盖把 56 键压成 4 键）。现在各写各的：

1. WOA_DATA_DIR 仍然最优先（测试与多实例沙箱靠它）；
2. 没给就用 `%APPDATA%\\Better_WOA`；
3. 复制是逐文件、幂等的：新目录里缺哪份补哪份（config*.json 与 airports.json），
   已存在的一份都不许动；
4. 复制是只读老文件 —— 老目录的字节一个都不许变，Tk 版爱怎么写还怎么写。

不碰设备。APPDATA 指到临时目录，绝不读真配置。
跑法：.venv/Scripts/python.exe bridge/test_config_dir.py
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, HERE)

import bridge  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def write_cfg(dirpath, name, payload):
    os.makedirs(dirpath, exist_ok=True)
    p = os.path.join(dirpath, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    return p


def reset_env(appdata):
    """把 APPDATA 指到临时目录并清掉复制缓存。"""
    os.environ["APPDATA"] = appdata
    os.environ.pop("WOA_DATA_DIR", None)
    bridge._LEGACY_COPIED = None


tmp_root = tempfile.mkdtemp(prefix="woa_cfgdir_")
saved_appdata = os.environ.get("APPDATA")
saved_datadir = os.environ.get("WOA_DATA_DIR")
try:
    print("--- 1) WOA_DATA_DIR 最优先，且不碰老目录")
    appdata = os.path.join(tmp_root, "a1")
    legacy = os.path.join(appdata, "WOA_AutoBot")
    write_cfg(legacy, "config.json", {"k": "legacy"})
    reset_env(appdata)
    sandbox = os.path.join(tmp_root, "sandbox")
    os.makedirs(sandbox, exist_ok=True)
    os.environ["WOA_DATA_DIR"] = sandbox
    check(bridge._config_dir() == sandbox, "给了 WOA_DATA_DIR 就用它：%r" % bridge._config_dir())
    check(bridge._LEGACY_COPIED is None, "走沙箱时根本不做复制")
    check(os.listdir(sandbox) == [], "沙箱目录里没多出东西：%s" % os.listdir(sandbox))
    check(json.load(open(os.path.join(legacy, "config.json"), encoding="utf-8")) == {"k": "legacy"},
          "老目录一字未动")

    print("--- 2) 默认落点是 %APPDATA%\\Better_WOA")
    appdata = os.path.join(tmp_root, "a2")
    legacy = os.path.join(appdata, "WOA_AutoBot")
    old_file = write_cfg(legacy, "config.json", {"screenshot_method": "nemu_ipc", "a": 1})
    old2 = write_cfg(legacy, "config_2.json", {"b": 2})
    old_log = write_cfg(legacy, "engine_exit.log", {"c": 3})
    before = {p: sha(p) for p in (old_file, old2, old_log)}
    mtime_before = {p: os.stat(p).st_mtime_ns for p in (old_file, old2, old_log)}
    reset_env(appdata)
    got = bridge._config_dir()
    check(got == os.path.join(appdata, "Better_WOA"), "路径是 Better_WOA：%r" % got)
    check(sorted(bridge._LEGACY_COPIED or []) == ["config.json", "config_2.json"],
          "只复制 config*.json，日志不带：%s" % bridge._LEGACY_COPIED)
    moved = json.load(open(os.path.join(got, "config.json"), encoding="utf-8"))
    check(moved == {"screenshot_method": "nemu_ipc", "a": 1}, "内容照搬：%s" % moved)
    check(not os.path.exists(os.path.join(got, "engine_exit.log")), "非配置文件没被顺手搬走")
    check(all(sha(p) == h for p, h in before.items()), "老目录三份文件字节未变（只读复制）")
    check(all(os.stat(p).st_mtime_ns == m for p, m in mtime_before.items()), "老文件的 mtime 也没动过")

    print("--- 3) 逐文件补：已有的绝不覆盖，缺的（含 airports.json）补进来")
    appdata = os.path.join(tmp_root, "a3")
    legacy = os.path.join(appdata, "WOA_AutoBot")
    new = os.path.join(appdata, "Better_WOA")
    old_cfg = write_cfg(legacy, "config.json", {"v": "legacy"})
    old_air = write_cfg(legacy, "airports.json", {"HKG": {"staff": 40}})
    mine = write_cfg(new, "config.json", {"v": "mine"})
    before = {p: sha(p) for p in (old_cfg, old_air)}
    mtimes = {p: os.stat(p).st_mtime_ns for p in (old_cfg, old_air)}
    reset_env(appdata)
    check(bridge._config_dir() == new, "默认路径正确")
    check(bridge._LEGACY_COPIED == ["airports.json"],
          "只补缺的那个：%s" % bridge._LEGACY_COPIED)
    check(json.load(open(mine, encoding="utf-8")) == {"v": "mine"}, "我的 config.json 没被老内容盖掉")
    air = json.load(open(os.path.join(new, "airports.json"), encoding="utf-8"))
    check(air == {"HKG": {"staff": 40}}, "机场档搬过来了：%s" % air)
    check(all(sha(p) == h for p, h in before.items()), "老目录两份文件字节未变")
    check(all(os.stat(p).st_mtime_ns == m for p, m in mtimes.items()), "老文件的 mtime 也没动过")

    print("--- 4) 两边都齐了 -> 什么都不做")
    reset_env(appdata)
    check(bridge._config_dir() == new, "路径仍对")
    check(bridge._LEGACY_COPIED == [], "全都在了 -> 空列表：%s" % bridge._LEGACY_COPIED)

    print("--- 5) 没有老目录时静默通过；config.load 要能报出复制了什么")
    appdata = os.path.join(tmp_root, "a5")
    reset_env(appdata)
    check(bridge._config_dir() == os.path.join(appdata, "Better_WOA"), "没有老目录也返回新路径")
    check(bridge._LEGACY_COPIED == [], "没东西可复制 -> 空列表")
    r = bridge.m_config_load({})
    check(r["exists"] is False and r["migrated"] == [], "未落盘时 exists=False：%s" % list(r))
    appdata = os.path.join(tmp_root, "a6")
    write_cfg(os.path.join(appdata, "WOA_AutoBot"), "config.json", {"hello": 1})
    reset_env(appdata)
    r = bridge.m_config_load({})
    check(r["exists"] is True, "复制完再读就存在了")
    check(r["migrated"] == ["config.json"], "响应里带上了复制记录：%s" % r["migrated"])
    check(r["data"] == {"hello": 1}, "读到的就是复制过来的内容：%s" % r["data"])

    print("--- 6) 多实例命名不变")
    os.environ["WOA_DATA_DIR"] = os.path.join(tmp_root, "a7")
    bridge._instance_id = 1
    check(bridge._config_path().endswith("config.json"), "实例 1 -> config.json")
    check(bridge._config_path(2).endswith("config_2.json"), "实例 2 -> config_2.json")
finally:
    if saved_appdata is None:
        os.environ.pop("APPDATA", None)
    else:
        os.environ["APPDATA"] = saved_appdata
    if saved_datadir is None:
        os.environ.pop("WOA_DATA_DIR", None)
    else:
        os.environ["WOA_DATA_DIR"] = saved_datadir
    bridge._LEGACY_COPIED = None
    shutil.rmtree(tmp_root, ignore_errors=True)

print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)
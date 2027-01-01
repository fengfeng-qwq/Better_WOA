# -*- coding: utf-8 -*-
"""命令行接管通道（桥侧，不碰设备）：发现文件、单实例锁、响应路由、无头退出。

钉住的契约：
  · 发现文件只在「无头桥」或「开发者选项打开」时写，且带 port/token；带前端的默认桥不写；
  · 状态文件退出时删除；进程死后 snapshot 指向的 pid 不算活；
  · 同实例第二把锁拿不到（acquire_instance_lock False）；
  · 无头桥收 bridge.shutdown 置退出标志，不因 stdin 关闭而退；
  · 每条命令连接只收到自己 id 的响应（不经 stdout 也能拿到）；
  · config.apply 把 developer_cli_control_enabled 认作 applied，不落进 unknown_key。

跑法：python bridge/test_cli_control.py（非零退出码 = 用例失败）
"""
import json
import os
import socket
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
os.environ["WOA_DATA_DIR"] = ""
import bridge  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def reset_sandbox():
    d = tempfile.mkdtemp(prefix="woa_cli_")
    os.environ["WOA_DATA_DIR"] = d
    bridge._state_written = False
    bridge._state_info.update({"port": None, "token": None, "owner": None, "started": None})
    return d


class DummySink:
    """接住 sink.respond 的回包，记录发给 stdout 的帧。"""

    def __init__(self):
        self.sent = []

    def respond(self, rid, result=None, error=None):
        self.sent.append({"id": rid, "result": result, "error": error})
        return True


print("=== 1) 发现文件：默认不写，允许时写且带 port/token")
sb = reset_sandbox()
old_sink = bridge.sink
bridge.sink = DummySink()
try:
    bridge._state_info.update({"port": 45678, "token": "tok", "owner": "ui", "started": 1})
    os.environ.pop("WOA_HEADLESS", None)
    bridge.refresh_state_file({"developer_cli_control_enabled": False})
    check(not os.path.exists(bridge._state_path()), "前端默认档不写发现文件")
    ok = bridge.refresh_state_file({"developer_cli_control_enabled": True})
    path = bridge._state_path()
    data = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    check(ok and data.get("port") == 45678 and data.get("token") == "tok",
          "开发者开关打开时写 port/token")
    os.environ["WOA_HEADLESS"] = "1"
    check(bridge.refresh_state_file({"developer_cli_control_enabled": False}),
          "无头桥不依赖开发者开关")
    bridge.remove_state_file()
    check(not os.path.exists(path), "退出清理：remove_state_file 删掉文件")

    print("=== 1b) 开关关闭立即收回发现文件")
    bridge._state_info.update({"owner": "ui"})
    os.environ.pop("WOA_HEADLESS", None)
    bridge.refresh_state_file({"developer_cli_control_enabled": True})
    check(os.path.exists(path), "开关打开时文件在")
    bridge.refresh_state_file({"developer_cli_control_enabled": False})
    check(not os.path.exists(path), "开关关闭后文件被收回")

    print("=== 2) live_state：pid 不在时陈旧文件不算活")
    os.environ["WOA_HEADLESS"] = "1"
    bridge._state_info.update({"owner": "headless"})
    bridge.refresh_state_file({})
    st = bridge.live_state()
    check(st is not None and st.get("pid") == os.getpid(), "当前进程 pid 视为活")
    bad = dict(st); bad["pid"] = 999999
    json.dump(bad, open(path, "w", encoding="utf-8"))
    check(bridge.live_state() is None, "已死 pid 的文件返回 None")
    bridge.remove_state_file()

    print("=== 3) 单实例锁：第二次拿不到")
    os.environ["WOA_DATA_DIR"] = tempfile.mkdtemp(prefix="woa_lock_")
    bridge._instance_id = 1
    check(bridge.acquire_instance_lock() is True, "第一把锁拿到")
    # 同一进程对同一文件再次 LK_NBLCK 会失败（锁按进程/文件句柄计）
    check(bridge.acquire_instance_lock() is False, "第二次拿锁失败")

    print("=== 4) 响应路由：命令连接只收到自己的响应，stdout 照旧")
    seen = []

    class Peer:
        def add(self, frame):
            seen.append(frame)
            self._got.set()

        def __init__(self):
            self._got = threading.Event()

    got_peer = []
    orig_respond = bridge._respond

    def fake_reply(msg):
        got_peer.append(msg)

    check(bridge.METHODS.get("bridge.shutdown") is not None, "METHODS 注册了 bridge.shutdown")
    bridge._shutdown.clear()
    r = bridge.m_bridge_shutdown({})
    check(r.get("shutting_down") is True and bridge._shutdown.is_set(), "无头桥 shutdown 置位")
    bridge._shutdown.clear()
    # 带界面的桥不接受远程关闭（否则前端眼前消失）
    os.environ.pop("WOA_HEADLESS", None)
    r2 = bridge.m_bridge_shutdown({})
    check(r2.get("code") == "UI_OWNED" and not bridge._shutdown.is_set(),
          "带界面的桥拒绝 shutdown（UI_OWNED）")
    os.environ["WOA_HEADLESS"] = "1"

    # 用 dispatch(reply=...) 调 hello（无引擎依赖）
    out_seen = []
    bridge.sink = DummySink()
    bridge.dispatch({"jsonrpc": "2.0", "id": 7, "method": "hello", "params": {}},
                    reply=fake_reply)
    check(got_peer and got_peer[0].get("id") == 7 and "result" in got_peer[0],
          "dispatch 把响应同帧回给 reply")
    check(bridge.sink.sent and bridge.sink.sent[-1]["id"] == 7,
          "stdout 那份响应没有少")

    print("=== 5) config.apply 分类：developer_cli_control_enabled → applied")
    bridge._bot = None
    r = bridge.m_config_apply({"changes": {"developer_cli_control_enabled": True}})
    check(r.get("running") is False and "developer_cli_control_enabled" in r.get("deferred", []),
          "未运行时 deferred 含该键")

    class FakeBot:
        running = True

    bridge._bot = FakeBot()
    old_apply_one = bridge.glue.apply_one
    bridge.glue.apply_one = lambda bot, key, cfg: "unknown_key"
    try:
        r2 = bridge.m_config_apply({"changes": {"developer_cli_control_enabled": True}})
    finally:
        bridge.glue.apply_one = old_apply_one
    check(r2.get("running") is True
          and "developer_cli_control_enabled" in r2.get("applied", [])
          and "developer_cli_control_enabled" not in r2.get("unknown_key", []),
          "运行中归 applied，不落进 unknown_key（实得 %r）" % (r2,))
finally:
    bridge.sink = old_sink
    bridge._shutdown.clear()
    bridge._bot = None
    os.environ.pop("WOA_HEADLESS", None)

print("\n%s" % ("全部通过" if not fails else "失败 %d 项:\n - %s"
                % (len(fails), "\n - ".join(fails))))
sys.exit(1 if fails else 0)

"""Better_WOA 命令行遥控工具：不开界面也能启停挂机、改配置、看状态。

它不发明新能力，只是把桥已有的 JSON-RPC（docs/PROTOCOL.md）接到命令行上：
  · 自己拉一个**无头桥**（WOA_HEADLESS=1，日志落盘），命令走 127.0.0.1 的一次性 token socket；
  · 发现文件（%APPDATA%\\Better_WOA\\bridge_state_<实例>.json）由桥写，CLI 读它决定
    「接管已有实例」还是「自己起一个」——只有无头桥或开发者开关打开时文件里才有端口/token；
  · 同实例并发用桥侧的 bridge_<实例>.lock 挡住，第二个桥退出码 3，CLI 据此报「已有实例在跑」。

用法（都带 --instance N 选实例号，默认 1）：
  python tools/woa_cli.py status                 # 看桥和挂机运行态
  python tools/woa_cli.py start                  # 无头起一个桥并挂机（后台常驻）
  python tools/woa_cli.py boot                   # 只起桥，不启动挂机
  python tools/woa_cli.py stop                   # 停挂机（桥继续活着）
  python tools/woa_cli.py pause / resume
  python tools/woa_cli.py close                  # bridge.shutdown，整台桥有序退出
  python tools/woa_cli.py rpc <method> [json]    # 任意 RPC，透传结果
  python tools/woa_cli.py config get [key]
  python tools/woa_cli.py config set key=json    # 只改给定键（merge），运行中顺带 config.apply
  python tools/woa_cli.py log [--tail N]
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRIDGE = ROOT / "bridge" / "bridge.py"
DATA_DIR = Path(os.environ.get("WOA_DATA_DIR") or (
    Path(os.environ["APPDATA"]) / "Better_WOA" if os.environ.get("APPDATA") else None))

SLOW_TIMEOUTS = {
    "hello": 120.0,
    "device.connect": 120.0,
    "bot.start": 120.0,
    "device.scan": 60.0,
    "bridge.shutdown": 60.0,
}
DEFAULT_TIMEOUT = 25.0


def _die(msg: str, code: int = 1):
    print(f"错误：{msg}", file=sys.stderr)
    sys.exit(code)


def _say(msg: str = ""):
    print(msg, flush=True)


def _print_json(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2), flush=True)


# ---------------- 发现文件 ----------------

def state_path(instance: int) -> Path:
    return DATA_DIR / f"bridge_state_{instance}.json"


def lock_path(instance: int) -> Path:
    return DATA_DIR / f"bridge_{instance}.lock"


def read_state(instance: int):
    try:
        with open(state_path(instance), "r", encoding="utf-8") as f:
            st = json.load(f)
        return st if isinstance(st, dict) else None
    except Exception:
        return None


def pid_alive(pid) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if sys.platform.startswith("win"):
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.GetExitCodeProcess.restype = wintypes.BOOL
        STILL_ACTIVE = 259
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def live_state(instance: int):
    """还活着的桥的状态；进程不在返回 None（陈旧文件不算）。"""
    st = read_state(instance)
    return st if st and pid_alive(st.get("pid")) else None


def has_port(instance: int) -> bool:
    st = live_state(instance)
    return bool(st and isinstance(st.get("port"), int) and st.get("token"))


# ---------------- 客户端 ----------------

class BridgeClient:
    """已鉴权的命令连接。一条连接一个 id 计数器；响应按 id 认领。"""

    def __init__(self, port: int, token: str):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.settimeout(1.0)
        self.rfile = self.sock.makefile("rb")
        self.sock.sendall((token + "\n").encode())
        self._id = 0

    def close(self):
        for x in (self.rfile, self.sock):
            try:
                x.close()
            except OSError:
                pass

    def request(self, method: str, params=None, timeout=None) -> dict:
        self._id += 1
        rid = self._id
        req = {"jsonrpc": "2.0", "id": rid, "method": method,
               "params": params if params is not None else {}}
        self.sock.sendall((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
        budget = timeout if timeout is not None else SLOW_TIMEOUTS.get(method, DEFAULT_TIMEOUT)
        deadline = time.time() + budget
        while time.time() < deadline:
            line = self.rfile.readline()
            if not line:
                return {"error": "命令连接被对端关闭"}
            try:
                msg = json.loads(line)
            except Exception:
                continue
            if msg.get("id") == rid:
                if "error" in msg:
                    return {"error": msg["error"]}
                return msg.get("result", {})
            # 别的 id（迟到响应）不管
        return {"error": f"超时（{budget:.0f}s 无回包）：{method}"}


def connect_existing(instance: int) -> BridgeClient:
    st = live_state(instance)
    if not st:
        _die(f"实例 {instance} 没有在运行的桥（先跑 `woa_cli.py start` 或 `boot`）")
    if not st.get("port") or not st.get("token"):
        _die(f"实例 {instance} 的桥在跑（pid={st.get('pid')}, owner={st.get('owner')}），"
             "但没把命令端口/token 写到发现文件。如果它带界面，请到 设置→开发者选项→"
             "「允许命令行接管」打开；如果是无头桥，重跑 `woa_cli.py start`")
    try:
        return BridgeClient(int(st["port"]), str(st["token"]))
    except OSError as e:
        _die(f"连不上实例 {instance} 的命令通道（{e}）")


# ---------------- 无头桥进程 ----------------

def find_python() -> str:
    for cand in (os.environ.get("WOA_PYTHON"),
                 str(ROOT / ".venv" / "Scripts" / "python.exe"),
                 sys.executable):
        if cand and Path(cand).is_file():
            return cand
    return sys.executable


def _wait_ready(instance: int, proc, timeout: float = 180.0):
    """等桥把发现文件写出来（预热要 import numpy/cv2，冷启动 30 秒上下）。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = live_state(instance)
        if st and st.get("port") and st.get("token"):
            return st
        if proc is not None and proc.poll() is not None:
            return None
        time.sleep(0.5)
    return None


def spawn_headless(instance: int):
    """后台起一个无头桥，等 engine_ready（发现文件带端口）后返回其状态。"""
    if live_state(instance):
        return live_state(instance)
    log_dir = DATA_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log_file = log_dir / f"cli-{instance}-{stamp}.log"
    env = dict(os.environ,
               PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
               WOA_INSTANCE=str(instance),
               WOA_HEADLESS="1",
               WOA_LOG_FILE=str(log_file), WOA_LOG_RAW="1")
    py = find_python()
    flags = 0
    if sys.platform.startswith("win"):
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    detach = os.environ.get("WOA_CLI_ATTACH") != "1"
    proc = subprocess.Popen(
        [py, "-X", "utf8", str(BRIDGE)], cwd=str(ROOT), env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=flags if (detach and sys.platform.startswith("win")) else 0,
        start_new_session=detach and not sys.platform.startswith("win"))
    st = _wait_ready(instance, proc)
    if not st:
        rc = proc.poll()
        if rc == 3:
            _die(f"实例 {instance} 已有桥在跑（bridge 锁被占），但它没把端口写进发现文件")
        _die(f"无头桥 180s 内没就绪（退出码 {rc}），看日志 {log_file}")
    return st


# ---------------- 子命令 ----------------

def cmd_status(args) -> int:
    st = live_state(args.instance)
    if not st:
        old = read_state(args.instance)
        if old:
            _say(f"实例 {args.instance}：陈旧发现文件（pid={old.get('pid')} 已不在），无桥在跑")
        else:
            _say(f"实例 {args.instance}：没有桥在跑")
        return 0
    _say(f"桥 pid={st.get('pid')} owner={st.get('owner')} instance={args.instance} "
         f"cmd_port={st.get('port')} log={st.get('log')}")
    if not st.get("port"):
        _say("（未暴露命令端口：带界面的实例需在开发者选项打开「允许命令行接管」）")
        return 0
    c = BridgeClient(int(st["port"]), str(st["token"]))
    try:
        rs = c.request("runtime.status")
        rt = c.request("runtime.stats")
    finally:
        c.close()
    _say("运行态：" + json.dumps(rs, ensure_ascii=False))
    keep = {k: rt.get(k) for k in ("exists", "running", "paused", "runtime",
                                   "approach", "depart", "dry_run", "device", "tower")}
    _say("统计：" + json.dumps(keep, ensure_ascii=False))
    return 0


def _ensure_or_boot(args, start_bot: bool) -> int:
    st = live_state(args.instance)
    if st and st.get("port") and st.get("token"):
        _say(f"实例 {args.instance} 已有桥在跑（pid={st.get('pid')}, owner={st.get('owner')}），直接复用")
    elif st:
        _die(f"实例 {args.instance} 的桥在跑（pid={st.get('pid')}, owner={st.get('owner')}）"
             "但没有暴露命令端口；带界面的实例请先打开开发者选项「允许命令行接管」")
    else:
        st = spawn_headless(args.instance)
        _say(f"无头桥已就绪：pid={st.get('pid')} port={st.get('port')} log={st.get('log')}")
    if start_bot:
        c = BridgeClient(int(st["port"]), str(st["token"]))
        try:
            if args.serial:
                c.request("device.connect", {"serial": args.serial})
            r = c.request("bot.start", {"serial": args.serial} if args.serial else {})
        finally:
            c.close()
        _print_json(r)
        if r.get("error"):
            return 1
    return 0


def cmd_start(args) -> int:
    return _ensure_or_boot(args, start_bot=True)


def cmd_boot(args) -> int:
    return _ensure_or_boot(args, start_bot=False)


def cmd_stop(args) -> int:
    c = connect_existing(args.instance)
    try:
        r = c.request("bot.stop")
    finally:
        c.close()
    _print_json(r)
    return 0 if not r.get("error") else 1


def cmd_pause(args) -> int:
    c = connect_existing(args.instance)
    try:
        r = c.request("bot.pause", {"paused": True})
    finally:
        c.close()
    _print_json(r)
    return 0 if not r.get("error") else 1


def cmd_resume(args) -> int:
    c = connect_existing(args.instance)
    try:
        r = c.request("bot.pause", {"paused": False})
    finally:
        c.close()
    _print_json(r)
    return 0 if not r.get("error") else 1


def cmd_close(args) -> int:
    st = live_state(args.instance)
    if st and st.get("owner") != "headless":
        _die(f"实例 {args.instance} 由界面（owner={st.get('owner')}）持有，"
             "不接受命令行关闭；请在界面里关窗口")
    c = connect_existing(args.instance)
    try:
        r = c.request("bridge.shutdown")
    finally:
        c.close()
    _print_json(r)
    if r.get("error"):
        return 1
    pid = st.get("pid") if st else r.get("pid")
    for _ in range(40):
        if not pid_alive(pid):
            _say(f"实例 {args.instance} 的桥已退出")
            return 0
        time.sleep(0.25)
    _say(f"桥（pid={pid}）5 秒内未退出")
    return 1


def cmd_rpc(args) -> int:
    params = {}
    if args.json:
        try:
            params = json.loads(args.json)
        except Exception as e:
            _die(f"参数不是合法 JSON：{e}")
    c = connect_existing(args.instance)
    try:
        r = c.request(args.method, params)
    finally:
        c.close()
    _print_json(r)
    return 0 if not r.get("error") else 1


def cmd_config(args) -> int:
    c = connect_existing(args.instance)
    try:
        if args.action == "get":
            r = c.request("config.load", {})
            data = r.get("data") or {}
            if args.key:
                _say(f"{args.key} = " + json.dumps(data.get(args.key), ensure_ascii=False))
            else:
                _print_json(r)
            return 0 if not r.get("error") else 1
        if args.action == "set":
            changes = {}
            for pair in args.pairs:
                if "=" not in pair:
                    _die(f"要 key=json 形式，收到 {pair!r}")
                k, v = pair.split("=", 1)
                try:
                    changes[k] = json.loads(v)
                except Exception:
                    changes[k] = v
            r1 = c.request("config.save", {"data": changes, "merge": True})
            if r1.get("error"):
                _print_json(r1)
                return 1
            r2 = c.request("config.apply", {"changes": changes})
            _print_json({"save": r1, "apply": r2})
            return 0
    finally:
        c.close()
    _die(f"未知 config 动作 {args.action}")


def cmd_log(args) -> int:
    st = live_state(args.instance)
    if not st:
        _die(f"实例 {args.instance} 没有在运行的桥")
    log_file = st.get("log")
    if not log_file:
        _die("桥没记日志路径（带界面的实例由前端管理日志文件，看界面日志页或 logs 目录）")
    p = Path(log_file)
    if not p.is_file():
        _die(f"日志文件不存在：{p}")
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    n = args.tail if args.tail > 0 else len(lines)
    for line in lines[-n:]:
        _say(line)
    return 0


def build_parser():
    ap = argparse.ArgumentParser(description="Better_WOA 命令行遥控")
    ap.add_argument("--instance", type=int, default=1, help="实例号（默认 1）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name, fn in (("status", cmd_status), ("start", cmd_start),
                     ("boot", cmd_boot), ("stop", cmd_stop),
                     ("pause", cmd_pause), ("resume", cmd_resume),
                     ("close", cmd_close)):
        sp = sub.add_parser(name)
        sp.set_defaults(func=fn)
        if name in ("start", "boot"):
            sp.add_argument("--serial", help="设备序列号（start 时顺便 device.connect）")

    sp = sub.add_parser("rpc")
    sp.add_argument("method")
    sp.add_argument("json", nargs="?")
    sp.set_defaults(func=cmd_rpc)

    sp = sub.add_parser("config")
    sp.add_argument("action", choices=["get", "set"])
    sp.add_argument("key", nargs="?")
    sp.add_argument("pairs", nargs="*")
    sp.set_defaults(func=cmd_config)

    sp = sub.add_parser("log")
    sp.add_argument("--tail", type=int, default=50)
    sp.set_defaults(func=cmd_log)
    return ap


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    args = build_parser().parse_args(argv)
    if args.cmd == "config":
        # get 的 key 与 set 的 key=json 共用位：把位置参数整理成统一形状
        if args.action == "get":
            keys = ([args.key] if args.key else []) + list(args.pairs)
            args.key = keys[0] if keys else None
        else:
            pairs = ([args.key] if args.key else []) + list(args.pairs)
            args.pairs = pairs
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

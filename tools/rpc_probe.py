"""直接跟桥说一句话，把回包和引擎日志都打出来。

UI 侧点按钮出问题时，需要一个不经过 Flutter 的复现通道：这条命令跑一次
`device.scan` 只要几秒，而走 UI 要启动窗口、摆位置、真点击、截图。

用法：
  python tools/rpc_probe.py device.scan
  python tools/rpc_probe.py bot.start --wait 25
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PY = sys.executable
BRIDGE = os.path.join(ROOT, "bridge", "bridge.py")
CWD = ROOT


def main() -> int:
    # 方法可以逗号串联，全部跑在同一条桥上：分开跑等于每次都是新进程，
    # device.connect 的选择状态根本传不到 bot.start。
    methods = (sys.argv[1] if len(sys.argv) > 1 else "device.scan").split(",")
    params = {}
    wait = 0.0
    ui_pid = None
    stderr_sep = "--sep-stderr" in sys.argv
    use_w = "--pythonw" in sys.argv
    argv = sys.argv[2:]
    for i, a in enumerate(argv):
        if a == "--params" and i + 1 < len(argv):
            params = json.loads(argv[i + 1])
        if a == "--wait":
            wait = float(argv[i + 1])
        if a == "--ui-pid":
            ui_pid = argv[i + 1]

    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    exe = PY
    if use_w:
        # 完全照前端的起法：base 解释器 + __PYVENV_LAUNCHER__ 指回 venv
        exe = r"D:\Python\Python312\pythonw.exe"
        env["__PYVENV_LAUNCHER__"] = PY
    if ui_pid:
        # 复现 UI 侧的条件：只有带 WOA_UI_PID 时桥才会启动父进程看门狗。
        # "self" 用本探针自己的 pid —— Git Bash 的 $$ 不是 Windows PID，
        # 传那个会让看门狗以为父进程已经没了，当场自杀。
        env["WOA_UI_PID"] = str(os.getpid() if ui_pid == "self" else ui_pid)

    proc = subprocess.Popen([exe, "-X", "utf8", BRIDGE], cwd=CWD, env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE if stderr_sep else subprocess.STDOUT,
                            encoding="utf-8", errors="replace", bufsize=1)
    logs: list[str] = []
    replies: dict[str, str] = {}

    def pump_err() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            logs.append("[stderr] " + line.rstrip()[:200])

    def pump() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.rstrip()
            if not line:
                continue
            try:
                m = json.loads(line)
            except json.JSONDecodeError:
                logs.append(f"[raw] {line[:160]}")
                continue
            if m.get("method") == "log":
                logs.append(str(m["params"].get("text", ""))[:200])
            elif m.get("id") is not None:
                replies[str(m["id"])] = json.dumps(m.get("result", m.get("error")),
                                                   ensure_ascii=False)
            elif m.get("method"):
                logs.append(f"[notify] {m.get('method')} "
                            f"{json.dumps(m.get('params'), ensure_ascii=False)[:160]}")

    t = threading.Thread(target=pump, daemon=True)
    t.start()
    if stderr_sep:
        threading.Thread(target=pump_err, daemon=True).start()
    time.sleep(3.0)

    assert proc.stdin is not None
    for n, method in enumerate(methods, start=1):
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method,
                                     "params": params}) + "\n")
        proc.stdin.flush()
        time.sleep(wait or 6.0)

    print(f"=== 各方法回包 ===")
    for n, method in enumerate(methods, start=1):
        print(f"  [{method}] " + replies.get(str(n), "<无回包>"))
    print(f"=== 期间的引擎日志 ({len(logs)} 行) ===")
    for l in logs[:60]:
        print("  " + l)
    if len(logs) > 60:
        print(f"  ... 另有 {len(logs)-60} 行")

    print(f"=== 桥进程还活着吗: {proc.poll() is None}（退出码 {proc.poll()}）===")
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 99,
                                 "method": "bot.stop"}) + "\n")
    proc.stdin.flush()
    time.sleep(2)
    try:
        proc.stdin.close()
    except OSError:
        pass
    proc.wait(timeout=15)
    print(f"=== 桥退出码 {proc.returncode} ===")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

"""config.apply 的引擎侧真机验收：打到**正在运行的 bot** 上，看它自己的日志。

为什么不走界面点击：这台机器只有一个显示器（1536x864），而 eurotrucks2.exe 开着
1920x1080 的无边框全屏窗口，把我们测试窗口的每一个像素都盖住了。
safe_click 的守卫（WindowFromPoint 必须命中自己进程）因此对每次点击都 ABORT ——
这是守卫生效，不是功能失败。抬 Z 序实测压不过独占全屏
（RAISED ... topmost_bit=False 之后裸点仍然 hitpid=32524），而我不会去动用户的
游戏窗口，也不会给任何窗口加 -topmost。

所以这一轮验的是**引擎侧事实**，走的还是生产前端用的同一条通道：
127.0.0.1 的一次性 token 指令 socket（不是 stdin —— Dart 当父进程时 stdin 写端
会被关掉，见 docs/PROTOCOL.md）。前端侧的 wiring 与提示文案由
app/test/config_apply_flow_test.dart 用假引擎 socket 证。

验收项（对应你给的标准）：
 1) 运行中关自动续延 → 日志必须出现 `>>> [配置] 塔台自动续延: 已关闭`；
    并观察后续不再出现续延排程行；
 2) 档位 3 → 6 → 日志间隔数字从「每 30 分钟」变成「每 60 分钟」；
 3) needs_restart / unknown_key 的分类必须和 config.json 的落盘一致。

进程纪律：只收自己起的桥（Job Object 会连带回收它的子进程）。
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(os.environ.get("WOA_TMP_DIR", str(ROOT.parent / "tmp")))
PY = str(ROOT / ".venv/Scripts/python.exe")
BRIDGE = str(ROOT / "bridge/bridge.py")
LOG = TMP / ("ca_rpc_engine_%s.log" % time.strftime("%m%d_%H%M%S"))
CFG = Path(os.path.expandvars(r"%APPDATA%\Better_WOA\config.json"))
ADB = str(ROOT / "engine/adb_tools/adb.exe")
DEVICE = "127.0.0.1:16384"

OFF_LINE = ">>> [配置] 塔台自动续延: 已关闭"
ON_LINE = ">>> [配置] 塔台自动续延: 已开启"
INTERVAL_RE = re.compile(r"塔台自动续延: 每 (\d+) 分钟延长")
SCHED_PAT = re.compile(r"触发续延检查|延时续延到期|下一次续延排在|自动续延已启用")
MONITOR_PAT = re.compile(r"重新确认塔台状态|状态监控到期|自动延时未开启")


def log_end() -> int:
    return LOG.stat().st_size if LOG.exists() else 0


def log_lines(from_byte: int) -> tuple[list[str], int]:
    size = log_end()
    if size <= from_byte:
        return [], size
    with open(LOG, "rb") as f:
        f.seek(from_byte)
        data = f.read()
    return [l for l in data.decode("utf-8", "replace").splitlines()
            if l.strip()], from_byte + len(data)


def wait_log(pattern, timeout: float, frm: int):
    t0, cur = time.time(), frm
    while time.time() - t0 < timeout:
        lines, cur = log_lines(frm)
        hits = [l for l in lines
                if (pattern.search(l) if isinstance(pattern, re.Pattern)
                    else pattern in l)]
        if hits:
            return hits, cur, time.time() - t0
        time.sleep(1.0)
    return [], cur, time.time() - t0


def cfg(key, default=None):
    try:
        return json.loads(CFG.read_text(encoding="utf-8")).get(key, default)
    except Exception:
        return default


def cfg_all() -> dict:
    """整份配置，用来做 save 前的合并。

    config.json 是和用户的 Tk 程序**共用**的文件，而 config.save 是整体覆盖写。
    所以读不出、或读出个明显残缺的东西时必须硬停 —— 拿一份空 dict 去 save
    会把用户 56 个键的配置抹掉。
    """
    try:
        d = json.loads(CFG.read_text(encoding="utf-8"))
    except Exception as e:
        raise SystemExit(f"!! 读不到 {CFG}（{e}）—— 拒绝做覆盖写，验收终止")
    if not isinstance(d, dict) or len(d) < 20:
        raise SystemExit(f"!! config.json 只有 {len(d) if isinstance(d, dict) else -1} 个键，"
                         f"不像完整配置 —— 拒绝用它做覆盖写，验收终止")
    return d


def main() -> int:
    print(f"[0a] 本轮引擎日志 → {LOG}（每轮一个新文件名，不删旧的，事后能回看）")

    p = subprocess.run([ADB, "devices"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if DEVICE not in (p.stdout or ""):
        print(f"!! {DEVICE} 不在线，真机验收做不了。adb devices:\n{p.stdout}")
        return 1

    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
               WOA_LOG_FILE=str(LOG), WOA_UI_PID=str(os.getpid()))
    proc = subprocess.Popen([PY, "-X", "utf8", BRIDGE], cwd=str(ROOT), env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, encoding="utf-8",
                            errors="replace", bufsize=1)
    print(f"[0] 桥 pid={proc.pid}（WOA_UI_PID=本探针 {os.getpid()}）", flush=True)

    replies: dict[str, dict] = {}
    raw_out: list[str] = []
    ready: dict = {}

    def pump():
        for line in proc.stdout:
            line = line.rstrip()
            if not line:
                continue
            raw_out.append(line)
            try:
                m = json.loads(line)
            except json.JSONDecodeError:
                continue
            if m.get("id") is not None:
                replies[str(m["id"])] = m.get("result") or m.get("error") or {}
            # sink.notify("engine_ready", {...}) —— method 就是事件名，不是 "notify"
            if m.get("method") == "engine_ready":
                ready.update(m.get("params") or {})

    threading.Thread(target=pump, daemon=True).start()

    # 等 engine_ready（预热 import 实测 ~32s；判"卡死"之前先承认它只是慢）
    t0 = time.time()
    while time.time() - t0 < 120 and not ready:
        time.sleep(0.5)
    if not ready:
        print(f"!! 等 120s 没等到 engine_ready。stdout 尾部:\n"
              + "\n".join(raw_out[-15:]))
        proc.terminate()
        return 1
    port, token = ready.get("cmd_port"), ready.get("cmd_token")
    print(f"[1] engine_ready 用时 {time.time() - t0:.1f}s；"
          f"指令通道 127.0.0.1:{port}（token {str(token)[:8]}…）", flush=True)

    s = socket.create_connection(("127.0.0.1", port), timeout=10)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.sendall((token + "\n").encode())
    n = [0]

    def rpc(method, params=None, timeout=130.0):
        n[0] += 1
        rid = str(n[0])
        s.sendall((json.dumps({"jsonrpc": "2.0", "id": rid, "method": method,
                               "params": params or {}}, ensure_ascii=False) + "\n").encode())
        t = time.time()
        while time.time() - t < timeout:
            if rid in replies:
                return replies[rid]
            if proc.poll() is not None:
                return {"error": f"桥已退出 code={proc.returncode}"}
            time.sleep(0.3)
        return {"error": f"TIMEOUT {method} after {timeout}s"}

    verdict: dict[str, bool] = {}

    print(f"[2] device.connect → {json.dumps(rpc('device.connect', {'serial': DEVICE}), ensure_ascii=False)[:200]}")
    marker = log_end()
    r = rpc("bot.start")
    print(f"[3] bot.start → {json.dumps(r, ensure_ascii=False)[:220]}")
    lines, _ = log_lines(marker)
    print(f"    start 期间新增 {len(lines)} 行；配置灌入证据 "
          f"{len([l for l in lines if '[配置]' in l])} 行")

    print("[4] 等主循环/塔台状态可读（最多 240s）")
    hits, cur, dt = wait_log(re.compile(r"塔台|主界面|开始主循环"), 240, marker)
    print(f"    {dt:.1f}s 命中 {len(hits)} 行: {[h[:60] for h in hits[:3]]}")

    print(f"[5] 基线（只是情报，不做判据）：开着续延时的排程行为")
    base, cur, dt = wait_log(SCHED_PAT, 90, cur)
    st0 = rpc("runtime.status")
    print(f"    {dt:.1f}s 命中 {len(base)} 行: {[h[:70] for h in base[:2]] or '无'}")
    print(f"    runtime.status={json.dumps(st0, ensure_ascii=False)[:160]}")
    if not base:
        # 挂机时 bot 可能因为"前台不是游戏"自动暂停（引擎自己会打 ⏸️ [前台检测]），
        # 那种情况下本来就没有排程行 —— 拿"关掉后 0 条"当证据是假阳性。
        # 所以关掉到底有没有生效，用下面那个判别式：改档位时会不会重新排程。
        print("    基线为空（多半 bot 处于自动暂停）；不据此判定，改走"
              "『开着改档位→重新排程 / 关掉改档位→不再排程』的成对判别")

    # 主判别用「下一次续延排在 N 分钟后」这一行：它是 set_auto_delay_units 在
    # `if self.enable_auto_delay and not self._tower_disabled` 条件里打的
    # （main_adb.py:1716-1717）。于是这一步不依赖游戏进主界面：
    #   开着改档位 → 该行必须出现，且数字是新档位 ×10；
    #   关掉改档位 → 该行必须不出现（数字仍然变，说明只改了存储值、没在排程）。
    # 上一版拿"关掉以后 0 条排程行"当证据是假的：那一轮 bot 是 paused，
    # 开着的时候也是 0 条，基线本来就是空的。
    def apply_and_capture(changes: dict, tag: str):
        """先发 config.save（前端就是这么干的），再 config.apply，取日志增量。"""
        m0 = log_end()
        whole = dict(cfg_all())
        whole.update(changes)
        rp = rpc("config.save", {"instance": 1, "data": whole})
        rp2 = rpc("config.apply", {"changes": changes})
        time.sleep(2.0)
        lines, _c = log_lines(m0)
        print(f"[{tag}] save→{json.dumps(rp, ensure_ascii=False)[:90]} "
              f"apply→{json.dumps(rp2, ensure_ascii=False)[:200]}")
        return rp2, lines

    # ── 判别 1：开着改档位，排程行跟着重算 ──────────
    r, lines = apply_and_capture({"auto_delay_units": 6}, "6a")
    iv = [INTERVAL_RE.search(l).group(1) for l in lines if INTERVAL_RE.search(l)]
    sched6 = [l for l in lines if "下一次续延排在 60 分钟后" in l]
    verdict["sched_recomputed_when_on"] = bool(sched6) and "60" in iv
    print(f"     间隔数字 {iv}；『下一次续延排在 60 分钟后』出现 {len(sched6)} 次 "
          f"{sched6[:1]}")

    # ── 判别 2：关掉以后再改档位，不再排程（值仍然写进去了）───
    r, lines = apply_and_capture({"auto_delay_enabled": False}, "6b")
    off = [l for l in lines if OFF_LINE in l]
    verdict["1_off_log"] = bool(off)
    print(f"     『已关闭』: {off or '✗ 没有'}")
    verdict["1_cfg_false"] = cfg("auto_delay_enabled") is False
    print(f"     config.json auto_delay_enabled = {cfg('auto_delay_enabled')}")

    r, lines = apply_and_capture({"auto_delay_units": 9}, "6c")
    iv9 = [INTERVAL_RE.search(l).group(1) for l in lines if INTERVAL_RE.search(l)]
    sched9 = [l for l in lines if "下一次续延排在" in l]
    verdict["no_sched_when_off"] = ("90" in iv9) and not sched9
    print(f"     间隔数字 {iv9}（期望 90）；『下一次续延排在』出现 {len(sched9)} 次（期望 0）"
          f" {sched9[:1]}")
    verdict["3_cfg_units9"] = cfg("auto_delay_units") == 9
    print(f"     config.json auto_delay_units = {cfg('auto_delay_units')}（期望 9）")

    # ── 判别 3：重新打开后排程恢复 ──────────────────
    r, lines = apply_and_capture({"auto_delay_enabled": True}, "6d")
    on = [l for l in lines if ON_LINE in l]
    verdict["2_on_again"] = bool(on)
    print(f"     『已开启』: {on or '✗ 没有'}")
    r, lines = apply_and_capture({"auto_delay_units": 3}, "6e")
    sched3 = [l for l in lines if "下一次续延排在 30 分钟后" in l]
    verdict["sched_resumes"] = bool(sched3)
    print(f"     排程恢复: {sched3[:1] or '✗ 没有'}")

    # ── 验收 3：needs_restart / unknown_key 与落盘一致 ──
    # 前端顺序是"先 config.save 再 config.apply"，这里必须照做，否则
    # config.json 当然没变 —— 上一版把探针自己的这一步漏掉，误报成三条 FAIL。
    new_adb = "E:\\Better_WOA\\Better_WOA\\engine\\adb_tools\\adb.exe"
    old_adb = cfg("adb_path", "")
    r, _lines = apply_and_capture({"adb_path": new_adb}, "10")
    nr = r.get("needs_restart") or {}
    verdict["4_adb_needs_restart"] = "adb_path" in nr
    persisted = cfg("adb_path")
    verdict["4_adb_persisted"] = persisted in (new_adb, new_adb.replace("\\", "/"))
    print(f"    needs_restart 理由: {nr.get('adb_path')}")
    print(f"    config.json adb_path = {persisted!r}（期望 {new_adb!r}）")
    # 还原，别把用户的环境留在改坏的状态
    apply_and_capture({"adb_path": old_adb}, "10r")
    print(f"    已还原 adb_path → {cfg('adb_path')!r}")

    old_theme = cfg("theme_mode", "system")
    r, _lines = apply_and_capture({"theme_mode": "dark"}, "11")
    verdict["5_theme_unknown"] = "theme_mode" in (r.get("unknown_key") or [])
    print(f"    unknown_key={r.get('unknown_key')}；原来 theme_mode={old_theme!r}")
    apply_and_capture({"theme_mode": old_theme}, "11r")
    print(f"    已还原 theme_mode → {cfg('theme_mode')!r}")

    r = rpc("runtime.status")
    print(f"[12] runtime.status → {json.dumps(r, ensure_ascii=False)[:200]}")

    print(f"[13] bot.stop → {json.dumps(rpc('bot.stop'), ensure_ascii=False)[:160]}")
    time.sleep(6)
    try:
        s.close()
    except OSError:
        pass
    proc.terminate()
    for _ in range(30):
        if proc.poll() is not None:
            break
        time.sleep(1)
    print(f"[14] 桥退出码 {proc.returncode}")

    print("\n=== 验收结论 ===")
    for k, v in verdict.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    bad = [k for k, v in verdict.items() if not v]
    print(f"未通过 {len(bad)} 项: {bad or '无'}")
    return 0 if not bad else 3


if __name__ == "__main__":
    # line_buffering：重定向到文件时默认是块缓冲，上一轮跑到一半想看进度却
    # 一个字都看不到，只能等进程退出。验收器自己也必须可观测。
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    sys.exit(main())

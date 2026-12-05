"""量一件事：不同截图方案的单帧耗时，换算成离场扫描窗口内"能看几眼"。

为什么这个数决定 B 项的定性。handle_takeoff_task（main_adb.py:4016）里
    scan_timeout = 1.5 if sm in ('nemu_ipc','uiautomator2') else 5.0
窗口长度是按方案给的，但**能不能撞上那个一闪即逝的动作按钮，取决于帧数而不是秒数**。
通宵日志里 03:51:31 发生过 `截图方案已切换: uiautomator2 -> adb`，所以整夜都在用
adb 这条路 —— 名义上窗口最长（5.0s），实际上每帧 0.4 秒，看得到的次数最少。
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))
DEV = "127.0.0.1:16384"

from adb_controller import AdbController  # noqa: E402


def bench(method, n=6):
    adb = None
    try:
        adb = AdbController(target_device=DEV, control_method="adb",
                            screenshot_method=method)
        adb.set_mumu_path(r"E:\Program Files\Netease\MuMuPlayer-12.0")
        times = []
        ok = 0
        for _ in range(n):
            t0 = time.time()
            img = adb.get_screenshot()
            dt = (time.time() - t0) * 1000.0
            if img is None:
                continue
            ok += 1
            times.append(dt)
        eff = getattr(adb, "screenshot_method", method)
        if not times:
            return {"method": method, "effective": eff, "ok": 0}
        avg = sum(times) / len(times)
        window = 1.5 if eff in ("nemu_ipc", "uiautomator2") else 5.0
        return {"method": method, "effective": eff, "ok": ok, "n": n,
                "avg_ms": round(avg, 1), "min_ms": round(min(times), 1),
                "max_ms": round(max(times), 1),
                "window_s": window, "looks": round(window * 1000.0 / avg, 1)}
    except Exception as e:
        return {"method": method, "error": "%s: %s" % (type(e).__name__, str(e)[:120])}
    finally:
        try:
            if adb is not None:
                adb.close()
        except Exception:
            pass


print("=== 单帧耗时与扫描窗口内的可见次数 ===")
for m in ("adb", "nemu_ipc", "uiautomator2", "droidcast_raw"):
    r = bench(m)
    if "error" in r:
        print("  %-14s 起不来：%s" % (r["method"], r["error"]))
    elif not r.get("ok"):
        print("  %-14s 取到 0 帧（方案不可用）→ 实际生效 %s"
              % (r["method"], r.get("effective")))
    else:
        print("  %-14s 生效=%-13s %5.1f ms/帧 [%5.1f..%5.1f]  窗口 %4.1fs → 能看 %4.1f 眼"
              % (r["method"], r["effective"], r["avg_ms"], r["min_ms"], r["max_ms"],
                 r["window_s"], r["looks"]))

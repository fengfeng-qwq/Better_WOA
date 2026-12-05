"""无头测桥：喂 JSON-RPC 请求，校验响应、日志混流完整性、Job Object 自赋值。

不依赖 Flutter。用系统 Python 即可（hello/config.* 不碰 numpy/cv2/adb）。
"""
import json
import os
import subprocess
import sys
import time

BRIDGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bridge.py")
PY = sys.executable


def main():
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "hello", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "config.load", "params": {"instance": 1}},
        {"jsonrpc": "2.0", "id": 3, "method": "config.save",
         "params": {"instance": 9, "data": {"theme_mode": "system", "ui_seed": "0xFF3F51B5",
                                            "probe": "中文 + \"引号\" + \\\\ 反斜杠"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "config.load", "params": {"instance": 9}},
        {"jsonrpc": "2.0", "id": 5, "method": "no.such.method", "params": {}},
        # 没在跑的时候 config.apply 要说"这批先记下"，而不是假装应用了
        {"jsonrpc": "2.0", "id": 6, "method": "config.apply",
         "params": {"changes": {"auto_delay_enabled": False, "adb_path": "x"}}},
        # 空 changes 必须被拒
        {"jsonrpc": "2.0", "id": 7, "method": "config.apply", "params": {"changes": {}}},
    ]
    p = subprocess.Popen([PY, "-X", "utf8", BRIDGE],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8",
                         env={**os.environ, "PYTHONIOENCODING": "utf-8",
                              "WOA_INSTANCE": "1"})
    assert p.stdin is not None and p.stdout is not None
    t0 = time.perf_counter()
    for r in reqs:
        p.stdin.write(json.dumps(r, ensure_ascii=False) + "\n")
        p.stdin.flush()
        time.sleep(0.12)
    time.sleep(0.8)
    p.stdin.close()
    out, err = p.communicate(timeout=15)
    el = time.perf_counter() - t0

    frames, bad = [], []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            frames.append(json.loads(line))
        except Exception:
            bad.append(line[:160])

    by_id = {f["id"]: f for f in frames if "id" in f}
    notes = [f for f in frames if "method" in f]
    print("耗时 %.2fs  帧=%d  非JSON行=%d  退出码=%s" % (el, len(frames), len(bad), p.returncode))
    for b in bad[:5]:
        print("   BAD:", b)
    if err.strip():
        print("--- stderr（前 5 行）---")
        for l in err.splitlines()[:5]:
            print("   ", l[:150])

    print("\n=== 通知 ===")
    for n in notes:
        pr = n.get("params", {})
        if n["method"] == "engine_ready":
            print("  engine_ready proto=%s pid=%s job_object=%s config_exists=%s" % (
                pr.get("proto"), pr.get("pid"), pr.get("job_object"), pr.get("config_exists")))
        elif n["method"] == "engine_died":
            print("  engine_died reason=%s" % pr.get("reason"))
        else:
            print("  %s %s" % (n["method"], str(pr)[:110]))

    print("\n=== 响应 ===")
    for rid in sorted(by_id):
        f = by_id[rid]
        if "error" in f:
            print("  id=%d ERROR %s" % (rid, str(f["error"])[:130]))
        else:
            r = f["result"]
            keep = {k: v for k, v in r.items() if k in
                    ("proto", "python", "job_object", "instance", "exists", "keys",
                     "path", "error", "hint")}
            print("  id=%d result %s" % (rid, json.dumps(keep, ensure_ascii=False)[:220]))
            if rid == 5:
                print("        (这条应该是 unknown method 的 error)")
    # 回读校验：config.save 的中文/引号/反斜杠必须原样回来
    r4 = by_id.get(4, {}).get("result", {})
    # 必须与 reqs 里那条用完全相同的字面量，否则比的是两个不同字符串
    want = {"theme_mode": "system", "ui_seed": "0xFF3F51B5",
            "probe": "中文 + \"引号\" + \\\\ 反斜杠"}
    got = r4.get("data", {})
    ok = all(got.get(k) == v for k, v in want.items())
    # config.apply：没在跑时应 deferred + running=False；空 changes 应被拒
    r6 = by_id.get(6, {}).get("result", {})
    r7 = by_id.get(7, {})
    ok_apply = (r6.get("running") is False
                and sorted(r6.get("deferred", [])) == ["adb_path", "auto_delay_enabled"])
    ok_reject = isinstance(r7.get("result", {}).get("error"), str)
    print("\n=== 往返一致性 ===")
    print("  config.save/load 回读 %s  probe=%r" % ("OK" if ok else "FAIL", got.get("probe")))
    print("  config.apply 未运行时 deferred=%r running=%r  %s"
          % (r6.get("deferred"), r6.get("running"), "OK" if ok_apply else "FAIL"))
    print("  config.apply 空 changes 被拒  %s" % ("OK" if ok_reject else "FAIL"))
    print("  协议帧完整率 %d/%d  非 JSON 行 %d" % (len(frames), len(frames) + len(bad), len(bad)))
    return 0 if (not bad and ok and ok_apply and ok_reject) else 1


if __name__ == "__main__":
    sys.exit(main())

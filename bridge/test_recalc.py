# -*- coding: utf-8 -*-
"""复算器本身的验收 —— 用 14 小时实测的簇形状造一份合成 manifest。

这里钉的是"曲线算得对"，不是"0.93 就是最优"：真数据要等 WOA_SAMPLE=1 跑一阵才有。
合成数据照抄实测形状：串扰簇 544@0.888 + 15@0.897 + 2@0.902，真值簇 1@0.943 + 2@0.949。

跑法：python bridge/test_recalc.py
"""
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from core import paths  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "recalc", os.path.join(ROOT, "tools", "recalc_threshold.py"))
recalc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recalc)

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def make_events():
    ev = []
    n = 0

    def add(score, verdict, label, downstream=None):
        nonlocal n
        n += 1
        ev.append({"event_id": "e%03d" % n, "kind": "landing_match", "score": score,
                   "verdict": verdict, "crop": "landing_%.3f_x.png" % score,
                   "downstream": downstream, "_label": label})

    for _ in range(544):
        add(0.888, "miss", "stand")
    for _ in range(15):
        add(0.897, "miss", "award")
    for _ in range(2):
        add(0.902, "miss", "award")
    add(0.943, "hit", "landing", "reappeared")
    for _ in range(2):
        add(0.949, "hit", "landing")
    for _ in range(96):
        add(0.982, "hit", "landing")
    return ev


def write_manifest(events, path, unlabeled=0):
    with open(path, "w", encoding="utf-8") as f:
        for e in events:
            rec = {k: v for k, v in e.items() if not k.startswith("_")}
            rec.pop("downstream", None)      # 引擎里下游是另起一行写的
            f.write(json.dumps(rec) + "\n")
        # 弱标签是独立记录，靠 event_id 并回事件 —— 照这个形状造
        f.write(json.dumps({"event_id": "e562", "kind": "label",
                            "downstream": "reappeared"}) + "\n")
        # 三条"仅判定行"：真机上带外命中就是这种，没有图、不能拿去标注
        for i in range(unlabeled):
            f.write(json.dumps({"event_id": "u%02d" % i, "kind": "landing_match",
                                "score": 0.997, "verdict": "hit", "crop": None,
                                "reason": "hit_only", "tag": "C"}) + "\n")
    return path


d = tempfile.mkdtemp(prefix="woa_recalc_", dir=paths.tmp_dir())
events = make_events()
mpath = write_manifest(events, os.path.join(d, "manifest.jsonl"), unlabeled=3)

print("--- 读入与弱标签 join")
loaded, labels = recalc.load(mpath)
check(len(loaded) == len(events) + 3, "读到 %d 条（含 3 条未标注）" % len(loaded))
hit = [e for e in loaded if e["event_id"] == "e562"]
check(bool(hit) and hit[0]["downstream"] == "reappeared",
      "label 记录按 event_id 并回事件：%r" % (hit[0]["downstream"] if hit else None,))

print("--- 两条已知边界要能被复现")
truth = {e["event_id"]: e["_label"] for e in events if e["_label"]}
neg = [e["score"] for e in loaded if truth.get(e["event_id"]) in ("stand", "award")]
pos = [e["score"] for e in loaded if truth.get(e["event_id"]) == "landing"]
check(abs(max(neg) - recalc.KNOWN_IMPOSTOR_TOP) < 1e-9,
      "假阳性上沿 %.3f" % max(neg))
check(abs(min(pos) - recalc.KNOWN_TRUE_BOTTOM) < 1e-9,
      "真值下沿 %.3f" % min(pos))

print("--- 曲线")
labeled = [e for e in loaded if e["event_id"] in truth]
rows, npos, nneg, lo, hi = recalc.sweep(labeled, truth)
check(npos == 99 and nneg == 561, "正 %d / 负 %d（未标注的 3 条没混进来）" % (npos, nneg))
at = {r[0]: r for r in rows}
check(abs(lo - 0.88) < 1e-9, "扫描区间下沿向下取整 = %.2f（把 0.888 那簇包进来）" % lo)
check(at[rows[0][0]][2] == 561, "最低档 %.2f 时假点 = 全部负样本 %d"
      % (rows[0][0], at[rows[0][0]][2]))
check(at[0.93][2] == 0 and abs(at[0.93][5] - 1.0) < 1e-9,
      "阈值 0.93：假点 0、召回 100%%")
check(at[0.95][5] < 1.0, "阈值 0.95 开始丢真值（召回 %.1f%%）" % (100 * at[0.95][5]))
wide, _, _, wlo, whi = recalc.sweep(labeled, truth, lo=0.70, hi=0.99)
check(wlo == 0.70 and whi == 0.99 and len(wide) == 30,
      "--lo/--hi 覆盖生效：%d 档 %.2f~%.2f" % (len(wide), wlo, whi))
recs = [r[5] for r in rows]
check(all(recs[i] >= recs[i + 1] for i in range(len(recs) - 1)), "召回随阈值单调不增")
fps = [r[2] for r in rows]
check(all(fps[i] >= fps[i + 1] for i in range(len(fps) - 1)), "假点随阈值单调不减")
check(hi >= 0.99 - 1e-9, "上沿向上取整 %.2f，覆盖到真值主峰 0.982" % hi)

print("--- 导出待标注清单")
csv_path = os.path.join(d, "labels.csv")
with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
    import csv as _csv
    w = _csv.writer(f)
    w.writerow(["event_id", "crop", "score", "verdict", "label"])
    for e in events:
        w.writerow([e["event_id"], e["crop"], "%.4f" % e["score"], e["verdict"], e["_label"]])
t2 = recalc.read_labels(csv_path)
check(len(t2) == len(events) and t2["e001"] == "stand",
      "标签回读 %d 条，第一条=%s" % (len(t2), t2["e001"]))

print("--- 端到端跑一遍 CLI：无裁片的行不许进导出清单")
import subprocess
out = subprocess.run(
    [sys.executable, os.path.join(ROOT, "tools", "recalc_threshold.py"),
     "--manifest", mpath, "--export", os.path.join(d, "export.csv")],
    capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace")
check(out.returncode == 0, "CLI 退出码 %d" % out.returncode)
check("可标注（有裁片）=%d" % len(events) in out.stdout,
      "报告里区分了可标注与仅判定行：%s"
      % [l for l in out.stdout.splitlines() if "可标注" in l])
exp = os.path.join(d, "export.csv")
rows = [l for l in open(exp, encoding="utf-8-sig").read().splitlines() if l.strip()]
check(len(rows) - 1 == len(events),
      "导出 %d 行数据（=有裁片的事件数 %d，3 条仅判定行没进来）" % (len(rows) - 1, len(events)))
check(all(",x.png" not in r and ",," not in r.split("\n")[0] for r in rows[1:]),
      "导出行都带裁片文件名")

print("--- 真存在的裁片：字节相同的只导一行（老记录没 hash 字段，靠文件 md5 兜底）")
os.environ["WOA_SAMPLE_DIR"] = d
kinds = os.path.join(d, "20261011", "landing_match")
os.makedirs(kinds, exist_ok=True)
# 前 3 张内容完全一样，第 4 张不同
for i, payload in enumerate([b"SAME"] * 3 + [b"DIFF"]):
    with open(os.path.join(kinds, "c%d.png" % i), "wb") as f:
        f.write(payload)
dup_manifest = os.path.join(d, "dup_manifest.jsonl")
with open(dup_manifest, "w", encoding="utf-8") as f:
    for i in range(4):
        f.write(json.dumps({"event_id": "c%d" % i, "kind": "landing_match",
                            "score": 0.90, "verdict": "miss",
                            "crop": "c%d.png" % i, "ts": 1791600000 + i}) + "\n")
out2 = subprocess.run(
    [sys.executable, os.path.join(ROOT, "tools", "recalc_threshold.py"),
     "--manifest", dup_manifest, "--export", os.path.join(d, "dup.csv")],
    capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace")
dup_rows = [l for l in open(os.path.join(d, "dup.csv"), encoding="utf-8-sig")
            .read().splitlines() if l.strip()]
check(out2.returncode == 0 and len(dup_rows) - 1 == 2,
      "4 条记录里字节相同的 3 张只留 1 行 -> 导出 %d 行（%s）"
      % (len(dup_rows) - 1, [l for l in out2.stdout.splitlines() if "已导出" in l]))
del os.environ["WOA_SAMPLE_DIR"]

import shutil
shutil.rmtree(d, ignore_errors=True)
print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)

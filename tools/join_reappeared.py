# -*- coding: utf-8 -*-
"""把 reappeared 弱标签和日志里那段时间对上，看"点了没落地"到底是什么原因。

只读分析：读 manifest + 引擎日志，不碰引擎、不碰设备。

为什么要它：reappeared 在两个分数带上都是 43%（真值簇 175/400、灰区 3/7），
说明它跟阈值无关，是流程层面的现象。但"同一架又回来"有好几种成因，处置完全不同：
跑道被占用（正常等待）、塔台接管（不用我们管）、又点了一次（点击没生效）、
什么都没说（最可疑）。分不开就没法决定要不要修、修哪一条。

用法：python tools/join_reappeared.py [--manifest 路径] [--log 路径]
"""
import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime

DEF_MANIFEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "woa_samples", "manifest.jsonl")
DEF_LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "tmp", "sample_1011.log")
TS = re.compile(r"^(\d\d-\d\d \d\d:\d\d:\d\d) ?(.*)$")

# 按优先级归类：一条 reappeared 只算进第一个命中的成因
CAUSES = (
    ("跑道被占用（禁止降落）", "跑道被占用"),
    ("塔台接管（窗口自己关了）", "窗口已关闭，判定为塔台接管"),
    ("又点了一次降落（上一次没生效）", "点击降落"),
    ("进场超时（没等到降落按钮）", "进场超时"),
    ("期间在忙别的任务（分配机位/地勤）", "分配机位 @"),
)


def load_log(path):
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = TS.match(line.rstrip("\n"))
            if not m:
                continue
            try:
                t = datetime.strptime("2026-" + m.group(1), "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            out.append((t.timestamp(), m.group(2).strip()))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=DEF_MANIFEST)
    ap.add_argument("--log", default=DEF_LOG)
    args = ap.parse_args()

    if not os.path.exists(args.manifest):
        print("找不到 manifest：%s" % args.manifest)
        return 1
    events, labels = {}, []
    with open(args.manifest, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("kind") == "landing_match":
                events[r["event_id"]] = r
            elif r.get("kind") == "label":
                labels.append(r)
    log = load_log(args.log)
    print("事件 %d 条，label %d 条，日志 %d 行（%s）"
          % (len(events), len(labels), len(log), os.path.basename(args.log)))
    if not labels:
        print("还没有 reappeared 可分析。")
        return 0
    if not log:
        print("日志读不到，无法归因。")
        return 1

    # 日志年份未知（只有 MM-DD），用 label 的 ts 年份去对齐：把 MM-DD 补成同一年
    yr = datetime.fromtimestamp(labels[0]["ts"]).year
    log2 = []
    for t, txt in log:
        d = datetime.fromtimestamp(t)
        log2.append((d.replace(year=yr).timestamp(), txt))
    log2.sort()

    causes = Counter()
    silent_windows = 0
    noise = Counter()
    for lb in labels:
        ev = events.get(lb["event_id"])
        gap = lb.get("gap_s")
        if ev is None or not gap:
            causes["缺 gap/事件，无法归因"] += 1
            continue
        lo, hi = lb["ts"] - gap, lb["ts"]
        mid = [txt for t, txt in log2 if lo <= t <= hi]
        name = None
        for label, needle in CAUSES:
            if any(needle in x for x in mid):
                name = label
                break
        if name is None:
            # 分两种：窗口里真的什么都没有 vs 有日志但不含已知里程碑。
            # 后者不能叫"静默"——那是我们的成因表不全，不是引擎没动。
            if mid:
                name = "有日志但无已知里程碑（成因表不全）"
                for x in mid:
                    noise[x[:26]] += 1
            else:
                name = "窗口内零日志（真·静默）"
                silent_windows += 1
        causes[name] += 1

    n = len(labels)
    print("\n=== reappeared 归因（共 %d 例）" % n)
    for k, v in causes.most_common():
        print("  %5.1f%%  %4d  %s" % (100.0 * v / n, v, k))
    if noise:
        print("\n=== 「有日志但无里程碑」窗口里最常出现的前 8 行（用来补成因表）")
        for k, v in noise.most_common(8):
            print("  %4d  %s" % (v, k))
    by_tag = Counter((lb.get("tag") or (events.get(lb["event_id"]) or {}).get("tag"))
                     for lb in labels)
    print("\n按出口：", dict(by_tag))
    # 身份口径分开算：card = 卡片正面哈希确认过是同一架；pos = 只有位置撞上，弱。
    # 15:33 之前的标签全是 pos，混在一张表里会把弱证据读成强证据。
    by_id = Counter(lb.get("id") or "pos" for lb in labels)
    print("按身份口径：", dict(by_id), "（card=哈希坐实的同一架；pos=只有位置撞上，弱）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

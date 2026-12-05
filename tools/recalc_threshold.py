# -*- coding: utf-8 -*-
"""离线复算「落地许可」的匹配阈值 —— 只读分析，不碰引擎、不碰设备。

为什么要它：`LANDING_PERMITTED_CONF = 0.93` 是人工挑的（依据只是"两簇之间只有 3 个
样本"）。这个工具把那句话换成一条能被任何人重跑的曲线。

数据来源是运行期灰区采样（engine/core/sampler.py 写的 manifest.jsonl + 裁片）。

用法：
    python tools/recalc_threshold.py                      # 只看分数分布与两条已知边界
    python tools/recalc_threshold.py --export labels.csv  # 导出待人工标注的清单
    python tools/recalc_threshold.py --labels labels.csv  # 用人工标签扫阈值

标签四类：landing=落地许可  stand=指定机位  award=领取奖励  other=都不是
"""
import argparse
import csv
import hashlib
import json
import math
import os
import sys
import time
from collections import Counter, defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "engine"))
from core.slotfamily import SlotFamily as _SlotFamily  # noqa: E402

_FAM = _SlotFamily("bottom_slot", {})     # 只用它的 margin()，判据与引擎同一份代码

DEFAULT_MANIFEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "woa_samples", "manifest.jsonl")
# 裁片就在 manifest 同级目录下，按 <日期>/<kind>/ 分子目录
SAMPLE_ROOT = os.path.dirname(DEFAULT_MANIFEST)
POSITIVE = "landing"
CLASSES = ("landing", "stand", "award", "other")
# 已知的两个边界（14 小时真机量出来的）：用来核对复算器本身没算错
KNOWN_IMPOSTOR_TOP = 0.902
KNOWN_TRUE_BOTTOM = 0.943


def load(manifest_path):
    events, labels = [], {}
    if not os.path.exists(manifest_path):
        return events, labels
    with open(manifest_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("kind") == "label":
                labels[rec.get("event_id")] = rec.get("downstream")
            elif rec.get("kind") == "landing_match":
                rec["downstream"] = None
                events.append(rec)
    for e in events:
        e["downstream"] = labels.get(e["event_id"])
    return events, labels


def _crop_path(e):
    """裁片落在 <root>/<日期>/<kind>/ 下，manifest 只记了文件名，这里找回来。"""
    name = e.get("crop")
    if not name:
        return None
    root = os.environ.get("WOA_SAMPLE_DIR", "").strip() or SAMPLE_ROOT
    day = time.strftime("%Y%m%d", time.localtime(e.get("ts") or 0))
    cand = os.path.join(root, day, "landing_match", name)
    if os.path.exists(cand):
        return cand
    for d, _sub, fs in os.walk(root):
        if name in fs:
            return os.path.join(d, name)
    return None


def read_labels(path):
    out = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            ev = (row.get("event_id") or "").strip()
            lab = (row.get("label") or "").strip()
            if ev:
                out[ev] = lab
    return out


# ───────────────────────── 阶段 C：同槽位分数族 ─────────────────────────
# 底部动作区那排黄底按钮同色同形，只有 CJK 文字不同 —— 绝对阈值要跟着"又加了一个
# 按钮"重算，族判据不需要：谁的分最高就是谁。这里把两种判据在**同一批裁片**上并排
# 扫一遍，谁分离度大一眼看得见。裁片是围着 landing 的命中框 ±16px 切的，族里模板
# 最大 277 宽 < 305，所以都在同一个窗口里比，不算吃亏。
FAMILY_BOTTOM = ['landing_permitted', 'push_back', 'takeoff', 'takeoff_by_gliding',
                 'cross_runway', 'wait', 'start_ground_support', 'start_ice',
                 'start_repair', 'ground_support_done', 'assign_route']
FAMILY_TARGET = 'landing_permitted'


def family_templates(icon_dir, names):
    import cv2
    out = {}
    for n in names:
        p = os.path.join(icon_dir, n + ".png")
        if not os.path.exists(p):
            continue
        t = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
        if t is not None:
            out[n] = t
    return out


def family_vectors(events, truth, tpls, icon_of):
    """每张已标注裁片 → 整族分数向量。裁片读不到就跳过（不猜分）。"""
    import cv2
    vecs = []
    for e in events:
        lab = truth.get(e["event_id"])
        if lab not in CLASSES:
            continue
        p = icon_of(e)
        if not p:
            continue
        im = cv2.imread(p)
        if im is None:
            continue
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        s = {}
        for n, t in tpls.items():
            if g.shape[0] < t.shape[0] or g.shape[1] < t.shape[1]:
                s[n] = None
                continue
            s[n] = float(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED).max())
        vecs.append((e["event_id"], lab, s))
    return vecs


def _margin(s, target):
    """target 相对族内第二名的余量（有符号）。负数就是这一帧它输给了别的按钮。

    用的是 engine/core/slotfamily 里那一个实现 —— 复算器和引擎必须共用同一把尺子，
    否则曲线画得再漂亮也不代表线上跑的那条判据。
    """
    others = [v for k, v in s.items() if k != target and v is not None]
    if not others or s.get(target) is None:
        return None
    return _FAM.margin(s, target)


def family_sweep(vecs, target, lo, hi, step=0.005):
    """族判据曲线：赢家==target 且 余量>=档 才算点。返回 档 -> (tp,fp,fn)。"""
    n = int(round((hi - lo) / step))
    rows = []
    pos_n = sum(1 for _, l, _ in vecs if l == POSITIVE)
    for i in range(n + 1):
        m = round(lo + i * step, 3)
        tp = fp = 0
        for _eid, lab, s in vecs:
            mm = _margin(s, target)
            if mm is None or mm < m or mm < 0:
                continue
            if lab == POSITIVE:
                tp += 1
            else:
                fp += 1
        rows.append((m, tp, fp, pos_n - tp))
    return rows


def family_curve(vecs, target, current_thr, min_margin):
    print("\n=== 阶段 C：同槽位分数族 vs 绝对阈值（同一批 %d 张裁片）" % len(vecs))
    if not vecs:
        print("没有可重算的裁片（要么没标注，要么图不在样本目录）")
        return
    pos = [s for _e, l, s in vecs if l == POSITIVE]
    neg = [s for _e, l, s in vecs if l != POSITIVE]
    if not pos or not neg:
        print("正样本 %d / 负样本 %d，算不了分离度" % (len(pos), len(neg)))
        return
    p_min = min(s[target] for s in pos)
    n_max = max(s[target] for s in neg)
    marg_pos = min(_margin(s, target) for s in pos)
    marg_neg = max(_margin(s, target) for s in neg)
    print("正 %d / 负 %d（族成员 %d 个，target=%s）"
          % (len(pos), len(neg), len(vecs[0][2]), target))
    print("绝对刻度：真值最低 %.4f｜假点最高 %.4f｜分离度 %.4f   ← 现阈值 %.2f 就在这条刻度上"
          % (p_min, n_max, p_min - n_max, current_thr))
    print("族内余量：真值最低 %+.4f｜假点最高 %+.4f｜分离度 %.4f   ← 零点是「有没有输给别人」"
          % (marg_pos, marg_neg, marg_pos - marg_neg))
    better = "族判据" if (marg_pos - marg_neg) > (p_min - n_max) else "绝对阈值"
    print("→ 这批数据上分离度更高的判据：%s（差 %.4f）"
          % (better, abs((marg_pos - marg_neg) - (p_min - n_max))))
    # 假点按"这一帧真正的赢家是谁"分组：规格 §5 要的六类分离度就是这张表
    from collections import defaultdict
    grp = defaultdict(list)
    for s in neg:
        grp[max(s, key=lambda k: s[k])].append(s)
    print("\n假点按赢家分组：")
    for w in sorted(grp, key=lambda k: -len(grp[k])):
        ss = grp[w]
        tmarg = [_margin(s, target) for s in ss]
        print("  %-22s n=%-4d landing %.4f~%.4f｜余量 %+.4f~%+.4f｜族判据误点 %d/%d"
              % (w, len(ss), min(s[target] for s in ss), max(s[target] for s in ss),
                 min(tmarg), max(tmarg),
                 sum(1 for m in tmarg if m >= 0), len(tmarg)))
    rows = family_sweep(vecs, target, round(min(marg_pos, marg_neg), 3),
                        round(max(0.05, marg_pos), 3))
    print("\n余量档   族TP 族FP 族FN  族prec  族rec      备注")
    for m, tp, fp, fn in rows:
        rec = tp / len(pos) if pos else 0.0
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        flag = "  <- 取的 min_margin" if abs(m - min_margin) < 1e-9 else ""
        print("%+.3f  %4d %4d %4d  %6.1f%% %6.1f%%   %s"
              % (m, tp, fp, fn, 100 * prec, 100 * rec, flag))



def sweep(events, truth, lo=None, hi=None, step=0.01):
    """返回每一档阈值的 (threshold, tp, fp, fn, precision, recall)。

    扫描范围默认贴着数据的实际分数区间：灰区只采 [0.86,0.96]，往上的档位没有样本，
    拿"没采到"当"召回掉了"会得出一个假结论。
    """
    pos = [e for e in events if truth.get(e["event_id"]) == POSITIVE]
    neg = [e for e in events if truth.get(e["event_id"]) in CLASSES
           and truth.get(e["event_id"]) != POSITIVE]
    all_scores = [e["score"] for e in events if truth.get(e["event_id"]) in CLASSES]
    if not all_scores:
        return [], 0, 0, 0.0, 0.0
    # 下沿向下取整、上沿向上取整：普通 round 会把边界上的样本削到区间外，
    # 于是"最低档的假点数"看着少得可疑。
    lo = math.floor(min(all_scores) * 100) / 100.0 if lo is None else lo
    hi = math.ceil(max(all_scores) * 100) / 100.0 if hi is None else hi
    rows = []
    n = int(round((hi - lo) / step))
    for i in range(n + 1):
        t = round(lo + i * step, 2)
        tp = sum(1 for e in pos if e["score"] >= t)
        fp = sum(1 for e in neg if e["score"] >= t)
        fn = len(pos) - tp
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / len(pos) if pos else 0.0
        rows.append((t, tp, fp, fn, prec, rec))
    return rows, len(pos), len(neg), lo, hi


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=DEFAULT_MANIFEST)
    ap.add_argument("--export", metavar="CSV", help="导出待标注清单")
    ap.add_argument("--labels", metavar="CSV", help="读入人工标签后扫阈值")
    ap.add_argument("--current", type=float, default=0.96,
                    help="当前 LANDING_PERMITTED_CONF（0.96），用于判断它是否仍是最优点")
    ap.add_argument("--family", metavar="ICON_DIR", default=None,
                    help="再按「同槽位分数族」算一遍分离度（给 engine/icon 目录）")
    ap.add_argument("--min-margin", type=float, default=0.02,
                    help="族判据取的余量档，只为在曲线上标出取哪一档")
    args = ap.parse_args()

    events, _ = load(args.manifest)
    print("manifest = %s" % args.manifest)
    print("landing_match 事件 %d 条" % len(events))
    if not events:
        print("还没有样本：需要带 WOA_SAMPLE=1 重启实例跑一阵。")
        return 0

    by_verdict = Counter(e.get("verdict") for e in events)
    print("当时判定：hit=%d miss=%d" % (by_verdict["hit"], by_verdict["miss"]))
    # 有裁片的才能人工标注；仅判定行（crop=null）是给 reappeared 用的
    with_crop = [e for e in events if e.get("crop")]
    print("可标注（有裁片）=%d  仅判定行（无图，给弱标签用）=%d"
          % (len(with_crop), len(events) - len(with_crop)))
    # reappeared 必须按分数簇拆开看：真命中（0.96+）之后同一架回来是"点了没落地"，
    # 灰区命中回来才是"根本没点对按钮"。混在一起报会被读成阈值失效，那是两种病。
    hits = [e for e in events if e.get("verdict") == "hit"]
    for label, sel in (("灰区内<0.96", [e for e in hits if e["score"] < 0.96]),
                       ("真值簇>=0.96", [e for e in hits if e["score"] >= 0.96])):
        reap = sum(1 for e in sel if e.get("downstream") == "reappeared")
        print("弱标签 %-14s reappeared=%d / hit=%d = %s"
              % (label, reap, len(sel),
                 ("%.0f%%" % (100.0 * reap / len(sel)) if sel else "无样本")))
    hashed = [e.get("hash") for e in with_crop if e.get("hash")]
    if with_crop:
        # 加 hash 字段之前攒下的老记录没有这个键，直接报"0 种"会被读成"全是重复"
        uniq = len(set(hashed))
        print("裁片唯一画面 %s / %d 张"
              % ("%d 种" % uniq if hashed else "未知(老记录无 hash 字段)", len(with_crop)))
    if not with_crop:
        print("没有带裁片的事件，导出的标注清单会是空的 —— 等灰区/抽样攒出图来。")

    scores = sorted(e["score"] for e in events)
    print("分数 min=%.4f max=%.4f" % (scores[0], scores[-1]))
    exact = Counter(scores)
    print("精确分值：" + "  ".join("%.4f:%d" % (k, exact[k]) for k in sorted(exact)))

    if args.export:
        # 老记录没有 hash 字段，导出时按文件 md5 再去一次重：否则清单里 164 行有
        # 155 行是同一张图，白占标注工时。样本目录只读，这里不删任何文件。
        rows_out, seen_md5, skipped = [], set(), 0
        for e in with_crop:
            p = _crop_path(e)
            if p and os.path.exists(p):
                h = hashlib.md5(open(p, "rb").read()).hexdigest()
                if h in seen_md5:
                    skipped += 1
                    continue
                seen_md5.add(h)
            rows_out.append(e)
        with open(args.export, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["event_id", "crop", "score", "verdict", "label"])
            for e in rows_out:
                w.writerow([e["event_id"], e.get("crop"), "%.4f" % e["score"],
                            e.get("verdict"), ""])
        print("已导出待标注清单：%s（%d 行，label 填 %s；无图的 %d 行、字节重复的 %d 行都没导）"
              % (args.export, len(rows_out), "/".join(CLASSES),
                 len(events) - len(with_crop), skipped))
        return 0

    if not args.labels:
        print("\n（不给 --labels 就只能看分布；阈值曲线要人工标签）")
        return 0

    truth = read_labels(args.labels)
    labeled = [e for e in events if e["event_id"] in truth]
    unlabeled = len(events) - len(labeled)
    print("已标注 %d / %d，未标注 %d（未标注的不进曲线）"
          % (len(labeled), len(events), unlabeled))
    rows, npos, nneg, lo, hi = sweep(labeled, truth)
    if not npos:
        print("没有 landing 正样本，算不了召回。")
        return 1
    print("\n扫描区间 %.2f~%.2f（贴着数据的实际分数；灰区之外的档位没有样本）" % (lo, hi))
    print("阈值   TP   FP   FN  precision  recall   备注")
    best = None
    for t, tp, fp, fn, prec, rec in rows:
        flag = ""
        if rec >= 0.99:
            best = t if best is None else max(best, t)
            flag = "召回>=99%"
        if abs(t - args.current) < 1e-9:
            flag += " <- 当前"
        print("%.2f  %4d %4d %4d   %6.1f%%  %6.1f%%  %s"
              % (t, tp, fp, fn, 100 * prec, 100 * rec, flag))
    print("\n召回不掉到 99%% 以下的最高阈值 = %s（正样本 %d，负样本 %d）"
          % (best, npos, nneg))
    # "最高阈值"不能直接当建议值：正样本少的时候它会被推到极端（比如全部真值都在
    # 0.997，那 0.99 也满足召回 99%），可别处观测到的真值只要 0.98 就全丢了。
    # 建议值取"假点归零的最低档"与"仍满足召回的最高档"之间的中点。
    zero_fp = [t for t, tp, fp, fn, p, r in rows if fp == 0 and r >= 0.99]
    cur = [r for r in rows if abs(r[0] - args.current) < 1e-9]
    if cur:
        t, tp, fp, fn, prec, rec = cur[0]
        print("当前 %.2f：precision %.1f%% recall %.1f%% 假点 %d"
              % (args.current, 100 * prec, 100 * rec, fp))
    if zero_fp:
        lo_z, hi_z = min(zero_fp), max(zero_fp)
        mid = round((lo_z + hi_z) / 2.0, 2)
        # 区间上沿不可信：它受限于"正样本有多稀"。今天 4 个正样本全在 0.9973，
        # 于是 0.99 也算"召回 100%"，可跨会话观测到的真值最低是 0.980 —— 取 0.99
        # 就会把它们全丢掉。所以建议贴着下沿走：假点刚归零的那一档再加一档余量。
        rec = round(min(0.99, lo_z + 0.01), 2)
        print("假点归零且召回>=99%% 的区间：%.2f ~ %.2f（上沿受正样本稀疏影响，不可信）"
              % (lo_z, hi_z))
        print("最高分假点 %.4f / 最低分真值 %.4f → 建议 %.2f（下沿加一档；纯中点会是 %.2f）"
              % (max((e['score'] for e in labeled if truth.get(e['event_id']) != POSITIVE),
                     default=0.0),
                 min((e['score'] for e in labeled if truth.get(e['event_id']) == POSITIVE),
                     default=1.0), rec, mid))
        if cur and cur[0][2] > 0:
            print("→ 当前 %.2f 仍有 %d 个假点，不是曲线上的可接受点，建议改成 %.2f"
                  % (args.current, cur[0][2], rec))
        elif cur and abs(cur[0][0] - rec) > 0.005:
            print("→ 当前值可用，但 %.2f 余量更合理" % rec)
        else:
            print("→ 当前值就在建议点上")
    else:
        print("→ 没有任何一档能同时做到假点为 0 与召回>=99%，数据还不够定阈值")
    if args.family:
        tpls = family_templates(args.family, FAMILY_BOTTOM)
        missing = [n for n in FAMILY_BOTTOM if n not in tpls]
        if missing:
            print("族里缺模板（图标不存在）：%s" % ",".join(missing))
        vecs = family_vectors(labeled, truth, tpls, _crop_path)
        family_curve(vecs, FAMILY_TARGET, args.current, args.min_margin)
    return 0


if __name__ == "__main__":
    sys.exit(main())

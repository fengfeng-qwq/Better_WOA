# -*- coding: utf-8 -*-
"""运行期误判采样：只存"会咬人"的那段分数。

为什么要灰区而不是全存：真机 14 小时里 landing_permitted 的分数严格分两簇
（真「落地许可」0.98 / 串扰来的「指定机位」0.888、「领取奖励」≤0.902），带外
的样本本来就能判对，存下来只是噪声。而整帧 PNG ≈400KB，273×55 裁片 ≈3KB ——
只存裁片才可能长期开着（一晚 1000 条灰区 ≈3MB）。

窗口 [0.86, 0.96] 是照着两簇与决策线 0.93 的位置定的。
"""
import hashlib
import json
import os
import threading
import time

from core import debug

GRAY_LO = 0.86
GRAY_HI = 0.96
PAD = 16                      # 判定框外扩像素：留一点上下文好让人眼分辨
# 正样本抽样：真「落地许可」实测能打到 0.98~0.997，全在灰区上界之外。只按灰区存
# 的话数据集里一个正样本都没有，precision/recall 曲线的召回侧是空的 —— 那这条曲线
# 就白建了。所以每 POSITIVE_EVERY 次"命中"额外存一张，不管分数在不在带内。
POSITIVE_EVERY = 40
# 一天的条数上限。字节预算（默认 200MB）挡的是磁盘，这个挡的是"人要标多少张"。
DAY_CAP = 1500
# 同一种画面每天最多留几张。巡检查出来的真问题：原先按 (tag, 分数, 中心) + 8 秒
# 去重，而那个假阳性按钮每次像素都一样 —— 117 张裁片只有 3 个唯一 md5，113 张
# 字节完全相同，1500 条预算全灌给同一张脸，曲线自然画不出来。
# 哈希是逐像素精确的，所以配额就是 1：字节相同的第二张零信息量。
HASH_QUOTA = 1

_lock = threading.Lock()
_stats = {"saved": 0, "out_of_band": 0, "budget_full": 0, "disabled": 0, "error": 0,
          "day_cap": 0, "duplicate": 0}
_seq = 0
_hit_seq = 0
_saved_today = 0
_saved_today_day = None
_seen_hashes = {}


def stats():
    with _lock:
        return dict(_stats)


def reset_for_test():
    """把模块级计数归零 —— 抽样是按命中序号取模的，不归零测试就是不可复现的。"""
    global _seq, _hit_seq, _saved_today, _saved_today_day, _seen_hashes
    with _lock:
        _seq = 0
        _hit_seq = 0
        _saved_today = 0
        _saved_today_day = None
        _seen_hashes = {}
        for k in _stats:
            _stats[k] = 0


def new_event_id():
    """一次判定一个号，manifest 与后续弱标签靠它 join。"""
    global _seq
    with _lock:
        _seq += 1
        return "%s-%d-%04d" % (time.strftime("%H%M%S"), os.getpid(), _seq)


def manifest_path():
    return os.path.join(debug.get_sample_root(), "manifest.jsonl")


def record_hit(event_id, kind, score, verdict, tag, crop=None, reason="hit_only"):
    """给"真的点了一下"记一行事件，可以没有裁片。

    为什么要有这一行：弱标签 reappeared 得 join 到某个事件上，而裁片只在灰区或
    1/40 抽样时才存 —— 只等"这次恰好存了图"再挂标签，实测一小时 65 次点击、
    0 条标签，等于交付了一个不会响的标签器。裁片是贵的（要人看），事件行便宜
    （一行 JSON），所以每次命中都记一条。
    """
    return append_record({
        "event_id": event_id,
        "ts": time.time(),
        "local": time.strftime("%Y-%m-%d %H:%M:%S"),
        "kind": kind,
        "crop": crop,
        "score": round(float(score), 4),
        "verdict": verdict,
        "reason": reason,
        "tag": tag,
        "box": None,
        "frame_ref": None,
        "downstream": None,
    })


def append_record(rec):
    """追加一行 manifest。写不动就返回 False，但绝不抛进主循环。"""
    try:
        p = manifest_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
        return True
    except Exception:
        return False


def _bump(key):
    with _lock:
        _stats[key] = _stats.get(key, 0) + 1


def gray_zone_crop(screen, event_id, kind, name, center, tpl_wh, score, verdict,
                   tag="", frame_ref=None):
    """灰区判定存裁片；命中判定按 1/POSITIVE_EVERY 抽样存正样本；同一种画面只留几张。

    返回 saved / out_of_band / duplicate / budget_full / day_cap / disabled / error
    —— 调用方要能分清"没进窗口""画面重复""预算满"，悄悄缺一段的话缺的往往正是簇边界。
    """
    global _hit_seq, _saved_today, _saved_today_day, _seen_hashes
    if not debug.runtime_sample_enabled():
        _bump("disabled")
        return "disabled"
    if screen is None or center is None or tpl_wh is None:
        _bump("error")
        return "error"
    in_band = GRAY_LO <= score <= GRAY_HI
    is_hit = verdict == "hit"
    with _lock:
        today = time.strftime("%Y%m%d")
        if _saved_today_day != today:
            _saved_today_day = today
            _saved_today = 0
            _seen_hashes = {}
        # 命中序号要先推进：抽样是按它取模的，跟这张最后存不存没关系
        if is_hit:
            _hit_seq += 1
            hit_slot = _hit_seq
        capped = _saved_today >= DAY_CAP
    # 计数一律在锁外做：_bump 自己也要拿同一把锁，而它不是可重入锁 ——
    # 在 with _lock 里调它会把线程自己锁死（真的发生过）。
    if capped:
        _bump("day_cap")
        return "day_cap"
    h, w = screen.shape[:2]
    tw, th = tpl_wh
    x0 = max(0, int(center[0] - tw / 2.0 - PAD))
    y0 = max(0, int(center[1] - th / 2.0 - PAD))
    x1 = min(w, int(center[0] + tw / 2.0 + PAD))
    y1 = min(h, int(center[1] + th / 2.0 + PAD))
    crop = screen[y0:y1, x0:x1]
    # 内容哈希才是对的尺子：那个假阳性按钮每次像素都一样，按 (tag,分数,中心)+8 秒
    # 去重的话同一种画面会被存上百张，把每日条数全吃光。
    digest = hashlib.md5(crop.tobytes()).hexdigest()[:12]
    take = in_band or (is_hit and hit_slot % POSITIVE_EVERY == 0)
    if not take:
        _bump("out_of_band")
        return "out_of_band"
    with _lock:
        seen = _seen_hashes.get(digest, 0)
        if seen >= HASH_QUOTA:
            _stats["duplicate"] += 1
            return "duplicate"
        _seen_hashes[digest] = seen + 1
    r = debug.runtime_save_sample(crop, kind, name)
    if r != "saved":
        _bump(r if r in _stats else "error")
        return r
    with _lock:
        _saved_today += 1
    _bump("saved")
    append_record({
        "event_id": event_id,
        "ts": time.time(),
        "local": time.strftime("%Y-%m-%d %H:%M:%S"),
        "kind": kind,
        "crop": os.path.basename(debug.runtime_sample_last_path() or ""),
        "score": round(float(score), 4),
        "verdict": verdict,
        "reason": "gray_zone" if in_band else "positive_sample",
        "hash": digest,
        "tag": tag,
        "box": [x0, y0, x1, y1],
        "frame_ref": frame_ref,
        "downstream": None,
    })
    return r

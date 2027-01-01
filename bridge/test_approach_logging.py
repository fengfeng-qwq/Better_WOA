# -*- coding: utf-8 -*-
"""进场的三条成功出口必须各写一行「点击降落」。

用户报的是"分配机位、选中机位之后卡很久完全没操作"。量完发现主因不是卡住：
`handle_approach_task` 里点 landing_permitted 的三条路径（B1 / B3 / C）原先
**一行日志都不写**就 return True —— 本轮 2h14m 进场成功 238 架次，日志里一条
"点了降落"都看不见，于是"有没有操作"在日志里根本无法分辨。

这里不碰设备：给 FakeAdb 排一张"每一帧能看到哪些模板"的日程表，驱动真
`handle_approach_task`，让三条出口各命中一次。断言同时钉住"确实点了一下"
（行为没变）和"确实写了一行"（可观测性修好了）。

跑法：python bridge/test_approach_logging.py（非零退出码 = 用例失败）
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
from core import paths  # noqa: E402
from main_adb import WoaBot  # noqa: E402

FRAME = np.zeros((900, 1600, 3), np.uint8)


class ScheduledAdb(object):
    """每次 get_screenshot 推进一格日程表；日程表就是"这一帧有哪些模板可见"。

    scores 用来摆"这块按钮到底像不像模板"：真机 14 小时攒下来的两簇是
    真「落地许可」0.98 / 串扰来的「指定机位」0.89、「领取奖励」≤0.902。
    """
    screenshot_method = "nemu_ipc"

    def __init__(self, schedule, scores=None):
        self.schedule = schedule
        self.frame_no = 0
        self.present = set()
        self.clicks = []
        self.scores = scores or {}

    def get_screenshot(self):
        self.present = self.schedule[min(self.frame_no, len(self.schedule) - 1)]
        self.frame_no += 1
        # 在拷贝上摆详情卡背景像素，不污染全局 FRAME（别处的采样测试靠 FRAME 纯色区分内容哈希）
        out = FRAME.copy()
        if '__DETAIL_CLOSED__' in self.present:
            for x, y in ((70, 520), (60, 730), (120, 430)):
                out[y, x] = (71, 55, 40)   # 未开详情卡时的地面色
        else:
            for x, y in ((70, 520), (60, 730), (120, 430)):
                out[y, x] = (47, 33, 19)   # 详情卡固定背景色
        return out

    def get_screenshot_cached(self, max_age_ms=40):
        return self.get_screenshot()

    def locate_image(self, template_path, confidence=0.8, screen_image=None):
        name = os.path.basename(template_path)
        if name in self.present and self.scores.get(name, 0.98) >= confidence:
            return (700, 500, (650, 450, 100, 100))
        return None

    def locate_image_scored(self, template_path, confidence=0.8, screen_image=None):
        """真 adb 现在一律返回最佳位置，命中与否由调用方比分数——所以这里也给位置。

        分数仍然只看"这一帧到底有没有那块按钮"：没有就是低分，不能因为返回了位置
        就永远报高分，那等于把 B1 变成每轮必中。
        """
        name = os.path.basename(template_path)
        return (self.scores.get(name, 0.98) if name in self.present else 0.42), (700, 500)

    def template_size(self, template_path):
        return (273, 55)

    def click(self, x, y, random_offset=0):
        self.clicks.append((int(x), int(y)))


def make_bot(schedule, scores=None):
    logs = []
    b = WoaBot(log_callback=lambda m: logs.append(str(m)), config_callback=None,
               instance_id=1)
    b.running = True
    b.paused = False
    b.adb = ScheduledAdb(schedule, scores)
    b.sleep = lambda s: None
    b._verify_and_redirect = lambda name, **kw: True
    b.close_window = lambda *a, **kw: None
    b._stat_approach = 0
    b._stat_session_approach = 0
    return b, logs


def expect(tag):
    """跑一轮进场，返回 (命中该出口的日志行, 点击次数, 进场计数增量, 用掉几帧)。

    统一降落出口后所有点降落都记 (C)：B1 用「分配完机位后才出现落地许可」的日程，
    断言它依然走 C 且只点一次。
    """
    if tag == 'C':
        sched = [{'landing_permitted.png'}]
    else:  # 旧 B1 场景：先点一次确认机位，下一轮才看到落地许可
        sched = [{'stand_confirm.png'}, {'landing_permitted.png'}]
    b, logs = make_bot(sched)
    b._action_btn_text = lambda scr: ('确认', 0.99) if b.adb.frame_no <= 1 else ('', 0.0)
    r = b.handle_approach_task()
    hit = [l for l in logs if '点击降落 (C)' in l]
    return hit, [], b.adb.clicks, b._stat_approach, r, b.adb.frame_no


def case(tag, max_frames=None):
    hit, other, clicks, stat, r, frames = expect(tag)
    ok = (len(hit) == 1 and not other and len(clicks) >= 1 and stat == 1 and r is True)
    # 分数必须打进日志：黄底黑字模板互相串扰（真「落地许可」0.98，串扰来的
    # 「指定机位」0.89、「领取奖励」0.902），只记"命中"就分不出这一下点的是不是降落按钮
    ok = ok and '分=0.980' in (hit[0] if hit else '')
    if max_frames is not None:
        ok = ok and frames <= max_frames
    return ok, {"日志": hit[0] if hit else None, "点击次数": len(clicks),
                "进场计数": stat, "返回": r, "用掉帧数": frames,
                "帧数上限": max_frames, "串了别的出口": other or None}


def case_no_button_logs_timeout():
    """反面对照：降落按钮始终不出现时，必须走「进场超时」而不是假装点过。"""
    b, logs = make_bot([set()])
    r = b.handle_approach_task()
    claimed = [l for l in logs if '点击降落' in l]
    return (not claimed and any('进场超时' in l for l in logs) and r is False,
            {"谎报点击": claimed or None, "超时行在否": any('进场超时' in l for l in logs),
             "返回": r})


def case_main_interface_not_window_close():
    """左上角三横线（main_interface）在详情卡开着时始终可见，绝不许据此判定窗口已关。

    旧代码 B3 在机位面板开着（main_interface 1.000）时第一帧就报「窗口已关闭，
    判定为塔台接管」并 return True 清冷却 → 下一轮又选同一架 → 死循环。
    新判据看左下详情卡背景像素：只有详情卡背景真正消失才算关。
    """
    sched = [set(), set(), {'landing_permitted.png'}]
    b, logs = make_bot(sched)
    # 三横线模板在主界面/详情卡全程都在（模拟旧 B3 的致命输入）
    orig_locate = b._locate_on_screen
    b._locate_on_screen = lambda name, scr, confidence=0.8, region=None: (
        (59, 52) if name == 'main_interface.png' else orig_locate(name, scr, confidence, region))
    r = b.handle_approach_task()
    landed = [l for l in logs if '点击降落 (C)' in l]
    fake_closed = [l for l in logs if '判定为塔台接管' in l]
    return (len(landed) == 1 and not fake_closed and r is True and b._stat_approach == 1,
            {"降落点击": landed, "假关闭日志": fake_closed or None, "返回": r})


def case_detail_closed_returns_cleanly():
    """详情卡真正关掉（背景消失）才走「详情卡已关闭」出口，且不谎报点了降落。"""
    import main_adb as MA
    import fake_clock
    ft = FakeTime(start=1000.0)
    _fc = fake_clock.patched(ft)
    _fc.__enter__()
    try:
        b, logs = make_bot([{'__DETAIL_CLOSED__'}, {'__DETAIL_CLOSED__'}])
        b.sleep = lambda s: ft.sleep(s)
        # 假时钟只在 sleep 推进；补一个推进 clock 的截图桩
        orig_get = b.adb.get_screenshot

        def get_with_time():
            ft.sleep(0.5)
            return orig_get()
        b.adb.get_screenshot = get_with_time
        r = b.handle_approach_task()
        return (r is True and b._stat_approach == 0
                and any('详情卡已关闭' in l for l in logs)
                and not any('点击降落' in l for l in logs),
                {"返回": r, "日志": logs})
    finally:
        _fc.__exit__(None, None, None)


class FakeTime(object):
    """假时钟：把"一次截图约 1 秒"这件事变成可断言的量。

    真机上量到的：分配机位→机位已选中（= 一次截图 + 一次匹配）中位就有 1s，
    而全屏匹配只值 25~29ms。所以预算够不够，取决于能看几眼屏幕。
    """

    def __init__(self, start=1000.0, shot_cost=1.0):
        self.t = start
        self.shot_cost = shot_cost
        self.frame_times = []

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s

    def perf_counter(self):
        return self.t


def case_deadline_rearmed_after_assign():
    """分配机位之后必须重新起算预算 —— 原预算最长只有 3.0+0.8 秒。

    原来这条是借 B3 出口证明的；B3 已删，所以改成让降落按钮出现在**分配后的第一次
    B1 观察**上，并把每帧的截图代价抬到 2.0s：分配 + 验证两帧就已经越过原预算上限
    （≤1003.8），没有重算的话外层 while 在轮首就直接退出，B1 一次都看不到屏幕。
    """
    import main_adb as MA
    import fake_clock
    ft = FakeTime()
    _fc = fake_clock.patched(ft)
    _fc.__enter__()
    try:
        # 帧1 点确认机位（分配）、帧2 仍没按钮（点完确认后不提前起算会撑爆预算）、帧3 才有降落按钮
        sched = [{'stand_confirm.png'}, set(), {'landing_permitted.png'}]
        b, logs = make_bot(sched)
        b.sleep = lambda s: ft.sleep(s)
        b._action_btn_text = lambda scr: ('确认', 0.99) if b.adb.frame_no <= 1 else ('', 0.0)

        def shot():
            ft.frame_times.append(ft.t)
            i = min(b.adb.frame_no, len(sched) - 1)
            b.adb.frame_no += 1
            ft.sleep(2.5)                      # 每帧截图代价 2.5s：不重算预算第三轮进不来
            b.adb.present = sched[i]
            return FRAME
        b.adb.get_screenshot = shot
        r = b.handle_approach_task()
        last = ft.frame_times[-1] if ft.frame_times else 0.0
        original_cap = 1004.8
        hit = [l for l in logs if '点击降落 (C)' in l]
        ok = (r is True and hit and last > original_cap)
        return ok, {"最后一帧在 t=%.1f" % last: "超过原预算上限 %.1f" % original_cap,
                    "帧数": len(ft.frame_times), "返回": r,
                    "日志": [l for l in logs if '降落' in l or '超时' in l]}
    finally:
        _fc.__exit__(None, None, None)


def case_impostor_rejected(score, should_fire):
    """阈值钉在 0.96：认过图的串扰簇一律不许算降落，真值必须放行。

    0.9494 是「推出许可」——逐张看裁片认出来的，它就压在旧阈值 0.93 之上。
    """
    b, logs = make_bot([{'landing_permitted.png'}],
                       scores={'landing_permitted.png': score})
    r = b.handle_approach_task()
    fired = any('点击降落' in l for l in logs)
    ok = (fired == should_fire and b._stat_approach == (1 if should_fire else 0)
          and (r is True) == should_fire)
    return ok, {"分数": score, "算不算降落": fired, "期望": should_fire,
                "进场计数": b._stat_approach, "返回": r,
                "超时行": any('进场超时' in l for l in logs)}


def case_gray_zone():
    """灰区 [0.86,0.96] 才存裁片：串扰簇要能留下来复算阈值，真值簇不必。"""
    import shutil
    import tempfile
    from core import debug as dbg
    from core import sampler

    d = tempfile.mkdtemp(prefix="woa_gz_", dir=paths.tmp_dir())
    os.environ["WOA_SAMPLE"] = "1"
    os.environ["WOA_SAMPLE_DIR"] = d
    dbg.runtime_sample_reset()
    sampler.reset_for_test()
    try:
        def files():
            out = []
            for base, _dd, fs in os.walk(d):
                out += [os.path.join(base, f) for f in fs if f.endswith(".png")]
            return out

        def manifest_lines():
            p = os.path.join(d, "manifest.jsonl")
            return [l for l in open(p, encoding="utf-8").read().splitlines() if l.strip()] \
                if os.path.exists(p) else []

        # 串扰簇：0.902 落在灰区，且低于 0.93 → verdict 必须是 miss
        b, _logs = make_bot([{'landing_permitted.png'}],
                            scores={'landing_permitted.png': 0.902})
        b.handle_approach_task()
        l1 = manifest_lines()
        n1, m1 = len(files()), len(l1)
        rec = json.loads(l1[0]) if l1 else {}

        # 真值簇：0.982 在带外，不该落盘
        b2, _l2 = make_bot([{'landing_permitted.png'}],
                           scores={'landing_permitted.png': 0.982})
        b2.handle_approach_task()
        n2, m2 = len(files()), len(manifest_lines())

        # 像素相同的画面不再重复落盘：这里三次的裁片都取自同一张常量帧，
        # 所以分数不同也不该多存 —— 这正是巡检查出来的那个 bug 的反面证据
        b3, _l3 = make_bot([{'landing_permitted.png'}],
                           scores={'landing_permitted.png': 0.888})
        b3.handle_approach_task()
        n3a = len(files())
        b3._verify_and_redirect = lambda name, **kw: True
        b3.handle_approach_task()
        n3b = len(files())
        dup = sampler.stats().get("duplicate", 0)

        ok = (n1 == 1 and m1 == 1 and rec.get("verdict") == "miss"
              and abs(rec.get("score", 0) - 0.902) < 1e-3 and rec.get("kind") == "landing_match"
              and "hash" in rec
              and n3a == n1 and n3b == n1 and dup >= 1
              and len(rec.get("box") or []) == 4
              and n2 == n1 and m2 == 1)
        return ok, {"灰区0.902 裁片/manifest": (n1, m1), "记录": rec,
                    "带外0.982 之后": (n2, m2), "同画面重复(不许多存)": (n3a, n3b),
                    "duplicate 计数": dup}
    finally:
        os.environ.pop("WOA_SAMPLE", None)
        os.environ.pop("WOA_SAMPLE_DIR", None)
        dbg.runtime_sample_reset()
        shutil.rmtree(d, ignore_errors=True)


def case_weak_label():
    """reappeared：点完降落，同一架又回到候选里 -> 那一下没生效（负样本）。

    身份优先用卡片正面条带哈希（_card_identity），拿不到才退回「位置 ±80px + 模板名」
    这套弱判据，并在标签行写 id=pos / id=card 让下游能分开算。
    """
    import shutil
    import tempfile
    from core import debug as dbg
    from core import sampler

    d = tempfile.mkdtemp(prefix="woa_wk_", dir=paths.tmp_dir())
    os.environ["WOA_SAMPLE"] = "1"
    os.environ["WOA_SAMPLE_DIR"] = d
    dbg.runtime_sample_reset()
    sampler.reset_for_test()

    def recs():
        p = os.path.join(d, "manifest.jsonl")
        if not os.path.exists(p):
            return []
        return [json.loads(l) for l in open(p, encoding="utf-8").read().splitlines() if l.strip()]

    try:
        # 0.96：既在灰区上界（会存样本）又刚好过阈值（会点）—— 弱标签要挂得上去
        b, _l = make_bot([{'landing_permitted.png'}],
                         scores={'landing_permitted.png': 0.96})
        b._current_task = {'type': 'approach', 'name': 'pending_approach.png',
                           'center': (1200, 300)}
        b.handle_approach_task()
        after_first = recs()
        b.handle_approach_task()          # 同一架、同一位置 -> reappeared
        after_second = recs()

        b2, _l2 = make_bot([{'landing_permitted.png'}],
                           scores={'landing_permitted.png': 0.96})
        b2._current_task = {'type': 'approach', 'name': 'pending_approach.png',
                            'center': (1200, 300)}
        b2.handle_approach_task()
        b2._current_task = {'type': 'approach', 'name': 'pending_approach.png',
                            'center': (1200, 700)}   # 差 400px：不是同一架
        b2.handle_approach_task()
        labels2 = [r for r in recs() if r.get("kind") == "label"]

        # ── 卡片正面哈希：位置一样但卡片换了，不算同一架 ──
        n3 = len(labels2)
        b3, _l3 = make_bot([{'landing_permitted.png'}],
                           scores={'landing_permitted.png': 0.96})
        b3._current_task = {'type': 'approach', 'name': 'pending_approach.png',
                            'center': (1200, 300), 'card': 'aaaaaaaaaaaa'}
        b3.handle_approach_task()
        b3.handle_approach_task()                 # 同一位置 + 同一张卡片正面
        same_card = [r for r in recs() if r.get("kind") == "label"][n3:]

        n4 = n3 + len(same_card)
        b4, _l4 = make_bot([{'landing_permitted.png'}],
                           scores={'landing_permitted.png': 0.96})
        b4._current_task = {'type': 'approach', 'name': 'pending_approach.png',
                            'center': (1200, 300), 'card': 'aaaaaaaaaaaa'}
        b4.handle_approach_task()
        b4._current_task = {'type': 'approach', 'name': 'pending_approach.png',
                            'center': (1200, 300), 'card': 'bbbbbbbbbbbb'}
        b4.handle_approach_task()                 # 位置撞了，但槽位被别的飞机补上
        other_card = [r for r in recs() if r.get("kind") == "label"][n4:]

        events = [r for r in after_first if r.get("kind") == "landing_match"]
        labels = [r for r in after_second if r.get("kind") == "label"]
        ok = (len(events) == 1 and len(labels) == 1
              and labels[0]["downstream"] == "reappeared"
              and labels[0]["event_id"] == events[0]["event_id"]
              and labels[0].get("id") == "pos"     # 没哈希时退回老口径，并标明
              and len(labels2) == 1)               # b2 那一轮不该新增标签
        ok = ok and len(same_card) == 1 and same_card[0].get("id") == "card"
        ok = ok and not other_card
        return ok, {"事件": len(events), "标签": labels, "换一架之后标签数": len(labels2),
                    "同卡片id": [r.get("id") for r in same_card],
                    "换了卡片还新增的标签": other_card}
    finally:
        os.environ.pop("WOA_SAMPLE", None)
        os.environ.pop("WOA_SAMPLE_DIR", None)
        dbg.runtime_sample_reset()
        shutil.rmtree(d, ignore_errors=True)


def case_card_identity():
    """卡片条带哈希：只对那一条带有反应，别处的像素变化不该改身份。

    真机依据（2026-10-11）：同一列连拍三帧 14 个 64px 窗口零差异；同一帧内 7 张
    卡片 7/7 互不相同。这里把这两条钉成可重跑的断言。
    """
    b, _logs = make_bot([set()])
    f1 = np.zeros((900, 1600, 3), np.uint8)
    c = (1440, 300)                       # 列表里某张卡片的中心
    top = 300 - b.UNASSIGNED_CARD_TOP_DY
    f1[top:top + 64, 1355:1512] = 40
    h1 = b._card_identity(f1, c)
    same = b._card_identity(f1.copy(), c)
    f2 = f1.copy()
    f2[:, 100:200] = 200                  # 条带以外：地图、别的面板……都不该影响
    h2 = b._card_identity(f2, c)
    f3 = f1.copy()
    f3[top:top + 64, 1400:1420] = 200     # 条带以内换了字（别的飞机补进同一槽位）
    h3 = b._card_identity(f3, c)
    narrow = b._card_identity(np.zeros((900, 1280, 3), np.uint8), c)
    none = b._card_identity(None, c)
    ok = (h1 and same == h1 and h2 == h1 and h3 != h1
          and narrow is None and none is None)
    return ok, {"稳定": same == h1, "条带外无反应": h2 == h1,
                "换了卡片就变": h3 != h1, "窄帧=None": narrow is None,
                "无帧=None": none is None}


def case_positive_sample():
    """带外的真值也要有样本：每 40 次命中抽 1 张存正样本。

    真「落地许可」今天打到 0.997，在灰区上界 0.96 之外 —— 只按灰区存的话数据集
    里一个正样本都没有，召回侧是空的，曲线就白建了。
    """
    import shutil
    import tempfile
    from core import debug as dbg
    from core import sampler

    d = tempfile.mkdtemp(prefix="woa_pos_", dir=paths.tmp_dir())
    os.environ["WOA_SAMPLE"] = "1"
    os.environ["WOA_SAMPLE_DIR"] = d
    dbg.runtime_sample_reset()
    sampler.reset_for_test()

    def crops():
        out = []
        for base, _dd, fs in os.walk(d):
            out += [os.path.join(base, f) for f in fs if f.endswith(".png")]
        return out

    def recs():
        p = os.path.join(d, "manifest.jsonl")
        if not os.path.exists(p):
            return []
        return [json.loads(l) for l in open(p, encoding="utf-8").read().splitlines() if l.strip()]

    try:
        # 连打 40 次真值（0.997，带外）：只该被抽中 1 次。
        # 每轮换一张不同的画面 —— 内容去重之后像素相同的第二张本来就该丢，
        # 不换帧的话测的就不是"抽样"而是"去重"了。
        global FRAME
        keep = FRAME
        for i in range(40):
            FRAME = np.full((900, 1600, 3), (i * 3) % 250, np.uint8)
            b, _l = make_bot([{'landing_permitted.png'}],
                             scores={'landing_permitted.png': 0.997})
            b.handle_approach_task()
        FRAME = keep
        n40 = len(crops())
        pos = [r for r in recs() if r.get("reason") == "positive_sample"]
        gray = [r for r in recs() if r.get("reason") == "gray_zone"]
        ok1 = n40 == 1 and len(pos) == 1 and not gray and pos[0]["verdict"] == "hit"

        # 第 41~80 次应当抽中下一个
        for i in range(40, 80):
            FRAME = np.full((900, 1600, 3), (i * 3) % 250, np.uint8)
            b, _l = make_bot([{'landing_permitted.png'}],
                             scores={'landing_permitted.png': 0.997})
            b.handle_approach_task()
        FRAME = keep
        ok2 = len(crops()) == 2 and len(recs()) == 2

        # 条数上限：已经存了 2 张，把上限压到 2 之后连带内分数也不该再写。
        # 必须走 handle_approach_task —— 直接调 _landing_match 会绕过取帧，
        # 假 adb 的"这一帧有什么"还没被推进，拿到的是 0.42 而不是 0.902。
        sampler.DAY_CAP = 2
        FRAME = np.full((900, 1600, 3), 7, np.uint8)
        b, _l = make_bot([{'landing_permitted.png'}],
                         scores={'landing_permitted.png': 0.902})   # 带内，必然要存
        b.handle_approach_task()
        FRAME = keep
        st = sampler.stats()
        ok3 = len(crops()) == 2 and st.get("day_cap", 0) >= 1
        sampler.DAY_CAP = 1500
        return ok1 and ok2 and ok3, {"40 次后": n40, "80 次后": len(crops()),
                                     "正样本记录": pos[0] if pos else None,
                                     "压上限后": (len(crops()), st.get("day_cap", 0))}
    finally:
        os.environ.pop("WOA_SAMPLE", None)
        os.environ.pop("WOA_SAMPLE_DIR", None)
        dbg.runtime_sample_reset()
        sampler.reset_for_test()
        shutil.rmtree(d, ignore_errors=True)


def case_hit_only_line():
    """带外命中（0.997，不存裁片）也要有一行事件，标签才挂得上。

    这正是真机上 0 条标签的成因：原先只在"这次恰好存了裁片"时才挂待判事件。
    """
    import shutil
    import tempfile
    from core import debug as dbg
    from core import sampler

    d = tempfile.mkdtemp(prefix="woa_ho_", dir=paths.tmp_dir())
    os.environ["WOA_SAMPLE"] = "1"
    os.environ["WOA_SAMPLE_DIR"] = d
    dbg.runtime_sample_reset()
    sampler.reset_for_test()

    def recs():
        p = os.path.join(d, "manifest.jsonl")
        if not os.path.exists(p):
            return []
        return [json.loads(l) for l in open(p, encoding="utf-8").read().splitlines() if l.strip()]

    def pngs():
        return [f for _b, _dd, fs in os.walk(d) for f in fs if f.endswith(".png")]

    try:
        b, _l = make_bot([{'landing_permitted.png'}],
                         scores={'landing_permitted.png': 0.997})
        b._current_task = {'type': 'approach', 'name': 'pending_approach.png',
                           'center': (1200, 300)}
        b.handle_approach_task()          # 命中，但带外 -> 不该有裁片
        ev_only = [r for r in recs() if r.get("kind") == "landing_match"]
        no_crop = all(r.get("crop") is None for r in ev_only)
        b.handle_approach_task()          # 同一架回来 -> reappeared
        labels = [r for r in recs() if r.get("kind") == "label"]
        ok = (len(pngs()) == 0 and len(ev_only) == 1
              and ev_only[0]["reason"] == "hit_only" and no_crop
              and len(labels) == 1
              and labels[0]["event_id"] == ev_only[0]["event_id"])
        return ok, {"裁片数": len(pngs()), "事件": ev_only, "标签": labels}
    finally:
        os.environ.pop("WOA_SAMPLE", None)
        os.environ.pop("WOA_SAMPLE_DIR", None)
        dbg.runtime_sample_reset()
        sampler.reset_for_test()
        shutil.rmtree(d, ignore_errors=True)


def case_content_dedupe():
    """同一种画面连打 5 次只该留 HASH_QUOTA 张 —— 这是巡检查出来的真 bug。

    原先按 (tag, 分数, 中心) + 8 秒去重，而那个假阳性按钮每次像素都一样，
    结果 117 张裁片里 113 张字节完全相同，1500 条日预算全灌给同一张脸。
    """
    import shutil
    import tempfile
    from core import debug as dbg
    from core import sampler

    d = tempfile.mkdtemp(prefix="woa_dd_", dir=paths.tmp_dir())
    os.environ["WOA_SAMPLE"] = "1"
    os.environ["WOA_SAMPLE_DIR"] = d
    dbg.runtime_sample_reset()
    sampler.reset_for_test()

    def pngs():
        return [f for _b, _dd, fs in os.walk(d) for f in fs if f.endswith(".png")]

    try:
        # 每次都新建 bot：绕开任何"同一实例"的状态，只留内容哈希这一道闸
        for _ in range(5):
            b, _l = make_bot([{'landing_permitted.png'}],
                             scores={'landing_permitted.png': 0.895})
            b.handle_approach_task()
        n_same = len(pngs())
        # 换一种画面（把帧涂白）应当能再存 —— 配额是按"画面"算的，不是按全局算
        global FRAME
        keep = FRAME
        FRAME = np.full((900, 1600, 3), 255, np.uint8)
        try:
            b2, _l2 = make_bot([{'landing_permitted.png'}],
                               scores={'landing_permitted.png': 0.895})
            b2.handle_approach_task()
        finally:
            FRAME = keep
        n_diff = len(pngs())
        st = sampler.stats()
        q = sampler.HASH_QUOTA
        ok = (n_same == q and n_diff == 2 * q and st.get("duplicate", 0) >= 3)
        return ok, {"同画面 5 次 ->": n_same, "换画面 1 次 ->": n_diff,
                    "HASH_QUOTA": q, "duplicate 计数": st.get("duplicate")}
    finally:
        os.environ.pop("WOA_SAMPLE", None)
        os.environ.pop("WOA_SAMPLE_DIR", None)
        dbg.runtime_sample_reset()
        sampler.reset_for_test()
        shutil.rmtree(d, ignore_errors=True)


def case_settle_sim():
    """label 行的 settle_sim：点那一下的帧 vs 稳定后的帧，画面到底动没动。

    这是把"点击生效没有"从「位置 ±80px + 60 秒」的猜测变成画面证据的一步。
    三条都要成立：同帧≈1、换了帧明显低、拿不到帧时是 None（不许拿 0 冒充"很不像"）。
    """
    import shutil
    import tempfile
    from core import debug as dbg
    from core import sampler

    d = tempfile.mkdtemp(prefix="woa_settle_", dir=paths.tmp_dir())
    os.environ["WOA_SAMPLE"] = "1"
    os.environ["WOA_SAMPLE_DIR"] = d
    dbg.runtime_sample_reset()
    sampler.reset_for_test()

    def labels():
        p = os.path.join(d, "manifest.jsonl")
        if not os.path.exists(p):
            return []
        return [json.loads(l) for l in open(p, encoding="utf-8").read().splitlines()
                if l.strip() and json.loads(l).get("kind") == "label"]

    def run(frame_at_arm, thumb_at_resolve):
        b, _logs = make_bot([{'landing_permitted.png'}],
                            scores={'landing_permitted.png': 0.97})
        b._current_task = {'type': 'approach', 'name': 'pending_approach.png',
                           'center': (1200, 300), 'card': 'cccccccccccc'}
        b._last_match_score = 0.97
        b._last_sample_event = None
        b._arm_landing_label("C", frame_at_arm)
        b._last_thumb = thumb_at_resolve
        b._current_task = {'type': 'approach', 'name': 'pending_approach.png',
                           'center': (1200, 300), 'card': 'cccccccccccc'}
        b._resolve_landing_label()
        got = labels()
        return got[-1] if got else None

    SAME = np.full((900, 1600, 3), 90, np.uint8)
    SAME[100:200, 100:400] = 200
    OTHER = np.full((900, 1600, 3), 90, np.uint8)
    OTHER[300:700, 200:1400] = 5
    from core.stability import thumbnail as _t
    try:
        l1 = run(SAME, _t(SAME))
        l2 = run(SAME, _t(OTHER))
        l3 = run(SAME, None)
        ok = (l1 and l2 and l3 is not None
              and l1.get("settle_sim") is not None and l1["settle_sim"] > 0.99
              and l2.get("settle_sim") is not None and l2["settle_sim"] < 0.9
              and l3.get("settle_sim") is None
              and l3.get("downstream") == "reappeared")
        return ok, {"同帧": (l1 or {}).get("settle_sim"),
                    "换了帧": (l2 or {}).get("settle_sim"),
                    "无缩略图": (l3 or {}).get("settle_sim"),
                    "仍算 reappeared": (l3 or {}).get("downstream")}
    finally:
        os.environ.pop("WOA_SAMPLE", None)
        os.environ.pop("WOA_SAMPLE_DIR", None)
        dbg.runtime_sample_reset()
        shutil.rmtree(d, ignore_errors=True)


def main():
    checks = [("出口 C 写了「点击降落 (C)」", lambda: case('C')),
              ("点完确认后出现的落地许可走 C 且不白烧", lambda: case('B1', max_frames=3)),
              ("三横线(main_interface)可见不等于窗口关闭", case_main_interface_not_window_close),
              ("详情卡背景真关闭才走干净退出", case_detail_closed_returns_cleanly),
              ("没点到就不许写（正对照）", case_no_button_logs_timeout),
              ("确认 0.8952 不算降落", lambda: case_impostor_rejected(0.8952, False)),
              ("推出许可 0.9494 不算降落（旧 0.93 会放过）",
               lambda: case_impostor_rejected(0.9494, False)),
              ("真值 0.9973 仍算降落", lambda: case_impostor_rejected(0.9973, True)),
              ("灰区才存裁片（0.902 存 / 0.982 不存 / 重复不存）", case_gray_zone),
              ("同一种画面连打 5 次只留 HASH_QUOTA 张", case_content_dedupe),
              ("弱标签 reappeared（同一架回来才算）", case_weak_label),
              ("label 行的 settle_sim（同帧高／换帧低／无帧 None）", case_settle_sim),
              ("卡片条带哈希只认那条带", case_card_identity),
              ("带外命中也有事件行（0 裁片仍能挂标签）", case_hit_only_line),
              ("带外正样本按 1/40 抽样 + 条数上限", case_positive_sample),
              ("分配机位后重新起算预算", case_deadline_rearmed_after_assign)]
    bad = 0
    for name, fn in checks:
        ok, info = fn()
        print("%-34s %s  %s" % (name, "PASS" if ok else "FAIL", info))
        bad += 0 if ok else 1
    print("failed=%d" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""地勤/花费 OCR 的回退阶梯要有闸。

实测：成功读 9ms（第一个候选就 return），失败读要跑满 6 个外层区 × 每个内部 6 个
候选 × ~10 个二值化变体 × ~11 个数字模板 = 2.63 秒。真帧上把读取区故意偏移 40px
也只要第 1 个候选就救得回来（累计 835ms），所以失败时那五六个外层区全是白工 ——
而短缺模式下检查节奏本来就是 0.6 秒，一次 2.63 秒会把节奏顶死。

这里用假时钟把"每个外层区约 0.44 秒"变成可断言的量。
跑法：python bridge/test_ocr_budget.py（非零退出码 = 用例失败）
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
import main_adb as MA  # noqa: E402
import fake_clock  # noqa: E402  假时钟要打进方法所在的每个模块
from main_adb import WoaBot  # noqa: E402

PER_REGION = 0.44          # 实测 2.63s / 6 个外层区


class FakeTime(object):
    def __init__(self):
        self.t = 1000.0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s


class FakeOcr(object):
    def __init__(self, yields, per=PER_REGION):
        self.calls = 0
        self.yields = yields      # None = 永远读不到；'42/67' = 第一个候选就成
        self.per = per            # 假耗时：调它才能分别演「被闸掐掉」和「六个区全跑完」
        self.screens = []         # 每次拿到的是不是调用方那一帧

    def recognize_number(self, region, mode='global', screen_image=None):
        self.calls += 1
        self.screens.append(screen_image)
        _ft.sleep(self.per)
        if isinstance(self.yields, list):        # 按区给不同结果，用来演「闸后才读得出」
            return self.yields[min(self.calls - 1, len(self.yields) - 1)]
        return self.yields

    def parse_staff_count(self, text):
        return (42, 67, 25) if text else None

    def parse_cost(self, text):
        return 12 if text else None


_ft = None
fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def staff_read(yields):
    global _ft
    _ft = FakeTime()
    with fake_clock.patched(_ft):
        b = WoaBot(log_callback=lambda m: None, config_callback=None, instance_id=1)
        b.ocr = FakeOcr(yields)
        return b.check_global_staff(screen_image=object()), b.ocr.calls, _ft.t - 1000.0


print("--- 失败读：必须提前收手")
val, calls, spent = staff_read(None)
check(val is None, "读不到就返回 None（%r）" % (val,))
check(calls < 6, "外层区没被跑满：用了 %d 个（闸前是 6 个）" % calls)
check(spent <= 1.4, "整次读取花 %.2fs（闸前 2.63s）" % spent)

print("--- 成功读：闸不许影响它")
val2, calls2, spent2 = staff_read('42/67')
check(val2 == 25, "照样读出 25（得到 %r）" % (val2,))
check(calls2 == 1, "第一个候选就返回，只调 1 次（实际 %d 次）" % calls2)
check(spent2 < 0.5, "成功路径只花 %.2fs" % spent2)


def cost_read(yields, per, screen_image=None):
    """驱动 _read_task_cost，把日志收下来 —— 失败时必须能分型。"""
    global _ft
    _ft = FakeTime()
    logs = []
    with fake_clock.patched(_ft):
        b = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None,
                   instance_id=1)
        b.ocr = FakeOcr(yields, per=per)
        got = b._read_task_cost(screen_image=screen_image)
        return got, b.ocr.calls, [l for l in logs if '读取花费失败' in l], b.ocr.screens


print("--- 花费读：成功不该说话")
c1, cc1, cl1, _s1 = cost_read('12', PER_REGION)
check(c1 == 12, "读出 12（得到 %r）" % (c1,))
check(cc1 == 1, "第一个候选就返回（实际 %d 次）" % cc1)
check(not cl1, "成功时不许有失败日志：%r" % (cl1,))

print("--- 花费读：慢 = 闸内未跑完")
c2, cc2, cl2, _s2 = cost_read(None, PER_REGION)
check(c2 is None, "读不到返回 None")
check(cc2 < 6, "外层区没被跑满：%d 个" % cc2)
check(len(cl2) == 1 and '闸内未跑完' in cl2[0],
      "日志要说是被闸掐掉的：%r" % (cl2,))

print("--- 花费读：快而全落空 = 真读不出")
c3, cc3, cl3, _s3 = cost_read(None, 0.0)
check(c3 is None, "读不到返回 None")
check(cc3 == 6, "六个区全跑完：%d 个" % cc3)
check(len(cl3) == 1 and '全部候选落空' in cl3[0],
      "日志要说是全落空，不能和被掐掉混：%r" % (cl3,))

print("--- 花费读：调用方给的帧必须传到每一个区")
FRAME_SENTINEL = object()
c4, cc4, cl4, screens4 = cost_read(None, 0.0, screen_image=FRAME_SENTINEL)
check(cc4 == 6, "六个区都跑到了：%d 次" % cc4)
check(len(screens4) == cc4 and all(s is FRAME_SENTINEL for s in screens4),
      "每个区都拿到调用方那一帧（拿到 %r）" % (
          [None if s is None else 'other' for s in screens4],))
check(screens4 and screens4[0] is not None,
      "不许退回 None —— None 就等于让 OCR 自己每个区去截一屏")

print("--- 合理性闸：分母被并进杂点时不许把 646 当成可用人数")
# 真机 10-17 00:58:43 可用地勤 6 -> 646 -> 6：数字模板多吞一位，parse_staff_count 把
# '/' 后面所有数字并成一个数（'68/714' → 总数 714 → 可用 646），这个数直接进了判定。
from simple_ocr import SimpleOCR as _ROcr  # noqa: E402


class RealParseOcr(FakeOcr):
    """换成引擎里那份真解析器 —— FakeOcr 永远交回 (42,67,25)，演不出 714。"""

    def parse_staff_count(self, text):
        return _ROcr.parse_staff_count(None, text)


class NoShadow(object):
    def available(self):
        return False


def staff_gate(yields):
    global _ft
    _ft = FakeTime()
    logs = []
    with fake_clock.patched(_ft):
        b = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None,
                   instance_id=1)
        b.ocr = RealParseOcr(yields, per=0.0)
        b.textocr = NoShadow()          # 影子关掉，别把两件事混在一个用例里
        got = b.check_global_staff(screen_image=object())
        return got, b.ocr.calls, [l for l in logs if "地勤读数可疑" in l], \
            b.consecutive_timeout_count


check(_ROcr.parse_staff_count(None, "68/714") == (68, 714, 646),
      "先坐实旧解析器确实交回 646，否则这个用例没有反证：%r"
      % (_ROcr.parse_staff_count(None, "68/714"),))
g1, gc1, gl1, gw1 = staff_gate(["68/714", "68/71"])
check(g1 == 3, "第一个区那个可疑读数要被拦下、换区后读出 3（实得 %r）" % (g1,))
check(gc1 == 2, "确实换了下一个区（调 %d 次）" % gc1)
check(len(gl1) == 1 and "646" in gl1[0] and "714" in gl1[0],
      "拦下来必须写日志带数字，不许静默：%r" % (gl1,))
# 写这条日志时踩到过：log() 把任何含 ⚠️ 的行计入防卡死的连续告警数，
# 一条读数体检行不该有资格触发紧急领奖恢复，所以标记用 🔬。
check(gw1 == 0, "可疑读数不许计入防卡死告警数（实得 %r）" % (gw1,))
g2, gc2, gl2, _gw2 = staff_gate("68/71")
check(g2 == 3 and gc2 == 1 and not gl2,
      "正常读数不受影响：值 %r 调 %d 次 日志 %r" % (g2, gc2, gl2))
g3, gc3, gl3, _gw3 = staff_gate(["68/714", "68/714"])
check(g3 is None and len(gl3) == 6,
      "六个区全是可疑读数时宁可返回 None（值 %r 日志 %d 条）" % (g3, len(gl3)))

print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)

# -*- coding: utf-8 -*-
"""T8 轮转的切换动作与接线（全部不碰设备、不碰模型）。

规格要的五条逐条对上：
  · 进选择页 → 滚到目标 → 点卡片 → 左栏确认 → 点「开始」→ 回主界面读徽章
  · 确认失败重试 1 次，再失败就跳过本段（不许原地重试到把整晚耗光）
  · 左栏不是目标机场时**绝不点「开始」**：点错一次就是 6~30s 的进场加一个错机场
  · 没装 OCR 的机器上轮转完全不动作（认不出也确认不了，就没有"切成功了"这件事）
  · airport_rotation / airport_rotation_enabled 两键的分类照实测写，不照规格"大概
    要重启"抄 —— 实测是 applied，理由写在 §10

三段反证，缺一段上面那些断言就是写给空气的：
  §2  固定行顶（121 整数倍）vs 亮字带切行 —— 滚 521px 之后前者读不到目标
  §7  暂停中途：真版本收手、没有暂停闸的那版还一路滑一路点
  §10 同配置重放：真版本不动计划对象、naive 每次重建就等于每次清零计时

跑法：python bridge/test_airport_switch.py（非零退出码 = 用例失败）
"""
import ast
import inspect
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import engine_source as ES  # noqa: E402  源码闸的引擎代码读取器
sys.path.insert(0, os.path.join(ROOT, "engine"))

import engine_glue as glue            # noqa: E402
from core import airport_id as AI     # noqa: E402
from main_adb import WoaBot           # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


# ── 合成帧：把"这一行是哪个机场"编码进亮度值，好在不引入模型的前提下只测几何 ──

_X0, _X1 = AI.LIST_CODE_X
ROW_H = 21                    # findings §6：卡内三字码行高实测 21
VALUE_OF = {}                 # 三字码 → 亮度值（一个码一个值，跨帧必须稳定）


def mark_value(code):
    """给三字码分配一个 >195 的亮度值。

    刻意按码分配、不按行号分配：按行号的话同一个值会在两张帧上代表两个机场，
    第二张帧建好之后第一张就读成别的码了 —— 那不是测几何，是测我的记账顺序。
    """
    if code not in VALUE_OF:
        v = 196 + len(VALUE_OF)
        if v > 255:
            raise AssertionError("合成码太多，亮度值不够用")
        VALUE_OF[code] = v
    return VALUE_OF[code]


def list_frame(rows):
    """rows = [(行顶 y, 三字码)]，每行画一条 21px 高的白字带。"""
    im = np.zeros((900, 1600, 3), np.uint8)
    for y, code in rows:
        im[y:y + ROW_H, _X0:_X1] = mark_value(code)
    return im


def left_card_frame(disc_y=None):
    """选择页左栏：只画国旗圆盘（实测 21×22，x 起点 30）。圆盘不在就没有大字。"""
    im = np.zeros((900, 1600, 3), np.uint8)
    if disc_y is not None:
        im[disc_y:disc_y + 22, 30:51] = (0, 0, 255)      # 纯红：S=255、V=255
    return im


class RowOcr(object):
    """假 rec：read() 按裁片第一像素回码，read_text() 按帧 id 回文本。

    为什么用像素而不是 id：`read_list_codes` 是现切 `frame[top:bot, x0:x1]`，切片每次
    都是新对象、id 对不上；"这一行的亮度就是它的身份"能同时钉住『读到第几行』和
    『读出什么码』。本文件测几何，不测识别力。
    """

    def __init__(self, by_frame=None, left=None, ok=True):
        self.by_frame = by_frame or {}
        self.left = left or {}                 # id(帧) → 左栏大字
        self.ok = ok
        self.reads = []                        # 每次喂进去的裁片 (h, w)
        self.text_rois = []
        self.text_pads = []

    def available(self):
        return self.ok

    def read(self, img, do_trim=None):
        if img is None or not getattr(img, "shape", None) or img.size == 0:
            return "", 0.0
        self.reads.append((int(img.shape[0]), int(img.shape[1])))
        inv = {v: k for k, v in VALUE_OF.items()}
        code = inv.get(int(img[0, 0, 0]))
        # 读不成就交回 "z"（两个字母都不到）—— 必须被 CODE_RE 挡掉，不许当成码进表
        return (code or "z"), (0.99 if code else 0.10)

    def read_text(self, frame, roi, pad=6, do_trim=True):
        self.text_rois.append(roi)
        self.text_pads.append(pad)
        if frame is not None and id(frame) in self.left:
            return self.left[id(frame)], 1.0
        return self.by_frame.get(id(frame), ""), 0.99


class FakeAdb(object):
    def __init__(self, screens, tpl=None):
        """screens 依次交出（用完停在最后一张）；tpl: 模板名 → 命中队列。

        队列只剩一个元素时**不弹出**，等于"这颗模板每次都在这"；要演"第一下没有、
        第二下有"就给两个元素。返回的是 ROI 内坐标，偏移由被测代码自己加 —— 这正是
        要点名核对的那一步：findings §2/§3 的每颗按钮都是按全屏坐标量的。
        """
        self.screens = list(screens)
        self.i = 0
        self.tpl = {k: list(v) for k, v in (tpl or {}).items()}
        self.clicks = []
        self.swipes = []

    def _screen(self):
        s = self.screens[min(self.i, len(self.screens) - 1)]
        self.i += 1
        return s

    def get_screenshot(self, force_method=None):
        return self._screen()

    def get_screenshot_cached(self, max_age_ms=50):
        return self._screen()

    def locate_image(self, path, confidence=0.8, screen_image=None):
        q = self.tpl.get(os.path.basename(path))
        if not q:
            return None
        return q[0] if len(q) == 1 else q.pop(0)

    def locate_image_scored(self, path, confidence=0.8, screen_image=None):
        # 失败日志会去问"最高分多少"，假机也得答得上来（命中=0.99，没命中=读不出）
        q = self.tpl.get(os.path.basename(path))
        if not q:
            return 0.0, None
        return 0.99, (q[0] if len(q) == 1 else q[0])

    def click(self, x, y, random_offset=5):
        self.clicks.append((int(x), int(y)))

    def swipe(self, x1, y1, x2, y2, duration_ms=1000):
        self.swipes.append((x1, y1, x2, y2, duration_ms))


TPL = {"main_interface.png": [(27, 22)],        # REGION_MAIN_ANCHOR=(30,30) → 点到 (57,52)
       "change_airport.png": [(1039, 312)],     # 全屏搜，命中即全屏坐标
       "first_start_2.png": [(173, 57)],        # AIRPORT_START_ROI=(20,760) → 点到 (193,817)
       "back.png": [(56, 53)],                  # 选择页返回箭头（findings §2 实测中心）
       "game_start.png": [(160, 70)]}           # 标题页「开始」：框 (640,770) → 全屏 (800,840)

MAIN = np.zeros((900, 1600, 3), np.uint8)       # 主界面帧（内容不重要，认 id 用）
START = np.zeros((900, 1600, 3), np.uint8)
BADGE = np.zeros((900, 1600, 3), np.uint8)      # 回主界面之后那一张，徽章要读成目标码
LEFT = left_card_frame(disc_y=450)

# findings §8：一次 swipe 推 521px（4.29 格），所以滚完之后行顶不再是 121 的整数倍
# —— HKG 实测就停在行顶 544。第一张按 §3 量到的行顶格（121 的整数倍）画，
# 首尾那两条被面板边缘切掉、本来就读不全，所以只画完整可见的 7 行。
PAGE1 = [(121 * (i + 1), c) for i, c in enumerate(
    ["INN", "BRI", "PRG", "IAD", "NGO", "SAN", "MCT"])]
PAGE2 = [(60, "SCL"), (181, "SYD"), (544, "HKG"), (665, "ZRH")]
F1, F2 = list_frame(PAGE1), list_frame(PAGE2)
# 2026-10-18 真机量到的两个视口（switch_diag.py 直接读出来的行心）：
#   列表顶 = INN@41 BRI@162 PRG@282 IAD@406 NGO@526 SAN@648 MCT@767
#   列表底 = BKK@65 MSY@187 GRU@308 HKG@551 ZRH@672 CNN@794
# 底视口这张不是编的：真机第一次跑 _switch_airport 就停在它上面找 INN，找不到。
PAGE_BOTTOM = [(55, "BKK"), (177, "MSY"), (298, "GRU"),
               (541, "HKG"), (662, "ZRH"), (784, "CNN")]
F_BOT = list_frame(PAGE_BOTTOM)
# 真机列表顶部那一帧的行心（同上，switch_diag.py 读出来的）：INN@41 BRI@162 ...
PAGE_TOP = [(31, "INN"), (152, "BRI"), (272, "PRG"), (396, "IAD"),
              (516, "NGO"), (638, "SAN"), (757, "MCT")]
F_TOP = list_frame(PAGE_TOP)


def mkbot(screens, ocr, logs, tpl=None):
    b = WoaBot(log_callback=lambda m: logs.append(m), config_callback=None,
               instance_id=1)
    b.running = True
    b.paused = False
    b.sleep = lambda s: None
    b.adb = FakeAdb(screens, tpl if tpl is not None else TPL)
    b.textocr = ocr
    b.airport_callback = lambda code, prev: {}
    return b


def full_bot(logs, target="HKG", screens=None):
    """一路顺到底的那台假机：先回顶（读两次 F1）→ 往下滑一屏 → F_BOT 找到 target
    → 点卡片 → 左栏对 → 点开始 → 徽章对。"""
    ocr = RowOcr(by_frame={id(BADGE): target}, left={id(LEFT): target})
    return mkbot(screens if screens is not None
                 else [MAIN, MAIN, F1, F1, F1, F_BOT, LEFT, START, MAIN, BADGE],
                 ocr, logs)


print("=== 1) code_row_bands：按亮字带切行，高度窗口照真行（21px）定")
check(AI.code_row_bands(F1) == [(y, y + ROW_H) for y, _c in PAGE1],
      "完整可见的七行原样切出（实得 %r）" % (AI.code_row_bands(F1),))
check(AI.code_row_bands(F2) == [(y, y + ROW_H) for y, _c in PAGE2],
      "滚过的第二张照样逐行切出（实得 %r）" % (AI.code_row_bands(F2),))
blank = np.zeros((900, 1600, 3), np.uint8)
check(AI.code_row_bands(blank) == [] and AI.code_row_bands(None) == [],
      "空画面/没有画面都是 0 行，不抛")
edge = np.zeros((900, 1600, 3), np.uint8)
edge[300:308, _X0:_X1] = 255          # 8px：被上下边缘切到的半行
edge[400:470, _X0:_X1] = 255          # 70px：两行粘连或别的大块
check(AI.code_row_bands(edge) == [], "半行和粘连块都不算一行（实得 %r）"
      % (AI.code_row_bands(edge),))
outside = np.zeros((900, 1600, 3), np.uint8)
outside[5:26, _X0:_X1] = 255          # 列表 ROI（y 从 31 起）之外的白字
check(AI.code_row_bands(outside) == [],
      "列表框外的白字不许当成一行 —— 顶部徽章那一行就在同一列 x 上")

print("=== 2) 反证：固定行顶（121 的整数倍）在滚过 521px 之后读不到目标")


def naive_fixed_rows(im, target):
    """最容易先写出来的那一版：行顶写死 0/121/243/...（codes_track.py 当初的假设）。"""
    for y in [0, 121, 243, 364, 486, 607, 729, 850]:
        crop = im[y:y + ROW_H, _X0:_X1]
        if crop.size and VALUE_OF.get(target) == int(crop[0, 0, 0]):
            return y + ROW_H // 2
    return None


check(naive_fixed_rows(F1, "INN") == 121 + ROW_H // 2,
      "没滚过的第一张，固定行顶读得到 INN（行顶 121）—— naive 不是永远错，这样才有对照")
check(naive_fixed_rows(F2, "HKG") is None,
      "同一张第二页上固定行顶读不到 HKG（它在行顶 544，不是 121 的整数倍）")
codes2 = AI.read_list_codes(RowOcr(), F2)
check(AI.find_list_row(codes2, "HKG") == 554,
      "亮字带读法在同一张帧上给出 554 = 544 + 21//2（实得 %r）"
      % AI.find_list_row(codes2, "HKG"))
check([c for c, _t, _b, _f in codes2] == ["SCL", "SYD", "HKG", "ZRH"],
      "行序按 y 从浅到深（实得 %r）" % ([c for c, _t, _b, _f in codes2],))
o = RowOcr()
AI.read_list_codes(o, F2)
check(o.reads == [(ROW_H, _X1 - _X0)] * 4,
      "每行只喂 21×92 的裁片，不做整屏 det（实得 %r）" % (o.reads,))
noise = np.zeros((900, 1600, 3), np.uint8)
noise[100:121, _X0:_X1] = 255         # 一条没登记过身份的白字带
check(AI.read_list_codes(RowOcr(), noise) == [],
      "读不成 3 个大写字母的行要被丢掉（实得 %r）"
      % (AI.read_list_codes(RowOcr(), noise),))
check(AI.read_list_codes(None, F2) == [] and AI.read_list_codes(RowOcr(), None) == [],
      "没有 ocr / 没有帧都不许抛")
check(AI.find_list_row([], "HKG") is None and AI.find_list_row(None, "HKG") is None,
      "空结果找不着")

print("=== 3) flag_center + read_left_card：圆盘定 y，pad 只许给 0")
cy = AI.flag_center(LEFT)
check(cy is not None and abs(cy - 461.0) < 1.5, "21×22 圆盘中心 y 应≈461（实得 %r）" % cy)
check(AI.flag_center(blank) is None, "没有圆盘返回 None，不猜一个 y")
lo = RowOcr(left={id(LEFT): "HKG"})
code, conf = AI.read_left_card(lo, LEFT)
check((code, conf) == ("HKG", 1.0), "左栏大字读得出来（实得 %r/%r）" % (code, conf))
check(lo.text_rois == [(61, int(round(cy)) - 13, 48, 28)] and lo.text_pads == [0],
      "必须按 (61, 旗心-13, 48, 28) + pad=0 读 —— pad 一外扩就吃到 x110 起的城市名"
      "（实得 roi=%r pad=%r）" % (lo.text_rois, lo.text_pads))
check(AI.read_left_card(RowOcr(), left_card_frame(None)) == (None, 0.0),
      "没圆盘时报 (None, 0.0)，不硬读一个固定 ROI")
check(AI.read_left_card(None, LEFT) == (None, 0.0) and AI.read_left_card(lo, None)[0] is None,
      "没有 ocr / 没有帧也不抛")
# 手册里那两个"看起来都对"的固定 ROI：ZRH 版码在 380..406、HKG 版在 450..476
im_z = left_card_frame(disc_y=369)      # 圆盘 369..390 → 圆心 379.5 → 码 366..394 ≈ 380..406
check(AI.flag_center(im_z) is not None and
      AI.read_left_card(RowOcr(left={id(im_z): "ZRH"}), im_z)[1] == 1.0,
      "同一套判据在位移 70px 的另一版卡片上照样找到码（圆盘 y=369）")

print("=== 3b) 三色旗把圆盘切成两条的时候：逐行试读要接住（2026-10-18 真机 INN 实测）")


def left_card_tricolor(code_y, disc_top=450):
    """奥地利旗那种红-白-红：中间那道白 S≈0，圆盘的连通块只剩上下两条 21×7。"""
    im = np.zeros((900, 1600, 3), np.uint8)
    im[disc_top:disc_top + 7, 41:62] = (0, 0, 255)
    im[disc_top + 14:disc_top + 21, 41:62] = (0, 0, 255)
    im[code_y:code_y + 18, 61:109] = 255          # 大字码那一行（真帧实测高 18）
    return im


tri = left_card_tricolor(461)
check(AI.flag_center(tri) is None,
      "被白条切开的圆盘够不上 14..30 的高度窗口 —— 圆盘这条路就该报没找到")
tocr = RowOcr(left={id(tri): "INN"})
code, conf = AI.read_left_card(tocr, tri)
check((code, conf) == ("INN", 1.0),
      "圆盘给不出时逐行试读要接住（实得 %r/%r，roi=%r）" % (code, conf, tocr.text_rois))
check(tocr.text_pads and all(p == 0 for p in tocr.text_pads),
      "退路也一律 pad=0（外扩就吃到 x110 的城市名）")
check(AI.left_code_bands(tri) == [(461, 479)],
      "左栏那一列的候选带（实得 %r）" % (AI.left_code_bands(tri),))
# 只有星星、没有大字码的卡片：不能把星星读成码
stars = np.zeros((900, 1600, 3), np.uint8)
stars[487:502, 61:109] = 255
sres = AI.read_left_card(RowOcr(left={id(stars): "女女"}), stars)
check(sres[0] is None,
      "星星那一行读成 '女女' 也不许当成三字码交出去（实得 %r）" % (sres,))
check(sres[1] > 0,
      "分数要原样交回去（conf 1.0 读过错码是这台机器上的既有事实），日志才说得清读到什么")

print("=== 4) 完整一遍：点汉堡 → 更改机场 → 回顶再往下滑 → 点卡片 → 左栏确认 → 点开始 → 认徽章")
logs = []
b = full_bot(logs)
sw = []
b.airport_callback = lambda code, prev: sw.append((code, prev)) or {}
b.airport_current = "ZRH"
check(b._switch_airport("HKG") is True, "切到 HKG 该返回 True（日志 %r）" % (logs,))
check(b.adb.clicks == [(57, 52), (1039, 312), (AI.LIST_TAP_X, 551), (193, 817)],
      "四颗点击：汉堡 (57,52)、更改机场 (1039,312)、HKG 卡心 (1411,551)（真机量到的行心）、"
      "「开始」(193,817)（实得 %r）" % (b.adb.clicks,))
check(b.adb.swipes == [AI.SCROLL_BACK, AI.SCROLL_FORWARD],
      "先往顶推一次（推不动=在顶），再往下滑一屏找到 HKG（实得 %r）" % (b.adb.swipes,))
check(sw == [("HKG", "ZRH")],
      "徽章确认要走 T7 那条 callback，机场配置档才跟着切（实得 %r）" % (sw,))
check(b.airport_current == "HKG", "airport_current 跟到 HKG（实得 %r）" % b.airport_current)
check(any("已切到 HKG" in l for l in logs), "🛫 机场档那一行照旧由 T7 写（%r）" % (logs,))

print("=== 5) 目标在列表上方（真机第一次跑就是栽在这）：必须先回顶")
logs = []
b = full_bot(logs, target="INN",
             screens=[MAIN, MAIN, F_BOT, F_TOP, F_TOP, F_TOP, LEFT, START, MAIN, BADGE])
b.airport_current = "ZRH"
check(b._switch_airport("INN") is True,
      "视口停在列表底部时也该找到第 0 条 INN（日志 %r）" % (logs,))
check(b.adb.swipes[:2] == [AI.SCROLL_BACK, AI.SCROLL_BACK],
      "开局先往顶推，而不是先往下滑（实得 %r）" % (b.adb.swipes,))
check((AI.LIST_TAP_X, 41) in b.adb.clicks,
      "点在 INN 那一行（真机行心 41）上（实得 %r）" % (b.adb.clicks,))


def forward_only_seek(bot, target, pages):
    """回顶这一步没有的那一版 —— 也就是 2026-10-18 真机跑的第一版。"""
    seen = []
    for _ in range(pages):
        codes = AI.read_list_codes(bot.textocr, bot.adb.get_screenshot())
        y = AI.find_list_row(codes, target)
        if y is not None:
            return y
        sig = tuple(c for c, _t, _b, _f in codes)
        if sig and sig in seen:
            return None
        seen.append(sig)
        bot.adb.swipe(*AI.SCROLL_FORWARD)
    return None


bn = mkbot([MAIN, MAIN, F_BOT], RowOcr(), [])
check(forward_only_seek(bn, "INN", 8) is None,
      "反证：同一台假机、只往下滚，INN 就是找不到 —— §5 上面两条断的正是这件事")

print("=== 6) 左栏不是目标 → 一个「开始」都不点，并且收场回主界面")
logs = []
b = mkbot([MAIN, MAIN, F_BOT, F_BOT, F_BOT, LEFT],
          RowOcr(by_frame={id(BADGE): "ZRH"}, left={id(LEFT): "ZRH"}), logs)
b.airport_current = "ZRH"
check(b._switch_airport_once("HKG") is False, "左栏读到 ZRH 就该判这一没做成")
check(b.adb.clicks == [(57, 52), (1039, 312), (AI.LIST_TAP_X, 551), (56, 53), (800, 840)],
      "点完卡片就停住（没点「开始」），然后按 back→标题页「开始」回家（实得 %r）"
      % (b.adb.clicks,))
check(any("不点「开始」" in l for l in logs), "要留一行说清为什么没点下去：%r" % (logs,))
check(any("已退回主界面" in l and "没换机场" in l for l in logs),
      "收场要说明回去了、而且没换机场：%r" % (logs,))

logs = []
b = mkbot([MAIN, MAIN, F_TOP], RowOcr(), logs)
check(b._switch_airport_once("CNN") is False, "列表里没这个机场要判失败（不猜、不硬点）")
check(b.adb.swipes.count(AI.SCROLL_FORWARD) == 1,
      "往下滑到「这一屏和之前一字不差」就收手，只滑一次（实得 %r）" % (b.adb.swipes,))
check(any("列表里没找到 CNN" in l for l in logs), "找不到要报名字：%r" % (logs,))
check(b.adb.clicks == [(57, 52), (1039, 312), (56, 53), (800, 840)],
      "一张卡片都没点，但也没把设备丢在选机场页上（实得 %r）" % (b.adb.clicks,))
check(any("没找到" in l for l in logs) and b.adb.clicks[-1] == (800, 840),
      "找不到 → 回家，两步都要有账：%r" % (logs,))

print("=== 7) 「开始」那块左卡片会自己收起：量不到 → 重新点同一行唤回 → 再量再点")
logs = []
b = full_bot(logs, screens=[MAIN, MAIN, F1, F1, F1, F_BOT, LEFT, START, START, MAIN, BADGE])
b.airport_current = "ZRH"
tpl = dict(TPL)
tpl["first_start_2.png"] = [None, (173, 57)]
b.adb.tpl = tpl
check(b._switch_airport("HKG") is True, "黄块收起过一次也要切得成（日志 %r）" % (logs,))
check(b.adb.clicks == [(57, 52), (1039, 312), (AI.LIST_TAP_X, 551),
                       (AI.LIST_TAP_X, 551), (193, 817)],
      "量不到黄块就重新点列表里那一行把它唤回来，绝不复用上一次量到的坐标（实得 %r）"
      % (b.adb.clicks,))

print("=== 8) 暂停中途：回顶和找列表两道闸都收手")
logs = []
b = mkbot([MAIN, MAIN, F1, F_BOT], RowOcr(), logs)
b.paused = True
check(b._airport_list_seek("HKG") is None, "暂停中找列表直接收手")
check(any("暂停中，回列表顶部" in l for l in logs)
      and any("暂停中，找列表" in l for l in logs),
      "两道闸都要写明是哪一步打住的：%r" % (logs,))
check(b.adb.swipes == [], "暂停中一次都不许多滑（实滑 %d 次）" % len(b.adb.swipes))


def naive_seek(bot, target, pages):
    """没有暂停闸的那一版：一路滑到底。"""
    for _ in range(pages):
        if AI.find_list_row(AI.read_list_codes(bot.textocr, bot.adb.get_screenshot()),
                            target) is not None:
            return True
        bot.adb.swipe(*AI.SCROLL_FORWARD)
    return False


bn = mkbot([MAIN, MAIN, F1, F_BOT], RowOcr(), [])
bn.paused = True
hit = naive_seek(bn, "HKG", 3)
check(hit is False and len(bn.adb.swipes) == 3,
      "反证：同一台假机、同样暂停着，没有闸的版本还是滑了 %d 次 —— §8 上面三条才有区分度"
      % len(bn.adb.swipes))

print("=== 9) 重试一次；两次都不成就报 False，不许把整晚耗在同一个菜单上")
logs = []
b = mkbot([MAIN, MAIN, F_TOP], RowOcr(), logs)
check(b._switch_airport("CNN") is False, "两次都找不到就返回 False")
check(sum(1 for l in logs if "重试一次切到 CNN" in l) == 1,
      "只许重试一次（实得 %d 次）" % sum(1 for l in logs if "重试一次" in l))
check(sum(1 for l in logs if "列表里没找到 CNN" in l) == 2, "两次各留一行原因：%r" % (logs,))
check(sum(1 for l in logs if "已退回主界面" in l) == 2,
      "两次收场各回一次家（实得 %d 次）" % sum(1 for l in logs if "已退回主界面" in l))
logs = []
b = full_bot(logs)
b.airport_current = "ZRH"
check(b._switch_airport("HKG") is True and sum(1 for l in logs if "重试" in l) == 0,
      "第一次就成了就不许再多走一遍（日志 %r）" % (logs,))
print("=== 10) 到点触发：一次一圈、日志带段号和上一段实跑分钟数、暂停与无 OCR 都不动")
SEG = [{"airport": "ZRH", "minutes": 45}, {"airport": "HKG", "minutes": 30}]
logs = []
b = full_bot(logs)
b.airport_current = "ZRH"
b.set_airport_rotation(True, SEG)
base = time.time()
b.airport_rotation_plan.due(base, False, "ZRH")            # 起算这一段
b._airport_rotation_check()
check(b.adb.clicks == [], "45 分钟没到，一次点击都不该有（实得 %r）" % (b.adb.clicks,))
b.airport_rotation_plan._next_switch_at = time.time() - 1
b.airport_rotation_plan._seg_start = time.time() - 45 * 60
b._airport_rotation_check()
line = [l for l in logs if "[轮转] 第" in l]
check(b.airport_current == "HKG", "到点就该真切过去（日志 %r）" % (logs,))
check(len(line) == 1 and "第 2 段 ZRH→HKG" in line[0] and "45.0 分钟" in line[0]
      and "已确认" in line[0],
      "切换要留下段号 / 前后机场 / 上一段实跑分钟数 / 确认结果：%r" % (line,))
n = len(b.adb.clicks)
b._airport_rotation_check()
check(len(b.adb.clicks) == n, "刚切进来那一刻只重新计时，不许马上再切一次")
b.paused = True
b.airport_rotation_plan._next_switch_at = time.time() - 1
b._airport_rotation_check()
check(len(b.adb.clicks) == n, "暂停中到点也不切（实得 %d 次点击）" % len(b.adb.clicks))
logs = []
b = mkbot([MAIN], RowOcr(ok=False), logs, tpl={})
b.set_airport_rotation(True, SEG)
b._switch_airport_once("HKG")
check(b.adb.clicks == [], "没装 OCR 的机器一个点都不下（实得 %r）" % (b.adb.clicks,))
check(any("没装 OCR" in l for l in logs), "要有一行说明为什么不动作：%r" % (logs,))

print("=== 11) 接线与两键分类")
src = inspect.getsource(WoaBot._periodic_15s_check)
check("self._airport_rotation_check()" in src,
      "轮转必须挂在主界面锚点命中的那个分支里（和认机场同一拍）")
check("self._airport_identity_check(screen)" in src,
      "同一分支里认机场的调用还在 —— 切换确认靠的就是它")
check(src.index("_airport_identity_check(screen)")
      < src.index("_airport_rotation_check()"),
      "认机场要排在轮转之前：轮转的计时读的是 airport_current")

b = mkbot([MAIN], RowOcr(), [], tpl={})
cfg = {"airport_rotation_enabled": True, "airport_rotation": SEG}
r1 = glue.apply_one(b, "airport_rotation", cfg)
r2 = glue.apply_one(b, "airport_rotation_enabled", cfg)
p = b.airport_rotation_plan
check((r1, r2) == ("applied", "applied"),
      "两键都判成 applied（规格猜的是 needs_restart，实测：换的只是 bot 上一个普通属性，"
      "下一圈主循环就读到新计划）实得 %r/%r" % (r1, r2))
check(p.enabled and [(s["airport"], s["minutes"]) for s in p.segments] == [("ZRH", 45),
                                                                          ("HKG", 30)],
      "活对象上的计划真的换了（实得 %r）" % (p,))
check(glue.apply_one(b, "airport_rotation", cfg) == "applied"
      and b.airport_rotation_plan is p,
      "同一份配置重放不许换掉计划对象 —— 换了就等于把这一段的计时清零")


def naive_apply(bot, key, cfg):
    """每次都重建的写法（没有等值早退）：看着无害，其实每次重放都清零计时。"""
    from core.schedule import RotationPlan
    bot.airport_rotation_plan = RotationPlan(cfg.get("airport_rotation"),
                                             bool(cfg.get("airport_rotation_enabled")))


pn = b.airport_rotation_plan
naive_apply(b, "airport_rotation", cfg)
check(b.airport_rotation_plan is not pn,
      "反证：naive 重放同一份配置也会换掉对象 —— 上面那条 is p 断的正是这件事")

bad = glue.apply_one(mkbot([MAIN], RowOcr(), [], tpl={}), "airport_rotation",
                     {"airport_rotation": "不是表", "airport_rotation_enabled": True})
check(bad == "applied", "表写坏了也只是空表、active=False，不许抛（实得 %r）" % bad)

print("=== 12) 日志字符：⚠️ 和「超时」会喂防卡死计数、真去点 back/cancel")
# 只查进过 self.log(...) 的字面量，不查整段源码 —— 源码里的注释本来就要提这两个词
# 提醒后来人别写进日志（_switch_airport_once 里就有一条）。
ROT_NAMES = ("_rotation_paused_out", "_airport_open_select_page", "_airport_list_seek",
             "_airport_selected", "_airport_click_start", "_switch_airport_once",
             "_switch_airport", "_airport_rotation_check")
# 方法搬进 mixin 后，inspect.getsource(WoaBot) 只剩门面那一小段，
# 这里必须按方法名去各模块取 AST，否则 log_strings 会是空集、两条断言一起假绿。
log_strings = []
for name in ROT_NAMES:
    _p, fn, _src = ES.method_ast(name)
    for node in ast.walk(fn):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "log"):
            log_strings += [c.value for c in ast.walk(node)
                            if isinstance(c, ast.Constant) and isinstance(c.value, str)]
check(len(log_strings) >= 8, "轮转这几段确实有 %d 条日志字面量可查（不是空集合蒙过）"
      % len(log_strings))
bad = [s for s in log_strings if "⚠️" in s or "超时" in s]
check(not bad, "没有一条日志字面量带 ⚠️/超时（实得 %r）" % (bad,))
check(any("90s 内没回主界面" in s for s in log_strings),
      "等不到主界面那一条要说的是「没回主界面」而不是「超时」（这条分支跑不到设备前，"
      "只能从字面量上钉）")
allm = list(logs)
check(not any("⚠️" in l or "超时" in l for l in allm), "本段跑出来的日志也干净：%r" % (allm,))

print("=== 菜单文案：「切换机场」(v2) 与「更改机场」(v1) 两种都要认")
# 2026-11-01 真机：游戏已把这条菜单改成「切换机场」，老模板在那帧只有 0.606，
# 过不了 0.75 → 轮转和小退都点不动它。所以两种文案各留一张模板。
for why, tpl, want in [
    ("只有新文案（当前客户端）", {"main_interface.png": [(27, 22)],
                                    "change_airport_v2.png": [(1039, 276)]}, True),
    ("只有老文案（别的版本）", {"main_interface.png": [(27, 22)],
                                 "change_airport.png": [(1039, 312)]}, True),
    ("两种都没有", {"main_interface.png": [(27, 22)]}, False),
]:
    logs2 = []
    b = mkbot([MAIN], None, logs2, tpl=tpl)
    got = b._airport_open_select_page()
    check(got is want, "%s -> 应返回 %s（实得 %s）" % (why, want, got))
    if not got:
        check(any("change_airport_v2.png" in s and "change_airport.png" in s for s in logs2),
              "失败那行要同时给出两张模板的分数：%r" % [s for s in logs2 if "轮转" in s])

print("\n%s" % ("全部通过" if not fails
                else "失败 %d 项:\n  - %s" % (len(fails), "\n  - ".join(fails))))
sys.exit(1 if fails else 0)

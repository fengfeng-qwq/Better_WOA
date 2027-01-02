# -*- coding: utf-8 -*-
"""金币购买子流程真帧回放（不碰设备）。跑法：python bridge/test_gold_visit_replay.py
需要 WOA_GOLD_SHOTS 与 OCR 模型；缺任一=SKIP exit 0（其后无断言）。

状态机（§1 的八张帧）：
  f1 MAIN --点顶栏银币胶囊--> f7 银币tab --点「金币」标签--> f2 两档可买
  --点 10 档按钮--> f3 弹窗 --点是--> f5 只剩 1 档可买 --点 1 档按钮--> f4 弹窗
  --点是--> f6 两档胶囊 --点返回--> f1
"""
import os, sys, shutil
import cv2
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, HERE)
from core import paths, resources
from core.gold_state import GoldStateStore
from core.textocr import TextOcr
from mixins.gold_shop import BotGoldShopMixin
from mixins.vision_primitives import BotVisionPrimitivesMixin
from mixins.category_nav import BotCategoryNavMixin
from mixins.anti_stuck import BotAntiStuckMixin

SEQ = ["shot_20261114_192002.png", "shot_20261114_192219.png",
       "shot_20261114_192039.png", "shot_20261114_192054.png",
       "shot_20261114_192123.png", "shot_20261114_192105.png",
       "shot_20261114_192132.png", "shot_20261114_192002.png"]
D = os.environ.get("WOA_GOLD_SHOTS")
FR = [cv2.imread(os.path.join(D, n)) for n in SEQ] if (D and os.path.isdir(D)
      and all(os.path.isfile(os.path.join(D, n)) for n in SEQ)) else []
# SKIP 前置要盖住其后**全部**断言：目录在但少一张帧、或帧尺寸不对，也算环境不在，
# 不许让它红着（红=功能坏了，SKIP=这台机器没样本帧，两件事不能混）
if (not D or not os.path.isdir(D) or TextOcr().available() is False
        or len(FR) != len(SEQ)
        or any(f is None or f.shape[:2] != (900, 1600) for f in FR)):
    print("SKIP：真帧（目录/文件/尺寸）或 OCR 模型不在，帧不进 git")
    sys.exit(0)

def check(cond, msg):
    if not cond:
        print("FAIL:", msg); sys.exit(1)


class FakeAdb:
    """点击按区域路由推进状态；轮询返回当前帧。locate_image 真匹配。"""
    def __init__(self):
        self.i = 0
        self.clicks = []
        self.swipes = []

    def get_screenshot(self):
        return FR[self.i].copy()

    def get_screenshot_cached(self, max_age_ms=50):
        return FR[self.i].copy()

    def click(self, x, y, random_offset=5):
        self.clicks.append((self.i, x, y))
        if self.i == 0 and 700 <= x <= 1040 and y <= 60:
            self.i = 1            # 顶栏银币胶囊 → 进店落银币 tab
        elif 680 <= x <= 730 and 822 <= y <= 864:
            self.i = 1            # 点「银币」标签 → 回银币落点
        elif self.i == 1 and 822 <= y <= 864:
            self.i = 2            # 其他标签（旧金币位置）
        elif self.i == 2 and 608 <= y <= 672 and x < 700:
            self.i = 3            # 点 10 档购买按钮 → 弹窗
        elif self.i == 2 and 608 <= y <= 672 and x > 700:
            self.i = 5            # 直接点 1 档购买按钮 → 1 档弹窗（余额闸用例走这条）
        elif self.i == 3 and 600 <= y <= 660 and x < 800:
            self.i = 4            # 点「是」→ 买完 10 档
        elif self.i == 4 and 608 <= y <= 672 and x > 700:
            self.i = 5            # 点 1 档购买按钮 → 弹窗
        elif self.i == 5 and 600 <= y <= 660 and x < 800:
            self.i = 6            # 点「是」→ 两档都冷却
        elif self.i == 6 and x <= 90 and y <= 90:
            self.i = 7            # 左上返回 → 回 MAIN

    def swipe(self, x1, y1, x2, y2, **k):
        self.swipes.append((x1, y1, x2, y2))
        # 3.9.0 横轨：银币落点往左看（手指右滑 x2>x1）露出金币兑换卡（回放用 f2 充当该视口）
        if self.i == 1 and x2 > x1:
            self.i = 2
        elif self.i == 2 and x2 < x1:
            self.i = 1

    def locate_image(self, path, confidence=0.8, screen_image=None):
        t = cv2.imread(path)
        if t is None or screen_image is None:
            return None
        if screen_image.shape[0] < t.shape[0] or screen_image.shape[1] < t.shape[1]:
            return None
        res = cv2.matchTemplate(screen_image, t, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(res)
        if mx < confidence:
            return None
        return (loc[0] + t.shape[1] / 2, loc[1] + t.shape[0] / 2)


class Bot(BotGoldShopMixin, BotVisionPrimitivesMixin, BotCategoryNavMixin, BotAntiStuckMixin):
    def __init__(self, store):
        self._init_gold_shop()
        self.adb = FakeAdb()
        self.textocr = TextOcr()
        self.gold_store = store
        self.icon_path = resources.get_icon_dir()
        self.REGION_MAIN_ANCHOR = (30, 30, 55, 45)
        self.paused = False
        self.running = True
        self.logs = []
        self.config_callback = None

    def log(self, m):
        self.logs.append(m)

    def sleep(self, s):
        pass

    def _check_running(self):
        pass

    def close_window(self):
        pass


base = os.path.join(paths.tmp_dir(), "gold_replay_%d" % os.getpid())
os.makedirs(base, exist_ok=True)
try:
    # ---- happy path：两档都买到、差额对得上、不需要滑动
    st = GoldStateStore(os.path.join(base, "gold_shop.json")); st.load()
    b = Bot(st)
    ok, bought = b._gold_shop_visit()
    check(ok is True, "回放整轮成功")
    check(bought == ["10", "1"], "先10后1都买到: %r logs=%r" % (bought, b.logs))
    check(b.adb.i == 7, "状态机走到回 MAIN")
    check(len(b.adb.swipes) == 1, "happy path 从银币落点滑一次找到兑换卡: %r" % b.adb.swipes)
    check(st.data["packs"]["10"]["source"] == "local", "落盘 source local")
    check(st.data["packs"]["1"]["next_due"] is not None, "1档 next_due 已写")
    check(st.data["packs"]["10"]["next_due"] - st.data["packs"]["10"]["last_purchase"] == 7 * 86400,
          "10 档周期 7 天")
    check(any("银 -10000 金 +10" in m for m in b.logs), "10档差额日志")
    check(any("银 -1500 金 +1" in m for m in b.logs), "1档差额日志")
    check(not any(("⚠️" in m or "超时" in m) for m in b.logs), "日志不喂防卡死")

    # ---- 反向1：两档都在冷却（f6 起手）→ 不点任何购买，只校准
    st2 = GoldStateStore(os.path.join(base, "s2.json")); st2.load()
    st2.data["packs"]["10"]["next_due"] = 1.0
    st2.data["packs"]["1"]["next_due"] = 1.0
    b2 = Bot(st2); b2.adb.i = 6
    b2._gold_goto_gold_tab = lambda: True  # f6 已是双冷却视口，本用例只验不购买/校准
    ok2, bought2 = b2._gold_shop_visit()
    check(ok2 is True and bought2 == [], "冷却轮不购买: %r %r %r" % (ok2, bought2, b2.logs))
    check(st2.data["packs"]["10"]["source"] == "game", "冷却轮校准 source game")
    check(all(not (608 <= y <= 672) for _, x, y in b2.adb.clicks), "冷却轮没点购买带")

    # ---- 反向2：弹窗内容不符（点 10 档却给 1 档弹窗 f4）→ 点不+整轮失败+不落盘
    st3 = GoldStateStore(os.path.join(base, "s3.json")); st3.load()
    b3 = Bot(st3)
    b3.adb.i = 2
    orig = b3.adb.click

    def routed(x, y, random_offset=5):
        if b3.adb.i == 2 and 608 <= y <= 672 and x < 700:
            b3.adb.i = 5      # 故意给 1 档弹窗
        else:
            orig(x, y, random_offset)

    b3.adb.click = routed
    ok3, _ = b3._gold_shop_visit()
    check(ok3 is False, "弹窗不符整轮失败")
    check(st3.data["packs"]["10"]["last_purchase"] is None, "失败不落盘")
    check(any("弹窗内容不符" in m for m in b3.logs), "不符有诊断日志")

    # ---- 反向3：穷账号（这批帧里没有「银币不够」的画面，所以按状态机阶段顶掉余额读数，
    #      视觉、点击、差额核验走的都还是真帧路径）。§0.13：不足只挡买不起的那一档，
    #      另一档照判，且跳过不算整轮失败。
    st4 = GoldStateStore(os.path.join(base, "s4.json")); st4.load()
    b4 = Bot(st4)
    POOR = {0: (100, 5000), 1: (100, 5000), 2: (100, 5000), 3: (100, 5000),
            4: (100, 5000), 5: (100, 5000), 6: (101, 3500), 7: (101, 3500)}
    real = b4._gold_read_balances

    def poor(frame):
        if real(frame) is None:
            return None
        g, s = POOR[b4.adb.i]
        return {"gold": g, "silver": s}

    b4._gold_read_balances = poor
    ok4, bought4 = b4._gold_shop_visit()
    check(ok4 is True and bought4 == ["1"],
          "银币 5000：10 档跳过、1 档照买（实得 bought=%r ok=%r）" % (bought4, ok4))
    check(any("银币 5000 不足 10000" in m for m in b4.logs), "买不起的那档有诊断日志")
    check(any("银 -1500 金 +1" in m for m in b4.logs), "另一档照买并核差额")
    check(st4.data["packs"]["10"]["last_purchase"] is None, "跳过的档不写时间戳")
    check(st4.data["packs"]["1"]["last_purchase"] is not None, "买到的档写时间戳")
    check(not any(i == 2 and x < 700 and 608 <= y <= 672 for i, x, y in b4.adb.clicks),
          "10 档购买按钮一次都没被点")

    # ---- 反向4：弹窗根本没开（或帧取不到）时，一个点都不许下。
    #      计划原判据「POPUP_ROI 里还有亮黄块」在 f5 上会把 1 档按钮当成没关的弹窗，
    #      接着按「内容不符」去点 (885,629) —— 那正好是 1 档购买按钮的位置：
    #      不致误购，但会自己开出一个新弹窗，违背误点零容忍。
    st5 = GoldStateStore(os.path.join(base, "s5.json")); st5.load()
    b5 = Bot(st5)
    b5.adb.i = 4                                   # f5：1 档可买、没有弹窗
    n0 = len(b5.adb.clicks)
    check(b5._gold_popup_confirm("10") is False, "没弹窗时复核闸直接失败")
    check(len(b5.adb.clicks) == n0, "没弹窗时一个点都不许下（旧写法会点 885,629）")
    check(any("没等到确认弹窗" in m for m in b5.logs), "没等到弹窗要有诊断行")
    b5._gold_frame = lambda: None
    check(b5._gold_popup_confirm("10") is False, "取不到帧也返回失败")
    check(len(b5.adb.clicks) == n0, "取不到帧时同样不许点")

    # ---- 反向5：两档都认不出来（界面改版/促销改价）必须算整轮失败。
    #      这批帧里没有「金币 tab 上两档都不认识」的画面，所以把 find_packs 顶成空；
    #      进店、找 tab、退出走的还是真帧路径。旧写法两档都 continue → 整轮返回成功，
    #      连击 5 自动关永远不触发，过期档又让排程落到 60s 下限 → 每分钟进店空转。
    st6 = GoldStateStore(os.path.join(base, "s6.json")); st6.load()
    b6 = Bot(st6)
    blind = {"10": {"btn": None, "pill": None}, "1": {"btn": None, "pill": None}}
    b6._gold_find_packs = lambda f: dict(blind)
    ok6, bought6 = b6._gold_shop_visit()
    check(ok6 is False and bought6 == [], "两档都认不出=整轮失败（实得 ok=%r）" % (ok6,))
    check(any("两档都没认出" in m for m in b6.logs), "整轮失败要有那句诊断")
    check(not any("退出后未回主界面" in m for m in b6.logs),
          "失败原因必须是「认不出」，不是回放 harness 退不出店——否则这条断言是空转的")
    check(all(not (608 <= y <= 672) for _, x, y in b6.adb.clicks), "认不出时没点过购买带")
    check(st6.data["packs"]["10"]["last_purchase"] is None
          and st6.data["packs"]["1"]["last_purchase"] is None, "认不出时不写时间戳")

    # ---- 反向6：点「是」后验收失败（余额读不出/差额不符）但游戏已进冷却
    #      （01-01 01:07 真机现场：1 档买成功，验收失败 → last_purchase 漏记 + 白吃失败连击）。
    #      现在改为按冷却胶囊校准 due（source=game），不算整轮失败。
    st7 = GoldStateStore(os.path.join(base, "s7.json")); st7.load()
    b7 = Bot(st7)
    real_bal = b7._gold_read_balances
    calls = {"n": 0}

    def flaky_bal(frame):
        calls["n"] += 1
        if calls["n"] == 1:
            return real_bal(frame)
        return None      # 买后验收读不出余额（模拟单帧 OCR 失败）

    b7._gold_read_balances = flaky_bal
    ok7, bought7 = b7._gold_shop_visit()
    check(ok7 is True, "验收失败但有胶囊=整轮不算失败（实得 ok=%r）" % (ok7,))
    check(st7.data["packs"]["1"]["source"] == "game", "验收失败后 source=game（走校准）")
    check(st7.data["packs"]["1"]["next_due"] is not None, "验收失败后 due 已写")
    check(st7.data["packs"]["1"]["last_purchase"] is None, "验收失败不写 last_purchase")
    check(any("验收未过" in m and "按游戏内冷却校准" in m for m in b7.logs),
          "验收失败有诊断行")

    # ---- 3.9.0 真帧回放：「金币」tab 落在 JP¥ 内购区，兑换卡在银币左侧横轨 ----
    P3 = {k: cv2.imread(os.path.join(D, k)) for k in
          ("gold_now_goldtab.png", "gold_390_silver_landing.png", "gold_390_cards_view1.png")}
    if any(v is None or v.shape[:2] != (900, 1600) for v in P3.values()):
        print("SKIP-390：3.9.0 帧不齐，跳过 3.9.0 回放段")
    else:
        class Fake390(FakeAdb):
            def __init__(self):
                super().__init__()
                self.i = 0                 # 0=主界面, 1=JP¥内购页, 2=银币落点, 3=左滑后双卡同框, 4=银币15000(无目标)
                self.in_shop = False
                self.after_buy = False
                self.confirmed = False

            def get_screenshot(self):
                return self._cur().copy()

            def _cur(self):
                if self.i == 1:
                    return P3["gold_now_goldtab.png"]
                if self.i == 2:
                    return P3["gold_390_silver_landing.png"]
                return P3["gold_390_cards_view1.png"]

            def click(self, x, y, random_offset=5):
                self.clicks.append((self.i, x, y))
                if not self.in_shop and 700 <= x <= 1040 and y <= 60:
                    self.in_shop = True
                    self.i = 1            # 进店默认落银币，但模拟落点曾停留在 JP¥ 内购页
                elif self.in_shop and x < 90 and y < 90:
                    self.i = 0
                    self.in_shop = False
                elif self.in_shop and 822 <= y <= 864:
                    if 660 <= x <= 750:
                        self.i = 2        # 银币 tab
                    elif 480 <= x <= 560:
                        self.i = 1        # 金币 tab → JP¥ 内购区
                elif self.in_shop and 608 <= y <= 672 and not self.confirmed:
                    if self.i == 3 and x > 1100:
                        self.confirmed = True   # 点了 1 档 1500 按钮（弹窗复用 fake confirm）
                    elif self.i in (1, 4):
                        raise AssertionError("误点了非目标购买按钮（内购/无关卡）")

            def swipe(self, x1, y1, x2, y2, **k):
                self.swipes.append((x1, y1, x2, y2))
                if not self.in_shop:
                    return
                if x2 > x1:               # 手指右滑 = 视口往左看
                    if self.i in (2, 4):
                        self.i = 3
                else:
                    if self.i == 3:
                        self.i = 2

        st390 = GoldStateStore(os.path.join(base, "s390.json")); st390.load()
        b390 = Bot(st390)
        b390.adb = Fake390()
        b390._gold_read_balances = lambda f: ({"gold": 305, "silver": 495093}
                                              if not b390.adb.confirmed else
                                              {"gold": 306, "silver": 493593})
        # 模拟弹窗「是」确认：直接跳过弹窗等待，返回 True
        b390._gold_popup_confirm = lambda pack: True
        # 买完 1 档后按钮消失（游戏进冷却）：在 after-buy 帧用双胶囊旧帧模拟现场刷新
        # 退出段：Fake390 回主界面时返回真回主界面帧（带主界面锚点）        # 退出段：Fake390 回主界面时用 f1（main anchor 真帧）
        main_frame = cv2.imread(os.path.join(D, "shot_20261114_192002.png"))
        real_cur = b390.adb._cur
        b390.adb._cur = lambda: main_frame if not b390.adb.in_shop else real_cur()
        ok390, bought390 = b390._gold_shop_visit()
        check(ok390 is True and bought390 == ["1"],
              "3.9.0 回放买到 1 档且整轮成功: ok=%r bought=%r logs=%r" % (ok390, bought390, b390.logs[-3:]))
        check(st390.data["packs"]["1"]["last_purchase"] is not None, "3.9.0 1 档记了购买时间")
        check(st390.data["packs"]["10"]["last_purchase"] is None, "10 档没点（只滑过识别）")
        check(not any(i == 1 and 608 <= y <= 672 for i, x, y in b390.adb.clicks),
              "JP¥ 内购页一次购买按钮都没点（反向闸）")

    print("OK test_gold_visit_replay")
finally:
    shutil.rmtree(base, ignore_errors=True)

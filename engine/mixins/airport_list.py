# -*- coding: utf-8 -*-
"""WoaBot 的 airport_list（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from core.airport_id import AIRPORT_BACK_TPL
from core.airport_id import AIRPORT_TITLE_START_ROI
from core.airport_id import LIST_TAP_X
from core.airport_id import SCROLL_BACK
from core.airport_id import SCROLL_FORWARD
from core.airport_id import find_list_row
from core.airport_id import read_left_card
from core.airport_id import read_list_codes


class BotAirportListMixin:
    def _airport_open_select_page(self):
        """主界面 → 汉堡菜单 → 「更改机场」→ 选择页。成不成都如实报，失败要带分数。"""
        loc = self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR,
                               confidence=0.8)
        if not loc:
            score, _c = self._probe_template_score('main_interface.png')
            self.log("🔬 [轮转] 现在不在主界面，这次不切（入口模板最高分 %s）"
                     % ("读不出" if score is None else "%.2f" % score))
            return False
        self.adb.click(loc[0], loc[1], random_offset=8)
        self.sleep(0.6)
        if self._click_airport_menu() is not None:
            self.sleep(4.0)              # findings §2：4s 后即为选择页
            return True
        parts = []
        for name in self.AIRPORT_MENU_BUTTONS:
            score, center = self._probe_template_score(name)
            parts.append("%s=%s%s" % (name, "读不出" if score is None else "%.2f" % score,
                                      "" if center is None else "@(%d,%d)" % center))
        self.log("🔬 [轮转] 菜单里没点到「切换/更改机场」，这次不切（入口点 (%d,%d)；"
                 "阈值 0.75；%s）" % (loc[0], loc[1], "，".join(parts)))
        return False

    def _airport_list_to_top(self):
        """把列表推回顶部。返回有没有确认到顶（没确认也照样往下找）。

        为什么非要先回顶：滚动位置**跨页保留**（findings §3）—— 上一次滑到哪，
        这一次就从哪开始。只往下滚的话，目标在第 0 条（INN）而视口停在尾巴上就永远
        找不到它。真机第一次跑就是这么空的：2026-10-18 视口在底、读到的是
        `BKK MSY GRU HKG ZRH CNN`，而 INN 在顶上。
        """
        last = None
        for _ in range(self.AIRPORT_LIST_MAX_PAGES):
            self._check_running()
            if self._rotation_paused_out("回列表顶部"):
                return False
            codes = read_list_codes(self.textocr, self.adb.get_screenshot())
            sig = tuple(c for c, _t, _b, _f in codes)
            if last is not None and sig and sig == last:
                return True          # 一模一样 = 已经推不动了 = 在顶上
            last = sig
            self.adb.swipe(*SCROLL_BACK)
            self.sleep(0.8)
        self.log("🔬 [轮转] 列表顶部没确认上（滚了 %d 次），照样往下找一遍"
                 % self.AIRPORT_LIST_MAX_PAGES)
        return False

    def _airport_list_seek(self, target):
        """先回顶、再逐屏往下找 target 那一行，返回卡心 y；滚遍各屏都没有就 None。"""
        self._airport_list_to_top()
        seen = []
        for _page in range(self.AIRPORT_LIST_MAX_PAGES):
            self._check_running()
            if self._rotation_paused_out("找列表"):
                return None
            screen = self.adb.get_screenshot()
            codes = read_list_codes(self.textocr, screen)
            sig = tuple(c for c, _t, _b, _f in codes)
            y = find_list_row(codes, target)
            if y is not None:
                return y
            if sig:
                if sig in seen:
                    return None      # 这一屏和之前某屏一字不差 = 列表没再动（到底了）
                seen.append(sig)
            self.adb.swipe(*SCROLL_FORWARD)
            self.sleep(0.8)
        return None

    def _airport_go_home(self):
        """切换半路收场时用：回到主界面，且**不换机场**。

        留在选择页上不是"什么都没发生" —— 防卡死 28s 就会自己点 back，而选择页的
        back 落到的是 WoA 标题页（findings §2），主界面得再点一次标题页「开始」才进得来。
        所以回家这条路要自己走完：back → 标题页 → 「开始」 → 等主界面。
        """
        if not self.wait_and_click(AIRPORT_BACK_TPL, timeout=1.5, click_wait=0.6,
                                   random_offset=2):
            self.log("🔬 [轮转] 收场时没找到返回箭头，交回主循环")
            return False
        if self.paused or not self.running:
            self.log("🔬 [轮转] 收场路上被按停，停在标题页等主循环接管")
            return False
        pos = self._wait_for_template('game_start.png', AIRPORT_TITLE_START_ROI, 30.0)
        if pos is None:
            self.log("🔬 [轮转] 点完返回没到标题页，交回主循环")
            return False
        self.adb.click(pos[0], pos[1], random_offset=6)
        if self._wait_for_template('main_interface.png', self.REGION_MAIN_ANCHOR,
                                   90.0) is None:
            self.log("🔬 [轮转] 从标题页进场 90s 内没到主界面，交回主循环")
            return False
        self.log("🔬 [轮转] 已退回主界面（这一趟没换机场）")
        return True

    def _airport_selected(self, target):
        """点完卡片后读左栏大字，确认真的选中了 target —— 点「开始」之前的那道闸。

        不确认就点下去的代价是一次 6~30s 的进场加载加一次错的机场（findings §5.4 方差
        这么大，重来一遍就是两三分钟）；读一次左栏只要几十毫秒。
        """
        if self._rotation_paused_out("确认选中"):
            return False
        code, conf = read_left_card(self.textocr, self.adb.get_screenshot())
        if code == target:
            return True
        self.log("🔬 [轮转] 左栏读到 %r（conf %.2f），不是 %s，不点「开始」"
                 % (code, conf, target))
        return False

    def _airport_click_start(self, card_y):
        """点选择页的黄色「开始」。左卡片会自己收起，所以量到就得在同一步里点掉。"""
        for _ in range(self.AIRPORT_START_TRIES):
            self._check_running()
            if self._rotation_paused_out("点「开始」"):
                return False
            pos = self._locate_on_screen('first_start_2.png', self.adb.get_screenshot(),
                                         confidence=0.8, region=self.AIRPORT_START_ROI)
            if pos:
                self.adb.click(pos[0], pos[1], random_offset=4)
                return True
            # 黄块没了 = 左卡片收起来了；重新点列表里那一行把它唤回来再量。
            # findings §8 那两次"提交失败"就是跨命令复用了上一次量到的坐标。
            self.adb.click(LIST_TAP_X, card_y, random_offset=4)
            self.sleep(0.6)
        self.log("🔬 [轮转] 三次都没能点到「开始」，这次不切")
        return False

    def _click_airport_menu(self, tries=5, gap=0.25):
        """在展开的菜单里找「切换/更改机场」并点它，返回命中的模板名；没命中返回 None。

        菜单是动画展开的（findings §2：等 1.5s 就去点固定坐标 (1039,312) 会打到下面那颗
        「游戏设置」，整块还在往下滑），所以做有界重试，靠模板匹配自己判断"到位才命中"。"""
        for _ in range(tries):
            self._check_running()
            frame = self.adb.get_screenshot_cached(max_age_ms=40)
            for name in self.AIRPORT_MENU_BUTTONS:
                if self.find_and_click(name, confidence=0.75, wait=0, screen=frame):
                    return name
            self.sleep(gap)
        return None

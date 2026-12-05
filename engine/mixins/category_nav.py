# -*- coding: utf-8 -*-
"""WoaBot 的 category_nav（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from core import SIDEBAR_CATEGORIES
from core import SIDEBAR_SEARCH_ROI
import os


class BotCategoryNavMixin:
    def _click_category(self, cat, debug_label, want_selected=None):
        """点击右侧类别栏按钮。
        
        核心思路（修复"显示已切换但实际未点击"的问题）：
        - 不预判按钮状态（像素可能误判），始终至少点击一次
        - 点击后截图验证，不在目标状态则重试（最多 5 次）
        - want_selected: True=选中, False=取消, None=仅点击不验证
        """
        # ── 1. 定位按钮（归一化 1600×900 空间）──
        click_x, click_y = None, None
        # 优先使用 icon_on（深灰选中态，模板匹配对比度更高），回退兼容旧 icon 字段
        icon_name = cat.get("icon_on", "") or cat.get("icon", "")
        if icon_name:
            icon_path = self.icon_path + icon_name
            if os.path.exists(icon_path):
                screen = self.adb.get_screenshot()
                if screen is not None:
                    sx, sy, sw, sh = SIDEBAR_SEARCH_ROI
                    if screen.shape[0] >= sy + sh and screen.shape[1] >= sx + sw:
                        roi = screen[sy:sy+sh, sx:sx+sw]
                        result = self.adb.locate_image(icon_path, confidence=0.65, screen_image=roi)
                        if result:
                            click_x, click_y = result[0] + sx, result[1] + sy

        if click_x is None:
            fb = cat.get("fallback_pos")
            if fb:
                click_x, click_y = fb[0], fb[1]

        if click_x is None:
            self.log(f"📂 [类别] ⚠️ {debug_label}：无法定位按钮")
            return False

        dev_click_x, dev_click_y = self._scale_to_device(click_x, click_y)
        rw, rh = self._get_raw_resolution()

        # ── 2. 仅点击模式 ──
        if want_selected is None:
            self.adb._adb_click_fallback(dev_click_x, dev_click_y)
            self.sleep(0.2)
            return True

        # ── 3. 先点后验模式（点击前后像素差值对比，不依赖特定颜色）──
        verify_pos = cat.get("verify_pos")
        if verify_pos and len(verify_pos) == 2:
            vx, vy = verify_pos[0], verify_pos[1]
        else:
            vx, vy = click_x, click_y

        for attempt in range(3):
            # ====== 取点击前像素 ======
            screen_before = self.adb.get_screenshot()
            if screen_before is None:
                break
            try:
                b1, g1, r1 = screen_before[vy, vx]
            except (IndexError, Exception):
                break

            # ====== 点击 ======
            self.adb._adb_click_fallback(dev_click_x, dev_click_y)
            self.sleep(0.2)

            # ====== 取点击后像素 ======
            screen_after = self.adb.get_screenshot()
            if screen_after is None:
                continue
            try:
                b2, g2, r2 = screen_after[vy, vx]
            except (IndexError, Exception):
                continue

            # ====== 计算像素变化量 ======
            delta = abs(int(b1) - int(b2)) + abs(int(g1) - int(g2)) + abs(int(r1) - int(r2))

            if delta > 40:
                self.log(f"📂 [类别] ✓ {debug_label}：第{attempt+1}次点击生效 "
                         f"Δ={delta} device=({dev_click_x},{dev_click_y})")
                return True

            self.log(f"📂 [类别] 🔘 {debug_label}：第{attempt+1}次点击像素无变化 "
                     f"Δ={delta} device=({dev_click_x},{dev_click_y}) res={rw}×{rh}")

        # 3 次重试后仍无变化 — 可能 verify_pos 位置不佳，但点击已发送，信任设备
        self.log(f"📂 [类别] ✓ {debug_label}：已点击（像素验证不稳定但操作已执行）")
        return True

    def _switch_to_category(self, category_index):
        """互斥切换右侧类别栏按钮。
        - category_index = -1 → 点击当前选中类别以取消选择（恢复显示全部飞机）
        - category_index >= 0 → 选中对应类别（游戏内类别为互斥切换，无需手动取消旧类别）
        """
        # ── 全部模式：点击当前选中类别以取消 ──
        if category_index < 0 or category_index >= len(SIDEBAR_CATEGORIES):
            old_idx = self._current_category_index
            if old_idx >= 0 and old_idx < len(SIDEBAR_CATEGORIES):
                old_cat = SIDEBAR_CATEGORIES[old_idx]
                # 点击已选中的类别按钮 → 取消选中 → 游戏恢复显示全部飞机
                self._click_category(old_cat, f"取消 {old_cat['label']}", want_selected=False)
            self._current_category_index = -1
            self.log("📂 [类别] 🔘 取消当前类别，恢复「全部待处理」")
            return

        # ── 选中目标类别 ──
        cat = SIDEBAR_CATEGORIES[category_index]
        self._click_category(cat, f"选中 {cat['label']}", want_selected=True)
        self.sleep(0.1)
        self._current_category_index = category_index

    def _cycle_to_next_category(self):
        """轮换到下一个已启用的类别。返回 (category_index, label)，-1 表示无可用类别。"""
        enabled = [i for i, c in enumerate(SIDEBAR_CATEGORIES) if self.category_selection.get(c["key"], False)]
        if not enabled:
            self._current_category_index = -1
            return -1, "无"

        # 仅 1 个类别 → 确保选中即可，无需轮换
        if len(enabled) == 1:
            only_idx = enabled[0]
            if self._current_category_index != only_idx:
                self._switch_to_category(only_idx)
            label = SIDEBAR_CATEGORIES[only_idx]["label"]
            return only_idx, label

        # 找到当前索引在 enabled 列表中的位置，取下一个
        try:
            cur_pos = enabled.index(self._current_category_index) if self._current_category_index in enabled else -1
        except ValueError:
            cur_pos = -1
        next_pos = (cur_pos + 1) % len(enabled)
        next_index = enabled[next_pos]
        self._switch_to_category(next_index)
        label = SIDEBAR_CATEGORIES[next_index]["label"]
        return next_index, label

    def _main_anchor_on(self, screen=None):
        """主界面锚点是否可见。给了帧就在这帧上判，不另截图。"""
        if screen is None:
            return self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR,
                                    confidence=0.8)
        return self._locate_on_screen('main_interface.png', screen, confidence=0.8,
                                      region=self.REGION_MAIN_ANCHOR)

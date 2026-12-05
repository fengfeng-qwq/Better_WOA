# -*- coding: utf-8 -*-
"""WoaBot 的 no_takeoff（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from simple_ocr import StopSignal
import time


class BotNoTakeoffMixin:
    def _estimate_no_takeoff_strategy(self, screen):
        """基于像素检测（非 OCR）判断不起飞策略，避免 OCR 波动导致误判。
        返回: 'stand_only' 或 'landing_stand_cycle'
        
        策略规则：
        - 塔台全开(1-4号) → stand_only（只处理停机位待处理）
        - 仅4号塔台开启 → landing_stand_cycle（待降落↔停机坪轮切）
        - 塔台全部未开启 → landing_stand_cycle（降落↔停机坪轮切）
        - 其他部分开启 → stand_only"""
        if screen is None:
            # 无法截图时返回当前策略保持不变
            return self._no_takeoff_last_strategy
        if self._is_tower_all_open_by_pixels(screen):
            return 'stand_only'
        # 检测各控制器激活状态
        t4_active = self._is_tower_slot_active_by_pixels(screen, 3)
        t1_active = self._is_tower_slot_active_by_pixels(screen, 0)
        t2_active = self._is_tower_slot_active_by_pixels(screen, 1)
        t3_active = self._is_tower_slot_active_by_pixels(screen, 2)
        # 仅4号控制器激活 → 待降落/停机坪轮切
        if t4_active and not t1_active and not t2_active and not t3_active:
            return 'landing_stand_cycle'
        # 塔台全部未开启 → 降落/停机坪轮切（无塔台接管，需自行处理降落+停机位）
        if not t1_active and not t2_active and not t3_active and not t4_active:
            return 'landing_stand_cycle'
        return 'stand_only'

    def _get_no_takeoff_strategy(self):
        """获取不起飞策略（带稳定性保护，防止像素/OCR瞬时波动导致误判）。
        稳定条件：新策略需连续出现 _stable_needed 次才确认切换，
        且 landing_stand_cycle → stand_only 的退出需要更严格的确认次数。"""
        screen = self.adb.get_screenshot() if self.adb else None
        new_strategy = self._estimate_no_takeoff_strategy(screen)

        if new_strategy == self._no_takeoff_last_strategy:
            self._no_takeoff_strategy_stable_count += 1
        else:
            # 从 landing_stand_cycle 退出需要更多确认（防止 OCR/像素波动）
            if self._no_takeoff_last_strategy == 'landing_stand_cycle':
                self._no_takeoff_strategy_stable_count += 1
                # 需要 8 次连续不一致才退出（约 2 秒）
                if self._no_takeoff_strategy_stable_count >= 8:
                    self._no_takeoff_last_strategy = new_strategy
                    self._no_takeoff_strategy_stable_count = 0
                    self.log(f"📋 [不起飞] 策略变更: landing_stand_cycle → {new_strategy}")
            else:
                # 新策略与当前不同（如 stand_only → landing_stand_cycle），累加计数
                # 注意：必须用 += 而非 =，因为 last_strategy 尚未改变，每次都会进入此分支
                self._no_takeoff_strategy_stable_count += 1

        # 进入 landing_stand_cycle 需要常规稳定性确认（连续3次）
        if (new_strategy != self._no_takeoff_last_strategy and
            self._no_takeoff_last_strategy != 'landing_stand_cycle' and
            self._no_takeoff_strategy_stable_count >= self._no_takeoff_strategy_stable_needed):
            self._no_takeoff_last_strategy = new_strategy
            self._no_takeoff_strategy_stable_count = 0
            self.log(f"📋 [不起飞] 策略变更: → {new_strategy}")
            # 刚进入 landing_stand_cycle 时立即安排第一次轮切，避免等满一个完整周期
            if new_strategy == 'landing_stand_cycle':
                self._no_takeoff_cycle_next_switch_time = time.time() + self._no_takeoff_switch_interval
                self.log(f"📋 [不起飞] 进入轮切模式，{self._no_takeoff_switch_interval:g}s 后首次切换")

        return self._no_takeoff_last_strategy

    def _toggle_no_takeoff_cycle_side(self, reason="定时切换"):
        """在 landing/stand 之间切换不起飞模式的轮切方向。"""
        old = self._no_takeoff_cycle_side
        self._no_takeoff_cycle_side = 'stand' if old == 'landing' else 'landing'
        self._no_takeoff_cycle_next_switch_time = time.time() + self._no_takeoff_switch_interval
        self.log(f"📋 [不起飞] {reason}，{old} → {self._no_takeoff_cycle_side}")

    def _do_no_takeoff_small_logout(self):
        """不起飞模式小退：换机场 → 重进游戏 → 恢复处理。
        流程：点击主界面 → 换机场 → 等待 → 点击开始 → 等待主界面 → 重检测塔台/筛选。"""
        self._check_running()
        loc = self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR, confidence=0.8)
        if not loc:
            self.log("📋 [小退] 未找到主界面按钮，跳过")
            return
        self.adb.click(loc[0], loc[1], random_offset=8)
        self.sleep(0.6)
        # 「切换/更改机场」两种文案都认，见 AIRPORT_MENU_BUTTONS
        if self._click_airport_menu() is None:
            self.log("📋 [小退] 菜单里没找到「切换/更改机场」，跳过")
            return
        self.sleep(4.0)
        # 等待 first_start_2 按钮（最多30s）
        t0 = time.time()
        while time.time() - t0 < 30.0:
            self._check_running()
            if self.find_and_click('first_start_2.png', wait=0.3):
                break
            self.sleep(0.3)
        self.sleep(10.0)
        # 等待主界面出现（最多90s）
        wait_main = time.time()
        while time.time() - wait_main < 90.0:
            self._check_running()
            if self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR, confidence=0.8):
                self.log("📋 [小退] 已返回主界面")
                self.sleep(0.5)
                try:
                    self._init_tower_countdown()
                except StopSignal:
                    raise
                except Exception as e:
                    self.log(f"🗼 [塔台] ⚠️ 小退后重检测失败: {e}")
                self._periodic_15s_check(force_initial_filter_check=True)
                return
            self.sleep(0.6)
        self.log("📋 [小退] 90s 内未检测到主界面，由后续流程处理")

    def _schedule_no_takeoff_auto_logout(self):
        self._no_takeoff_auto_logout_next_time = time.time() + self._no_takeoff_auto_logout_interval * 60.0

    def _schedule_standalone_logout(self):
        self._standalone_logout_next_time = time.time() + self._standalone_logout_interval * 60.0

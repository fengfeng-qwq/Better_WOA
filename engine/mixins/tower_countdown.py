# -*- coding: utf-8 -*-
"""WoaBot 的 tower_countdown（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from core.staff_decider import CONF_THRESHOLD
import time


class BotTowerCountdownMixin:
    def _tower_check_should_run(self):
        """塔台检查这一圈该不该跑。

        归生命周期模块管，但**自动续延开着就必须跑**：续延开关和生命周期模块是两个
        独立开关，只认后者的话，用户开了续延、关了生命周期，启动时那句
        「马上尝试全部激活」就成了空头支票（2026-11-01 的现场正是这样）。
        「塔台全开仅停机位」同理：筛选每 15s 读 _tower_active_slots，而启动/小退会
        不受门控地写它；复查被门挡掉的话缓存只写不刷，塔台到期后筛选仍拿旧值
        强制模式2（2026-11-08 现场：lifecycle 关+续延关+仅停机位开）。
        纯监控（三个开关都关）仍然跟着生命周期模块走。"""
        return (self._is_module_enabled('lifecycle') or self.enable_auto_delay
                or self.enable_filter_stand_only_when_tower_open)

    def _check_tower_countdown(self):
        """定期检查塔台倒计时：
        - 监控模式（开关关闭）: 打开菜单确认塔台状态，更新活跃槽位
        - 续延模式（开关开启）: 到间隔 → 打开菜单 → 校准 → 点击「全部激活」"""
        monitor_start = time.time()
        monitor_budget = self.TOWER_READ_MAX_SEC

        # 先收账：上一轮丢给后台的续延实测，结果回来了就据此校正排程
        self._collect_tower_async_measure()

        if self._tower_delay_deadline <= 0:
            if self.enable_auto_delay:
                try:
                    self._init_tower_countdown()
                except Exception as e:
                    self.log(f"🗼 [塔台] ⚠️ 重新初始化失败: {e}")
            # 塔台关闭不再是终态：靠 deadline 退避节流，到点仍要复查（可能已被玩家打开）
            if self._tower_delay_deadline <= 0:
                # 这里必须自己排下一次：续延关着时 deadline 本来就是 0，初始化失败也会
                # 落到这里；不留退避的话主循环每圈都从这条出口静默返回，状态监控永久停摆。
                # 续延开着用短档（30s）：这条是异常兜底，等 5 分钟可能让控制器在没人复查
                # 的情况下到期；纯监控没有时限压力，用长档免得每圈都开一次菜单。
                wait = (self.TOWER_ICON_RETRY_SEC if self.enable_auto_delay
                        else self.TOWER_OFF_RETRY_SEC)
                self._tower_delay_deadline = time.time() + wait
                self.log("🗼 [塔台] 这一圈没排上程，%.0fs 后再确认塔台状态" % wait)
                return False
        if time.time() < self._tower_delay_deadline:
            return False
        if not self._is_main_interface_ready(retries=1, interval=0.08):
            self._tower_detection_state = "unknown"
            self._tower_delay_deadline = time.time() + self.TOWER_DEFER_SEC
            self.log("🗼 [塔台] 不在主界面，延后 %.0fs" % self.TOWER_DEFER_SEC)
            return False
        if not self._is_tower_icon_visible():
            self._tower_detection_state = "unknown"
            # 快速重试只给前两次（多半是被弹窗临时遮挡），之后转为长退避，
            # 否则塔台长时间不可见时会变成每 5s 一条的刷屏热循环
            self._tower_icon_miss += 1
            wait = (5.0 if self._tower_icon_miss <= 2 else self.TOWER_ICON_RETRY_SEC)
            self._tower_delay_deadline = time.time() + wait
            self.log("🗼 [塔台] 未检测到塔台图标（连续第 %d 次），%.0fs 后重试"
                     % (self._tower_icon_miss, wait))
            return False
        self._tower_icon_miss = 0
        self._tower_delay_deadline = 0.0

        # ─── 打开菜单：两个模式共用，失败时单独退避，不与"读到空"混为一谈 ───
        self.log("🗼 [塔台] %s到期，打开菜单..."
                 % ("延时续延" if self.enable_auto_delay else "状态监控"))
        if not self._open_tower_menu(fast=True, budget_start=monitor_start,
                                     budget_sec=monitor_budget):
            self._tower_detection_state = "unknown"
            self._tower_open_fail_streak += 1
            wait = min(8.0 * (2 ** (self._tower_open_fail_streak - 1)), self.TOWER_OFF_RETRY_SEC)
            self._tower_delay_deadline = time.time() + wait
            self.log("🗼 [塔台] 菜单打不开（连续第 %d 次），%.0fs 后重试；"
                     "不据此判定塔台状态，也不计入续延失败"
                     % (self._tower_open_fail_streak, wait))
            self._close_tower_menu(fast=True)
            return True
        self._tower_open_fail_streak = 0
        times = self._read_tower_times(open_menu=False, fast=True,
                                       budget_start=monitor_start, budget_sec=monitor_budget)
        # 这一次进场是不是只为补槽位账（上一次续延后一个数字都没读到）？读到就先把旗标
        # 收掉：两条模式都算补上了，不留一枚会吞掉将来一次合法续延的死旗标。
        verify_only = self._tower_ledger_verify
        self._tower_ledger_verify = False

        # ─── 监控模式：仅确认塔台状态 ───
        if not self.enable_auto_delay:
            active = [t is not None and t > 0 for t in times]
            active_count = sum(active)
            self.log(f"🗼 [塔台] OCR: {times}，活跃: {active_count}/4")

            if active_count == 0:
                if any(t is None for t in times) and any(self._tower_active_slots):
                    self._tower_none_read_count += 1
                    if self._tower_none_read_count >= 3:
                        self.log("🗼 [塔台] 连续3次OCR空，判定塔台已关闭")
                        self._tower_disabled = True
                        self._tower_detection_state = "unknown"
                        self._tower_active_slots = [False, False, False, False]
                        self._tower_none_read_count = 0
                        # 全关不是终态：不排退避的话 deadline 留 0，复查跑一次就死
                        self._tower_delay_deadline = time.time() + self.TOWER_OFF_RETRY_SEC
                        if self._tower_was_active and self.enable_cancel_stand_filter:
                            self._tower_off_force_mode1 = True
                    else:
                        self._tower_detection_state = "unknown"
                        self._tower_delay_deadline = time.time() + 8.0
                        self._close_tower_menu(fast=True)
                        return True
                else:
                    self._tower_none_read_count = 0
                    self._tower_disabled = True
                    self._tower_detection_state = ("unknown" if any(t is None for t in times)
                                                   else "off")
                    self._tower_active_slots = [False, False, False, False]
                    self.log("🗼 [塔台] 全部关闭")
                    # 与 _handle_tower_found_closed 同口径：长退避后仍要复查
                    self._tower_delay_deadline = time.time() + self.TOWER_OFF_RETRY_SEC
                    if self._tower_was_active and self.enable_cancel_stand_filter:
                        self._tower_off_force_mode1 = True
            else:
                self._tower_none_read_count = 0
                self._tower_active_slots = active
                self._tower_detection_state = "on"
                valid_times = [t for t, a in zip(times, active) if a]
                max_time = max(valid_times)
                self._tower_delay_deadline = time.time() + max_time + 10
                slots_str = ",".join(str(i+1) for i, a in enumerate(active) if a)
                self.log(f"🗼 [塔台] 活跃: [{slots_str}]，{int(max_time)}s 后再次确认")
            self._close_tower_menu(fast=True)
            return True

        # ─── 延时模式：到期 → 全部激活 → OCR 验证 ───
        active = [t is not None and t > 0 for t in times]
        if sum(active) == 0:
            if any(t is None for t in times) and any(self._tower_active_slots):
                # 菜单确认已打开却一行数字都没读到，是 OCR 异常而非塔台关闭
                self._tower_none_read_count += 1
                self._tower_detection_state = "unknown"
                wait = max(self.DELAY_SKIP_RETRY_SEC,
                           8.0 * self._tower_none_read_count)
                self._tower_delay_deadline = time.time() + wait
                self.log("🗼 [塔台] ⚠️ 菜单内没读到倒计时（连续第 %d 次），%.0fs 后重试"
                         % (self._tower_none_read_count, wait))
                self._close_tower_menu(fast=True)
                return True
            self._tower_active_slots = [False, False, False, False]
            self._tower_detection_state = ("unknown" if any(t is None for t in times)
                                           else "off")
            self.log("🗼 [塔台] 检测到塔台已关闭")
            if self._tower_was_active and self.enable_cancel_stand_filter:
                self._tower_off_force_mode1 = True
            if self.enable_no_takeoff_mode:
                # 不起飞模式刻意只开 4 号控制器，不自动全开
                self._handle_tower_found_closed(menu_open=True)
                if any(t is None for t in times):
                    self._tower_detection_state = "unknown"
                return True
            # 自动续延已开启 → 塔台关闭不是终态，继续往下走「全部激活」把它开起来
            self._tower_disabled = False

        self._tower_none_read_count = 0
        self._tower_active_slots = active
        if any(active):
            self._tower_detection_state = "on"
        self.log(f"🗼 [塔台] 活跃: {[i+1 for i,a in enumerate(active) if a]}，OCR: {times}")
        valid_times = [t for t, a in zip(times, active) if a and t is not None and t > 0]

        if verify_only and valid_times:
            # 补账这一趟只为把「塔台开没开」写进槽位账，账在上面那行已经按读数写好；
            # 照实测剩余重排就走，别把补账当成到期续延再花一份银币
            # （2026-11-15 05:25 现场：补账那趟读到 4/4，顺手又激活了一次，59 分钟）。
            # 还是读不到数字时不短路：那一趟本来就是普通到期，照旧走续延。
            wait = self._tower_wait_from_remaining(min(valid_times))
            self._tower_delay_deadline = time.time() + wait
            self.log("🔬 [塔台] 槽位账已按这次读数补上（活跃 %d/4），%.0fs 后再进场"
                     % (sum(active), wait))
            self._close_tower_menu(fast=True)
            return True

        # ─── 校准：剩余时间已够撑到下一轮就不动手，避免把银币花在用不上的时长上 ───
        interval_sec = self._delay_interval_minutes() * 60
        # 跳过门槛只看「能不能撑到下一次进场（剩余 >= DELAY_TRIGGER_FLOOR_SEC）」：
        # 拿 interval 当基准在 units>=1 时恒不可达（稳态进场剩余≈300s；2026-11-22 HKG 剩 1721s 仍照买）。
        skip_floor_sec = self.DELAY_TRIGGER_FLOOR_SEC + self.DELAY_CALIBRATE_MARGIN_SEC
        if valid_times and min(valid_times) >= skip_floor_sec:
            wait = self._tower_wait_from_remaining(min(valid_times))
            self._tower_delay_deadline = time.time() + wait
            self.log(f"🗼 [塔台] 最短剩余 {int(min(valid_times))}s ≥ 进场门槛 {skip_floor_sec}s"
                     f"（{skip_floor_sec // 60} 分钟），本轮跳过（省银币），{wait}s 后再看")
            self._close_tower_menu(fast=True)
            return True

        # 执行「全部激活」
        self.log(f"🗼 [塔台] 到期续延：本次延长 {interval_sec // 60} 分钟")
        # 把刚读到的值当基线传下去，省掉续延流程里那次重复读
        self._perform_tower_delay(menu_already_open=True, baseline_times=times)
        self._close_tower_menu(fast=True)

    def _measure_tower_times(self, screen, fast=True, deadline=None):
        """在给定的一帧截图上识别四个控制器的倒计时，返回 (times, raw_by_slot)。

        判定顺序（2026-11-01 切 ONNX 优先，与花费/地勤同一档规则）：ONNX 高置信**且串里
        带 h/m 标记** → 直接采用、跳过模板阶梯；其余一律照旧跑阶梯并用阶梯的值（低置信
        ONNX 只在阶梯也空手时才补位）。切这一刀的理由是实测：真机一轮 4 槽模板阶梯 8.3 s
        （16:01 启动）与 9.6 s（15:37 续延），而同一帧上 ONNX 每槽只有几十毫秒。

        漏位防护没削：无 h/m 标记的串（'35s'）走阶梯交叉核，阶梯读出什么就用什么 ——
        那句"取更大值"注释防的就是这个，只是现在换成两道闸而不是一句 max。

        纯计算：只读 self.ocr / self.textocr 与几何候选，不碰 adb、不写共享状态，
        因此可以在子线程里跑（续延后的那次实测就是这么挪出主循环的）。"""
        times = [None, None, None, None]
        raw_by_slot = [set() for _ in range(4)]
        s = self._tower_src
        can_onnx = self.textocr.available() is not False
        for i, region in enumerate(self.TOWER_TIME_REGIONS):
            secs, conf, text, crop = None, 0.0, "", None
            if can_onnx and (deadline is None or time.time() < deadline):
                t0 = time.time()
                secs, conf, text, crop = self._tower_onnx_read(screen, i)
                s["read"] += 1
                s["ms"] += (time.time() - t0) * 1000
            s["n"] += 1
            if secs is not None and conf >= CONF_THRESHOLD and self._tower_time_marked(text):
                times[i], raw_by_slot[i] = secs, {text}
                s["onnx_high"] += 1
                continue
            tmpl_secs, tmpl_raw = self._tower_ladder_read(region, fast, deadline, screen)
            if tmpl_secs is not None:
                times[i], raw_by_slot[i] = tmpl_secs, tmpl_raw
                s["ladder_fallback"] += 1
            elif secs is not None and self._tower_time_marked(text):
                # 阶梯空手：带分钟位但分数不够的 ONNX 也比交回 None 便宜（None 只能等下一轮）。
                # 无分钟位的串（'35s'）不补 —— 那正是漏位形状，补进去就是把 8m35s 当 35s 用。
                times[i], raw_by_slot[i] = secs, {text}
                s["onnx_only"] += 1
            else:
                s["none"] += 1
            # 兜底这一路才双读对账：直采的那一路没有比较对象。模型根本不在的时候
            # 连对账都不做 —— 那条路要的就是"和切之前一模一样"。
            if can_onnx:
                self._tower_shadow(screen, i, tmpl_secs, deadline=deadline,
                                   onnx=(text, conf, secs, crop))
        if s["n"] >= s["printed"] + 20:
            # 按"跨过一个 20 槽的水位"打，不按 n%20==0：deadline 掐掉的轮次不满 4 槽，
            # 取模那条一路都可能永远差一格不出。
            s["printed"] = s["n"]
            fb = s["ladder_fallback"] + s["onnx_only"] + s["none"]
            self.log("📊 [塔台来源分桶] %d 槽：onnx直采 %d 阶梯兜底 %d 只有onnx %d 都读不出 %d"
                     "｜兜底率 %.0f%%｜onnx 均耗时 %.0fms（读 %d 次）"
                     % (s["n"], s["onnx_high"], s["ladder_fallback"], s["onnx_only"],
                        s["none"], 100.0 * fb / s["n"],
                        (s["ms"] / s["read"]) if s["read"] else 0.0, s["read"]))
        return times, raw_by_slot

    def _delay_interval_minutes(self):
        """当前生效的续延间隔（分钟）= 档位 × 10；档位为 0 时用默认 30 分钟。"""
        units = self.auto_delay_units
        if units <= 0:
            return self.DELAY_INTERVAL_DEFAULT_UNITS * self.DELAY_UNIT_MINUTES
        return units * self.DELAY_UNIT_MINUTES

    def _tower_wait_from_remaining(self, remaining_sec):
        """按塔台自己的剩余时间排下一次进场：等到只剩最低水位就进去续延。

        刻意不用「本轮完成时刻 + 间隔」：续延动作本身要吃掉几十秒塔台时钟，那样每轮
        净漏一个本轮耗时（实测 169s→139s→120s），几轮后就被游戏红灯接管。按剩余时间
        排程与本轮耗时无关，一轮即收敛到最低水位。
        """
        return max(float(self.DELAY_SKIP_RETRY_SEC),
                   int(remaining_sec) - self.DELAY_TRIGGER_FLOOR_SEC)

    def tower_remaining_sec(self):
        """塔台自己的剩余时间（秒）：最近一次实测值扣掉已流逝的时间。

        和「下一次进场倒计时」是两回事，界面上两行各显示一个。
        从没读到过数字（塔台关闭或尚未初始化）时返回 None。"""
        if self._tower_last_remaining is None:
            return None
        return max(0, int(self._tower_last_remaining
                          - (time.time() - self._tower_last_remaining_ts)))

    def tower_status(self):
        """给界面的只读快照：未检测 / 关闭 / 开启，以及最短剩余秒数。

        不借用 _tower_disabled：筛选兜底和初始化异常也会把它置真，只有检测路径
        写入的 _tower_detection_state 才能作为用户可见结论。"""
        state = getattr(self, "_tower_detection_state", "unknown")
        if state not in ("unknown", "off", "on"):
            state = "unknown"
        active_slots = sum(bool(v) for v in self._tower_active_slots)
        remaining = self.tower_remaining_sec() if state == "on" and active_slots else None
        if state == "on" and remaining is None:
            state = "unknown"
        return {"state": state, "remaining_sec": remaining,
                "active_slots": active_slots}

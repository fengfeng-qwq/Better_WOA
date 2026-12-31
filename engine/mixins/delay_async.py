# -*- coding: utf-8 -*-
"""WoaBot 的 delay_async（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

import threading
import time


class BotDelayAsyncMixin:
    def _start_tower_async_measure(self, pre_times, target, baseline_ts):
        """把续延后的那次实测丢到子线程：截图仍在主线程拿（菜单还开着），
        识别的 8~10 秒不占主循环。截图失败返回 False，调用方退回同步读。"""
        if self._tower_async and not self._tower_async.get("done"):
            return False     # 已有一个在跑：这次改同步读，别让在途结果被覆盖丢掉
        frame = self.adb.get_screenshot()
        if frame is None:
            return False
        self._tower_async = {"frame": frame, "pre": list(pre_times), "target": target,
                             "baseline_ts": baseline_ts, "started": time.time(),
                             "times": None, "done": False}
        threading.Thread(target=self._tower_async_worker, daemon=True).start()
        return True

    def _tower_async_worker(self):
        job = self._tower_async
        if not job:
            return
        try:
            times, _ = self._measure_tower_times(job["frame"], fast=True)
        except Exception as exc:
            times = [None, None, None, None]
            job["error"] = repr(exc)      # 不在子线程里 log()，交回主线程再打
        job["times"] = times
        job["done"] = True      # 结果先落位再置标志，主线程见 done 即可安全取

    def _collect_tower_async_measure(self):
        """取回后台识别结果并据此校正排程；返回是否处理了一个结果。"""
        job = self._tower_async
        if not job:
            return False
        if not job["done"]:
            if time.time() - job["started"] < self.TOWER_ASYNC_TIMEOUT_SEC:
                return False
            self._tower_async = None
            self._tower_detection_state = "unknown"
            self.log("🗼 [塔台] ⚠️ 后台识别未按时返回，沿用估算的排程")
            return True
        self._tower_async = None
        post_times = job["times"] or [None, None, None, None]
        if job.get("error"):
            self._tower_detection_state = "unknown"
            self.log(f"🗼 [塔台] ⚠️ 后台识别异常 {job['error']}，沿用估算的排程")
            return True
        got = [t for t in post_times if t is not None and t > 0]
        if got:
            self._tower_last_remaining = min(got)
            self._tower_last_remaining_ts = time.time()
        # 槽位账不在这里写：统一交给 _finish_tower_delay 按同一份 post_times 记，
        # 免得两条路径各写一套，其中一条把「塔台已开」漏掉。
        grew = self._delay_grew(job["pre"], post_times)
        self._finish_tower_delay(grew, post_times, job["pre"], job["target"],
                                 job["baseline_ts"], note="（后台实测校正）")
        return True

    def _register_delay_failure(self, note):
        """续延未确认成功：累计失败轮数，到上限自动关开关，并安排下一次尝试。"""
        self._delay_fail_streak += 1
        if self._delay_fail_streak >= self.DELAY_FAIL_LIMIT:
            self.enable_auto_delay = False
            self._delay_fail_streak = 0
            if self.config_callback:
                self.config_callback("auto_delay_enabled", False)
            # 关掉续延但保留状态监控：塔台活跃与否仍驱动筛选策略
            self._tower_delay_deadline = time.time() + 60
            self.log(f"🗼 [塔台] ❌ 连续 {self.DELAY_FAIL_LIMIT} 轮续延失败，"
                     f"已自动关闭塔台自动续延，请检查银币余额/塔台界面后手动开启")
        else:
            self._tower_delay_deadline = time.time() + 30
            self.log(f"🗼 [塔台] ❌ {note}（连续第 {self._delay_fail_streak} 轮），30s 后再次尝试")

    def _finish_tower_delay(self, grew, post_times, pre_times, target, baseline_ts, note=""):
        """按实测（读不到则按估算）确定下一次进场；数字没变长则按失败计一轮。"""
        got = [t for t in post_times if t is not None and t > 0]
        self._tower_detection_state = "on" if got else "unknown"
        if grew is False:
            # 弹窗流程走完但倒计时没变长：多半是银币不足被游戏拒了。只记失败，
            # 不重复点「全部激活」——万一是这次读歪了，重点就是白花一份银币。
            self.log(f"🗼 [塔台] ⚠️ 倒计时未变长（银币不足？），按失败计一轮{note}")
            self._register_delay_failure("倒计时未变长")
            return
        # 确认上账才清失败计数：弹窗走完不等于银币扣成功
        self._delay_fail_streak = 0
        if got:
            # 付费后这一帧可能只刷新了部分控制器（截图早于面板逐个重绘）：只要有一格
            # post 仍等于/小于续延前，min(got) 就会拿旧格当剩余，把下一次进场压到 60s。
            # 这种「部分刷新」不走 min，按「续延前最低剩余 + 本次延长 - 已流逝」估；
            # 全部刷新时才用 min(got)（槽位账仍统一按同一份 post_times 写）。
            stale = [i for i in range(4)
                     if post_times[i] is not None and post_times[i] > 0
                     and pre_times[i] is not None and pre_times[i] > 0
                     and post_times[i] <= pre_times[i]]
            if stale:
                base = [t for t in pre_times if t is not None and t > 0]
                remaining = ((min(base) if base else 0) + target * 60
                             - (time.time() - baseline_ts))
                # 卡片与下一次排程共用这份估算，避免旧格把剩余时间显示成 2 分钟。
                self._tower_last_remaining = max(0, int(remaining))
                self._tower_last_remaining_ts = time.time()
                src = "部分刷新，按估算剩余 %d 分钟" % (int(remaining) // 60)
            else:
                remaining = min(got)
                src = "实测剩余 %d 分钟" % (remaining // 60)
            # 读得出数字就按数字记槽位账。「塔台全开时仅停机位」那条规则只看
            # _tower_active_slots：账还停在续延之前读到的「全关」，筛选就照旧排进场
            # 任务，而塔台已经把这些活儿接走了 —— 2026-11-15 04:33 NGO 现场，续延
            # 成功之后 17 分钟一次降落都没点到，全程 进场超时 + 防卡死走满两轮。
            self._tower_active_slots = [t is not None and t > 0 for t in post_times]
            self._tower_was_active = True
        else:
            base = [t for t in pre_times if t is not None and t > 0]
            remaining = ((min(base) if base else 0) + target * 60
                         - (time.time() - baseline_ts))
            src = "剩余估算 %d 分钟" % (int(remaining) // 60)
        wait = self._tower_wait_from_remaining(remaining)
        self._tower_delay_deadline = time.time() + wait
        self.log(f"🗼 [塔台] ✅ 全部激活完成{note}，{src}，{int(wait) // 60} 分钟后再续延")
        if not got:
            # 一个数字都没读到 = 塔台到底开没开、槽位账对不对，手上没有证据。
            # 把复查提前到 TOWER_DEFER_SEC 之后（带守卫的那条路会重开菜单按读数补账），
            # 不拿「无证据」当「已确认」沿用二十几分钟。
            self._tower_delay_deadline = min(self._tower_delay_deadline,
                                             time.time() + self.TOWER_DEFER_SEC)
            self._tower_ledger_verify = True
            self.log("🔬 [塔台] 这次续延没读到任何倒计时，槽位账无法核对，"
                     "%.0fs 后补一次复查" % self.TOWER_DEFER_SEC)

    def _finish_tower_delay_success(self, pre_times, target, pre_read_ts):
        """弹窗流程已确认续延：把实测丢到子线程，先按估算排程，结果回来再校正。"""
        base = [t for t in pre_times if t is not None and t > 0]
        self.sleep(0.6)      # 等面板刷新出新的倒计时，再截这一帧
        if self._start_tower_async_measure(pre_times, target, pre_read_ts):
            est = (min(base) if base else 0) + target * 60 - (time.time() - pre_read_ts)
            wait = self._tower_wait_from_remaining(est)
            self._tower_delay_deadline = time.time() + wait
            self.log(f"🗼 [塔台] ✅ 全部激活完成，估算剩余 {int(est) // 60} 分钟，"
                     f"{int(wait) // 60} 分钟后再续延（后台识别中，结果回来会校正）")
            return
        # 截不到帧（ADB 抖动）→ 退回同步读一次
        grew, post_times = self._read_and_check_delay(pre_times)
        self._finish_tower_delay(grew, post_times, pre_times, target, pre_read_ts)

    def _perform_tower_delay(self, menu_already_open=False, baseline_times=None):
        """执行一次塔台续延：打开菜单(如需) → 「全部激活」→ 拖滑条到间隔档位 → 确认。

        续延量 = 间隔（≤120 分钟，游戏滑条物理上限内一次完成，不再累加续延）。
        成功后按「续延后实测的剩余时间」排下一次进场；失败时按 关窗重试×2 → 回主界面
        重开菜单 兜底。
        menu_already_open=True 时假设菜单已打开、无需关窗重开。
        baseline_times：调用方刚读到的倒计时，直接当校验基线，省掉这里再读一次；
        传 None 时用「上次实测 − 已流逝时间」推算（红灯路径就是这种，它不再前读）。"""
        self._tower_detection_state = "unknown"
        self.log(f"🗼 [塔台] 开始延时操作，菜单已打开: {menu_already_open}")
        # 确保菜单打开
        if not menu_already_open:
            self.close_window()
            self.sleep(0.3)
            if not self._open_tower_menu():
                self.log("🗼 [塔台] ⚠️ 菜单打开失败，30s 后再次尝试")
                self._tower_delay_deadline = time.time() + 30
                return

        target = self._delay_interval_minutes()
        if baseline_times is not None:
            pre_times = list(baseline_times)
            if any(t and t > 0 for t in pre_times):
                pre_read_ts = self._tower_last_remaining_ts or time.time()
            else:
                # 这次现读一个数字都没有（塔台本来就关着）→ 基准时刻只能是现在。
                # 拿上次实测的时刻顶上来，会跨小时甚至跨机场，估出「剩余 -39 分钟」
                # 这种负数（2026-11-15 06:41 NGO 现场：基线是 05:26 在同一个机场
                # 激活时读的，75 分钟后的这次续延照它推算）。
                pre_read_ts = time.time()
        else:
            pre_read_ts = time.time()
            if self._tower_last_remaining is not None:
                est = int(self._tower_last_remaining - (pre_read_ts
                                                       - self._tower_last_remaining_ts))
                pre_times = [est if est > 0 else None] * 4
            else:
                pre_times = [None] * 4
        self.log(f"🗼 [塔台] 本次延长 {target} 分钟，基线 {pre_times}")

        ok = self._do_delay_all(target)
        if ok:
            # 弹窗流程确认成功 → 实测交后台线程，主循环不陪它等那 8~10 秒
            self._finish_tower_delay_success(pre_times, target, pre_read_ts)
            self._close_tower_menu()
            return

        # UI 没确认：先同步读一次数字兜底（弹窗判定漏判但实际加上去了的情况）
        grew, post_times = self._read_and_check_delay(pre_times)
        ok = grew is True
        if grew is None:
            self.log("🗼 [塔台] ⚠️ 未读到倒计时，暂按弹窗流程的结果处理")

        # 重试：关窗后重新点击（最多 2 次）
        for retry in range(2):
            if ok:
                break
            self.log(f"🗼 [塔台] ⚠️ 延时未确认，关窗重试 ({retry+1}/2)...")
            self.close_window()
            self.sleep(0.5)
            ok = self._do_delay_all(target)
            if not ok:
                ok, post_times = self._read_and_check_delay(pre_times)

        # 仍失败：退回主界面，重新打开菜单再试一次
        if not ok:
            self.log("🗼 [塔台] ⚠️ 关窗重试仍失败，退回主界面后重开菜单...")
            self.close_window()
            self.sleep(0.3)
            self.wait_and_click('back.png', timeout=3.0, click_wait=0.5, random_offset=2)
            self.sleep(0.5)
            if self._open_tower_menu():
                ok = self._do_delay_all(target)
                if not ok:
                    ok, post_times = self._read_and_check_delay(pre_times)

        if not ok:
            self._register_delay_failure("重试失败")
            self._close_tower_menu()
            return

        # 阶梯里靠数字救回来的成功：直接按这次实测排程
        self._tower_disabled = False
        self._tower_was_active = True
        self._finish_tower_delay(True, post_times, pre_times, target, pre_read_ts)
        self._close_tower_menu()

    def _check_and_perform_auto_delay(self, screen=None):
        """红灯最高优先级检测：发现任意塔台红灯 → 立即打开菜单 → 点击「全部激活」。"""
        if not self.enable_auto_delay or self._tower_disabled:
            return False
        if time.time() < self.doing_task_forbidden_until:
            return False

        if screen is None:
            screen = self.adb.get_screenshot()
        if screen is None:
            return False
        if not self._is_tower_icon_visible(screen):
            return False

        is_triggered = False
        for (x, y) in self._tower_check_points():
            try:
                b, g, r = screen[y, x]
                if self._is_point_red(int(b), int(g), int(r)):
                    is_triggered = True
                    break
            except Exception:
                pass

        if is_triggered:
            self._tower_detection_state = "unknown"
            self.log("🚨 [最高优] 监测到塔台红灯！立即打开菜单全部激活")
            self.close_window()
            self.sleep(0.3)
            if not self._open_tower_menu():
                self.log("🗼 [塔台] ⚠️ 红灯触发但菜单打开失败，30s 后再试")
                self._tower_delay_deadline = time.time() + 30
                return True
            # 红灯本身就是「需要续延」的像素证据，不再前读一次（非 fast 要 25 秒，
            # 而这条路径恰恰是在余量快见底时才进来的）。基线由上次实测倒推，
            # 活跃掩码和下一次排程都由续延后那次实测给出。
            self._perform_tower_delay(menu_already_open=True)
            self._close_tower_menu()
            return True
        return False

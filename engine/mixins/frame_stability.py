# -*- coding: utf-8 -*-
"""WoaBot 的 frame_stability（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from core.stability import FrameStability
from core.stability import thumbnail as _thumb
import time


class BotFrameStabilityMixin:
    def _note_frame(self, frame):
        """被动记账：把循环里本来就要取的那一帧喂进稳定度状态机。

        为什么不靠 `_wait_stable`：那条路挂在 `_verify_and_redirect` 里，而那个函数
        第一行就 `if self.enable_speed_mode: return True` —— 这份配置 speed_mode 是
        开的，真机上它一次都没跑过（它的汇总行写「N 次」，日志里 0 条；只有这里
        写「N 帧」的那 4 条）。改成"用已经在手上的帧"，零额外截图。

        这一版**只观察不拦点击**：先量清"点击落在稳帧还是不稳帧上"，再决定要不要拿
        它当闸门 —— 直接拦有可能把流程饿死（雷达画面一直有飞机在动）。
        真机 23:25 起 200 帧量到了：未稳 82~86%，相似度 p50 0.946~0.955、p95 1.000、
        最低 0.361。0.98 这道门五帧里过不去四帧，当闸门就是把每次开卡都变成等满预算。
        顺带把 `_last_thumb` 记在这里，`settle_sim` 才有数据来源。返回 (stable, sim)。
        """
        if frame is None:
            return False, None
        st = getattr(self, '_frame_stab', None)
        if st is None:
            st = self._frame_stab = FrameStability(sim_threshold=self.FRAME_STABLE_SIM,
                                                   need=self.FRAME_STABLE_NEED)
        sim_prev = st.last_similarity
        stable = st.is_stable(frame)
        self._last_thumb = _thumb(frame)
        self._stab_calls = getattr(self, '_stab_calls', 0) + 1
        if not stable:
            self._stab_unstable = getattr(self, '_stab_unstable', 0) + 1
        wq = getattr(self, '_stab_sims', None)
        if wq is None:
            from collections import deque
            wq = self._stab_sims = deque(maxlen=200)
        if sim_prev is not None:
            wq.append(sim_prev)
        if self._stab_calls % 50 == 0 and wq:
            srt = sorted(wq)
            self.log("📈 [稳定] %d 帧：未稳 %d（%.0f%%）相似度 p50 %.3f p95 %.3f 最低 %.3f"
                     % (self._stab_calls, self._stab_unstable,
                        100.0 * self._stab_unstable / self._stab_calls,
                        srt[len(srt) // 2],
                        srt[min(len(srt) - 1, int(len(srt) * 0.95))], srt[0]))
        return stable, sim_prev

    def _wait_stable(self, budget=0.6):
        """取一帧"画面已经稳住"的图；超预算就把最后一帧交出去。

        稳定是**偏好不是闸门**：截图本身要 0.4~1.4s，0.6s 常常只够看 1~2 眼，
        真把"必须稳定"当条件就会退化成什么都不干。所以超时照样往下走，但把
        等没等到、等了多久记下来 —— 每 50 次汇总一行，验收要看的就是这几个数。
        返回 (frame, stable, waited_s)。
        """
        st = FrameStability(sim_threshold=self.FRAME_STABLE_SIM,
                            need=self.FRAME_STABLE_NEED)
        t0 = time.time()
        frame = self.adb.get_screenshot()
        if frame is None:
            return None, False, time.time() - t0
        stable = st.is_stable(frame)
        frames = 1
        while not stable and (time.time() - t0) < budget:
            self.sleep(0.05)
            f2 = self.adb.get_screenshot()
            if f2 is None:
                break
            frames += 1
            frame = f2
            stable = st.is_stable(frame)
        waited = time.time() - t0
        # 存下这一帧的缩略图，给降落的 settle_sim 当"稳定后的那一帧"。
        # 存缩略图而不是原帧：原帧可能被下层复用/覆盖，230KB 的小图不会。
        self._last_thumb = _thumb(frame)
        self._stab_calls = getattr(self, '_stab_calls', 0) + 1
        if not stable:
            self._stab_unstable = getattr(self, '_stab_unstable', 0) + 1
        self._stab_wait_sum = getattr(self, '_stab_wait_sum', 0.0) + waited
        self._stab_frames = getattr(self, '_stab_frames', 0) + frames
        self._stab_worst = max(getattr(self, '_stab_worst', 0.0), waited)
        wq = getattr(self, '_stab_waits', None)
        if wq is None:
            from collections import deque
            wq = self._stab_waits = deque(maxlen=200)
        wq.append(waited)
        if self._stab_calls % 50 == 0:
            srt = sorted(wq)
            p50 = srt[len(srt) // 2]
            p95 = srt[min(len(srt) - 1, int(len(srt) * 0.95))]
            self.log("📈 [稳定] %d 次：未稳 %d（%.0f%%）p50 %.2fs p95 %.2fs 最长 %.2fs "
                     "平均取 %.1f 帧"
                     % (self._stab_calls, self._stab_unstable,
                        100.0 * self._stab_unstable / self._stab_calls,
                        p50, p95, self._stab_worst,
                        self._stab_frames / self._stab_calls))
        return frame, stable, waited

    def _verify_and_redirect(self, expected_status_img, fast_first=False):
        if self.enable_speed_mode: return True
        status_map = [
            ('status_stand.png', self.handle_stand_task),
            ('status_takeoff.png', self.handle_takeoff_task),
            ('status_taxiing.png', self.handle_taxiing_task),
            ('status_approach.png', self.handle_approach_task),
            ('pending_approach.png', self.handle_approach_task),
            ('status_ice.png', self.handle_ice_task),
            ('status_doing.png', self.handle_vehicle_check_task)
        ]

        # 构建别名：属于同一 handler 的图标互为等价
        _handler_aliases = {}
        for img, h in status_map:
            _handler_aliases.setdefault(h, []).append(img)
        _expected_aliases = _handler_aliases.get(
            dict(status_map).get(expected_status_img), [expected_status_img])

        x, y, w, h = self.REGION_STATUS_TITLE

        def _scan_statuses(full_screen):
            specs = [(img, img, 0.7, (x, y, w, h)) for img, _ in status_map]
            # 第二道兜底：列表右栏那个红色 "--" 是第一道；这里再看卡片左下的按钮本体。
            # 全屏匹配（region=None），和 _landing_match 一样 —— 打的是同一个槽位。
            specs.append(('assign_route.png', 'assign_route.png',
                          self.ASSIGN_ROUTE_CONF, None))
            return self._batch_locate_on_screen(full_screen, specs)

        def _no_route(hits):
            """命中「指派航线」= 这架要玩家手动指派航线，脚本别碰它。"""
            if not hits.get('assign_route.png'):
                return False
            self.log("⏭ [跳过] 航班暂无航线（需手动指派航线），关闭窗口")
            self.close_window()
            return True

        # 以前是"两次取帧 + sleep(0.08)"硬重试：游戏在播动画/翻页时那两帧都是半成品，
        # 分数落在中间地带。现在改成"等到画面稳定，最多 0.6s"；超时也照用最后一帧。
        for attempt in range(2):
            # fast_first：先拿一张当前帧直接判（省掉画面有飞机动时的 0.6s 等稳白等）；
            # 匹配不上再走 _wait_stable 等稳复核，不降低判准率。
            if attempt == 0 and fast_first:
                full_screen = self.adb.get_screenshot()
            else:
                full_screen, _stable, _waited = self._wait_stable(0.6)
            if full_screen is None: continue
            status_hits = _scan_statuses(full_screen)
            if _no_route(status_hits):
                return False
            # 接受期望图标或其别名
            if any(status_hits.get(alias) for alias in _expected_aliases):
                return True
            if attempt == 0:
                self.sleep(0.08)

        self.log(f"   -> 状态校验不匹配 ({expected_status_img})，尝试纠错...")
        full_screen = self.adb.get_screenshot()
        if full_screen is None: return False
        status_hits = _scan_statuses(full_screen)
        if _no_route(status_hits):
            return False
        found = next((img for img, _ in status_map if status_hits.get(img)), None)
        if found:
            for img, handler in status_map:
                if img == found:
                    if img == 'status_doing.png' and time.time() <= self.doing_task_forbidden_until:
                        self.log("   -> ⏳ Doing 任务尚在6秒冷却中，关闭窗口")
                        self.close_window()
                        return False
                    self.log(f"   -> ↪️ 自动跳转至: {img}")
                    try:
                        handler()
                    except TypeError:
                        handler(None)
                    return False
        # 过渡画面可能还未完全渲染，稍等后最终尝试
        self.sleep(0.15)
        full_screen = self.adb.get_screenshot()
        if full_screen is not None:
            status_hits = _scan_statuses(full_screen)
            if _no_route(status_hits):
                return False
            if status_hits.get(expected_status_img):
                return True
            # 任何已知状态都接受，自行跳转
            found = next((img for img, _ in status_map if status_hits.get(img)), None)
            if found:
                for img, handler in status_map:
                    if img == found:
                        if img == 'status_doing.png' and time.time() <= self.doing_task_forbidden_until:
                            self.log("   -> ⏳ Doing 任务尚在6秒冷却中，关闭窗口")
                            self.close_window()
                            return False
                        self.log(f"   -> ↪️ 自动跳转至: {img}")
                        try:
                            handler()
                        except TypeError:
                            handler(None)
                        return False
        self.log("   -> 未知状态，平滑退出")
        self.close_window()
        return False

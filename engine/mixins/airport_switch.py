# -*- coding: utf-8 -*-
"""WoaBot 的 airport_switch（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from core.airport_id import LIST_TAP_X
from core.airport_id import read_airport
from simple_ocr import StopSignal
import os
import time


class BotAirportSwitchMixin:
    def _airport_identity_check(self, frame):
        """每 30s 认一次主界面徽章三字码，和当前档不同就交给桥切档。

        三条"不做"比"做"更要紧：

        * **认不出来不切** —— 切错档等于把另一个机场的覆盖键打到正在跑的架次上，
          而读错一次只要等下一拍。判据是形状（3 个大写字母），不是置信度。
        * **暂停中不切** —— 用户按暂停就是要一切停在原样，这时改配置是最坏时机。
        * **没有桥不切** —— `airport_callback` 为 None（裸跑/单测）时只更新缓存，
          一个文件都不碰。

        落盘与逐键 apply 全在桥里（它才拿得住 config 的路径），这里只负责"发现了什么"
        和"把结果说给人听"。日志行不带 ⚠️/超时 —— 那两个串会喂防卡死计数。
        """
        now = time.time()
        if now < self._next_airport_check:
            return
        self._next_airport_check = now + self.AIRPORT_CHECK_SEC
        if self.paused or not self.running:
            return
        # 没装模型/没 onnxruntime 的机器要完全静默 —— 不然每 30s 就是一行
        # "读到 '' conf 0.00"，把那台机器的日志刷成噪声，而它其实什么都没坏。
        if self.textocr.available() is False:
            return
        if frame is None:
            if self.adb is None:
                return
            # 锚点那一步可能自己截了帧又丢了；这里补一张，30s 一次不心疼
            frame = self.adb.get_screenshot()
            if frame is None:
                return
        code, conf, raw = read_airport(self.textocr, frame,
                                       getattr(self, "AIRPORT_CODE_ROIS",
                                               self.REGION_AIRPORT_CODE))
        if not code:
            self.log("🔬 [机场] 三字码没认出来（读到 %r conf %.2f），保持 %s 档"
                     % (raw, conf, self.airport_current or "无档"))
            return
        prev = self.airport_current
        if code == prev:
            return
        self.airport_current = code
        if self.airport_callback is None:
            return
        try:
            r = self.airport_callback(code, prev) or {}
        except Exception as e:
            self.log("🔬 [机场] 切档没做成（%s: %s），下次再试"
                     % (type(e).__name__, e))
            return
        if r.get("error"):
            self.log("🔬 [机场] 切到 %s 失败：%s" % (code, r["error"]))
            return
        applied = r.get("applied") or []
        self.log("🛫 [机场档] 已切到 %s（%s→%s）覆盖 %d 键"
                 % (code, r.get("prev_note") or prev or "无档",
                    r.get("note") or code, len(applied)))
        for k in (r.get("needs_restart") or []):
            self.log("🛫 [机场档] %s 只在启动时读，重启脚本后才生效" % k)
        for k in (r.get("refused") or []):
            self.log("🔬 [机场档] %s 不在可覆盖键白名单里，这一档里它被跳过" % k)
        for k, e in sorted((r.get("errors") or {}).items()):
            self.log("🔬 [机场档] %s 没打上去：%s" % (k, e))

    def _airport_rotation_check(self):
        """到点就把 bot 换到下一段机场。只在主界面锚点命中的那一帧之后才问。

        为什么挂在 _periodic_15s_check 里而不是另开一个定时线程：轮转的前提是"现在
        走得开"，而只有主界面锚点说了算 —— 正在过场或加载时切，等于把一次 30s 的进场
        插进另一段进场里。切换一启动画面就换了，所以这里刻意不把 caller 那帧传下去，
        每一步都自己重新截帧。

        返回值：True=这一拍真的动手切了机场（成或败都算），caller 手里那帧已经过期，
        不该再拿它继续判视角/筛选；False=没到点/没在跑，caller 那帧仍然有效。
        """
        plan = self.airport_rotation_plan
        if not plan.active or self.paused or not self.running:
            return False
        now = time.time()
        target = plan.due(now, paused=self.paused, current=self.airport_current)
        if not target:
            return False
        prev = self.airport_current
        ran = plan.elapsed_min(now)        # finish 之后就拿不到了
        idx = plan.index_of(target)
        ok = False
        try:
            ok = self._switch_airport(target)
        except StopSignal:
            plan.finish(time.time(), False, target)
            raise
        except Exception as e:
            self.log("🔬 [轮转] 切换出了点意外（%s: %s），跳过本段"
                     % (type(e).__name__, e))
        plan.finish(time.time(), ok, target)
        self.log("🛫 [轮转] 第 %s 段 %s→%s，上一段实跑 %s 分钟，%s"
                 % ("?" if idx is None else idx + 1, prev or "无档", target,
                    "未知" if ran is None else "%.1f" % ran,
                    "已确认" if ok else "没确认上"))
        if ok:
            # 刚确认过主界面，把两个节拍都归零：否则下一圈会拿切换前那一帧去判卡死
            self.last_seen_main_interface_time = time.time()
            self.last_periodic_check_time = 0.0
            # 塔台/不起飞的判定状态需要按新机场重检测，不能沿用上一个机场的结论
            self._reinit_tower_for_airport()
        # 不论成败都动手切过：菜单/进场已经把画面换掉，caller 那帧过期了
        return True

    def _reinit_tower_for_airport(self):
        """换机场后把塔台/不起飞的判定状态清零，并排一次延后复查。

        轮转切到新机场时，徽章和机场档都已切过去，但塔台那一组状态
        （_tower_delay_deadline / _tower_active_slots / _tower_disabled /
        _tower_off_force_mode1）和不起飞策略仍是上一个机场读出来的。不清零的话，
        新机场会沿用旧机场的塔台结论来决定筛选/不起飞行为，直到旧机场排下的那次
        复查到期（可能长达一个续延间隔或 TOWER_OFF_RETRY_SEC）——这正是「只有第一个
        机场检测塔台、后续机场整轮沿用」的复发根因。

        清零之后**不就地重检测**：切换刚落地那一秒画面还在 3D→2D 的过渡里
        （2026-11-15 04:32 SXM→NGO 现场：+0.12s 读到「图标全灰，判定塔台已关闭」，
        +0.57s 周期检查才发现视角仍是 3D），而 `_init_tower_countdown` 的这条短路
        排在 `_is_main_interface_ready` **前面**，等于拿过渡帧定塔台状态；判成「已关
        闭」又会让下一圈立刻开菜单做整套「全部激活」，和同一秒内的视角切换、右栏补查
        抢同一块屏幕。改成把 deadline 排到 TOWER_DEFER_SEC 之后，交给带守卫的
        `_check_tower_countdown` 用落定后的画面重读——它不在主界面时自己会再延后。
        代价是续延最多晚 8 秒，而间隔本身是 30 分钟。

        右栏筛选同样不在这里补查：本方法由 _periodic_15s_check（经
        _airport_rotation_check）调起，再调一次就是重入，外层会拿切换前的旧帧把刚设
        好的右栏又改坏；只置 _filter_recheck_pending 交给下一圈用新帧干净补查。
        """
        # 塔台判定状态归零（默认值与 init_core / init_templates 一致）
        self._tower_disabled = False
        self._tower_detection_state = "unknown"
        self._tower_active_slots = [False, False, False, False]
        self._tower_was_active = False
        self._tower_off_force_mode1 = False
        self._tower_none_read_count = 0
        self._tower_icon_miss = 0
        self._tower_open_fail_streak = 0
        self._tower_ledger_verify = False
        # 上一个机场实测到的剩余时间对新机场毫无意义，留着只会被当成基线倒推
        self._tower_last_remaining = None
        self._tower_last_remaining_ts = 0.0
        # 旧机场的后台 OCR 可能随后才完成；丢弃句柄，别让它把结果写回新机场。
        self._tower_async = None
        # 不起飞策略归零：按新机场的塔台像素重新推导，不继承旧机场的确认
        self._no_takeoff_last_strategy = 'stand_only'
        self._no_takeoff_strategy_stable_count = 0
        # 排到未来而不是留 0.0：留 0 会让 _check_tower_countdown 每圈重入初始化
        self._tower_delay_deadline = time.time() + self.TOWER_DEFER_SEC
        note = ("" if self._tower_check_should_run()
                else "（生命周期/自动续延/塔台全开仅停机位都没开，期间不会自动重读）")
        self.log("🔬 [轮转] 换机场：塔台状态已清零，%.0fs 后按新机场重读%s"
                 % (self.TOWER_DEFER_SEC, note))
        # 右栏筛选延迟到下一圈用新帧补查（见 docstring：避免重入 + 旧帧改坏新筛选）
        self._filter_recheck_pending = True

    def _switch_airport_once(self, target):
        """走一遍完整切换：进选择页 → 找到并点中 target → 进场 → 用徽章确认。"""
        if self.textocr.available() is False:
            self.log("🔬 [轮转] 这台机器没装 OCR，认不出也确认不了，轮转不动作")
            return False
        if not self._airport_open_select_page():
            return False
        card_y = self._airport_list_seek(target)
        if card_y is None:
            self.log("🔬 [轮转] 列表里没找到 %s（最多滚 %d 屏）"
                     % (target, self.AIRPORT_LIST_MAX_PAGES))
            self._airport_go_home()
            return False
        self.adb.click(LIST_TAP_X, card_y, random_offset=4)
        self.sleep(0.8)
        if not self._airport_selected(target):
            self._airport_go_home()
            return False
        if not self._airport_click_start(card_y):
            self._airport_go_home()
            return False
        if self._wait_for_template('main_interface.png', self.REGION_MAIN_ANCHOR,
                                   90.0) is None:
            # _wait_for_template 两种 None：真等满了 90s，和中途被暂停打断。
            # 先分掉后者，否则日志会说"没回主界面"而其实是用户按了暂停。
            # 也不写「超时」两个字 —— 那会喂防卡死计数并真去点 back/cancel。
            if self._rotation_paused_out("等回主界面"):
                return False
            self.log("🔬 [轮转] 点了「开始」但 90s 内没回主界面，交回主循环")
            return False
        self.sleep(1.0)
        frame = self.adb.get_screenshot()
        self._next_airport_check = 0.0
        # 认徽章这一步同时负责把机场配置档切过去（T7 那条路），这里不另开一份逻辑。
        # 确认只认徽章：加载页的背景是随机机场实景，拿它当证据会读出一个跟目标无关的
        # 机场名（findings §5.3）。
        self._airport_identity_check(frame)
        if self.airport_current == target:
            return True
        self.log("🔬 [轮转] 进场后徽章是 %s，不是 %s"
                 % (self.airport_current or "没认出来", target))
        return False

    def _switch_airport(self, target, attempts=2):
        """把当前机场换成 target。返回值是"主界面徽章真读到了 target"。

        规格给的是"确认失败重试 1 次"：两次都是完整重走一遍（不是只重点一次「开始」），
        因为失败大多出在点卡片那一步，重走一遍的成本比诊断便宜。
        """
        for attempt in range(1, attempts + 1):
            if attempt > 1:
                self.log("🛫 [轮转] 重试一次切到 %s" % target)
            if self._switch_airport_once(target):
                return True
            if not self.running or self.paused:
                return False
        return False

    def _rotation_paused_out(self, where):
        """切换路上碰上暂停就收手并按"这一没做成"报出去。

        用户按暂停要的是"一切停在原样"，硬把剩下的点击做完等于替他决定；停止则不归
        这里管 —— `_check_running` 会把 StopSignal 一路抛上去。
        """
        if not self.paused:
            return False
        self.log("🔬 [轮转] 暂停中，%s 就此打住" % where)
        return True

    def _run_pending_detection(self, list_roi_img):
        """按行识别：每行只保留该行内置信度最高的类型，避免跨行竞争导致相似图标误判。"""
        base_defs = [
            ('pending_ice.png', self.handle_ice_task, 0.76, 'ice', 'task_ice'),
            ('pending_repair.png', self.handle_repair_task, 0.76, 'repair', 'task_repair'),
            ('pending_doing.png', self.handle_vehicle_check_task, 0.80, 'doing', 'task_doing'),
            ('pending_approach.png', self.handle_approach_task, 0.72, 'approach', 'task_approach'),
            ('pending_taxiing.png', self.handle_taxiing_task, 0.76, 'taxiing', 'task_taxiing'),
            ('pending_takeoff.png', self.handle_takeoff_task, 0.76, 'takeoff', 'task_takeoff'),
            ('pending_stand.png', self.handle_stand_task, 0.76, 'stand', 'task_stand')
        ]
        try:
            conf_override = float(os.environ.get("LIST_DETECT_CONF", "0"))
        except ValueError:
            conf_override = 0
        task_defs = [
            (n, h, conf_override if conf_override > 0 else c, t)
            for n, h, c, t, module_name in base_defs
            if self._is_module_enabled(module_name)
        ]
        ROW_HEIGHT = 24

        all_matches = []
        for img_name, handler, conf, t_type in task_defs:
            found = self._fast_locate_all(list_roi_img, img_name, confidence=conf)
            for item in found:
                rel_cx, rel_cy = item['center']
                abs_cx = rel_cx + self.LIST_ROI_X
                abs_cy = rel_cy
                type_for_logic = 'stand' if t_type == 'stand' else ('doing' if t_type == 'doing' else 'other')
                all_matches.append({
                    'y': rel_cy, 'center': (abs_cx, abs_cy), 'handler': handler, 'name': img_name,
                    'score': item['score'], 'type': type_for_logic, 'raw_type': t_type
                })

        if not all_matches:
            return [], []

        # 按 y 先排序，再线性分组，避免 used+全表扫描导致的 O(n^2) 开销。
        all_matches.sort(key=lambda d: d['y'])
        final_tasks = []
        i = 0
        n = len(all_matches)
        while i < n:
            row = [all_matches[i]]
            row_anchor = all_matches[i]['y']
            j = i + 1
            while j < n and abs(all_matches[j]['y'] - row_anchor) <= ROW_HEIGHT:
                row.append(all_matches[j])
                j += 1
            best = max(row, key=lambda x: x['score'])
            final_tasks.append(best)
            i = j

        return all_matches, final_tasks

# -*- coding: utf-8 -*-
"""WoaBot 的 landing_judge（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from core.slotfamily import SlotFamily
from core.stability import similarity as _sim
from core.stability import thumbnail as _thumb
import cv2
import hashlib
import os
import time


class BotLandingJudgeMixin:
    def _family_scores(self, screen):
        """在底部动作区上给整族黄底按钮各打一分（11 个模板 × 340x130 实测约 22ms）。"""
        x, y, w, h = self.REGION_BOTTOM_ROI
        roi = screen[y:y + h, x:x + w]
        if roi is None or roi.size == 0 or roi.ndim != 3:
            return {}
        g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        out = {}
        for n in self.FAMILY_SLOT_NAMES:
            p = self.icon_path + n + '.png'
            if not os.path.exists(p):
                continue
            t = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
            if t is None or g.shape[0] < t.shape[0] or g.shape[1] < t.shape[1]:
                continue
            out[n] = float(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED).max())
        return out

    def _family_shadow(self, screen, center, tag):
        """降落判定点的族判据**影子**：只报"族判据会不会否决这次点击"，不改判定。

        为什么还要真机数据：规格 §5 要决定的是"要不要拿族判据替掉 0.96"，可现有 176 张
        裁片只有 6 种唯一画面、4 个正样本，离线两个刻度只差 0.0034，分不出高下。要替
        就得先看见两者在真帧上的不一致率。

        只在命中点落在底部动作区时才算 —— 族是那一排黄底按钮的族，全屏别处的相似像素
        不在这个族里，比了也是假数。
        """
        if screen is None or getattr(screen, 'shape', None) is None or screen.ndim != 3:
            return
        self._fam_n = getattr(self, '_fam_n', 0) + 1
        if self._fam_n % self.FAMILY_SHADOW_EVERY:
            return
        x, y, w, h = self.REGION_BOTTOM_ROI
        if not center or not (x <= center[0] <= x + w and y <= center[1] <= y + h):
            self._fam_offroi = getattr(self, '_fam_offroi', 0) + 1
            return
        scores = self._family_scores(screen)
        if 'landing_permitted' not in scores:
            return
        fam = getattr(self, '_slot_family', None)
        if fam is None:
            fam = self._slot_family = SlotFamily("bottom_slot",
                                                 {k: v for k, v in scores.items()},
                                                 min_margin=self.FAMILY_MIN_MARGIN,
                                                 min_obs=self.FAMILY_MIN_OBS)
        winner, _conf = fam.rank(scores)
        fam.observe(scores, winner)
        ok, note = fam.decide(scores, 'landing_permitted', self.LANDING_PERMITTED_CONF)
        thr = (self._last_match_score or 0.0) >= self.LANDING_PERMITTED_CONF
        s = self._fam_stat = getattr(self, '_fam_stat', {"n": 0, "agree": 0, "diff": 0})
        s["n"] += 1
        if ok == thr:
            s["agree"] += 1
        else:
            s["diff"] += 1
        self.log("🔬 [族影子] 第%d次 tag=%s 全屏分=%.4f 区内的分=%.4f 现阈值=%s｜%s｜%s"
                 % (self._fam_n, tag, self._last_match_score, scores['landing_permitted'],
                    "点" if thr else "不点", note, "一致" if ok == thr else "不一致"))
        if s["n"] % 20 == 0:
            self.log("📊 [族影子] %d 次：与现阈值一致 %d 不一致 %d｜命中点在区外跳过 %d 次"
                     % (s["n"], s["agree"], s["diff"], getattr(self, '_fam_offroi', 0)))

    def _landing_match(self, screen, tag):
        """全屏找「落地许可」，返回 (分数, 中心)。

        两件事和原先不一样，都是有原因的：
        1) 位置一律拿得到，命中与否由调用方拿分数和 LANDING_PERMITTED_CONF 比 ——
           灰区里那批"低分假阳性"也得有位置，否则裁不出片。
        2) 分数落在灰区 [0.86,0.96] 时存一张裁片 + 一行 manifest，事后能复算阈值。
           去重由采样器按画面内容哈希做（同一种画面每天只留几张）—— 原先按
           (tag, 分数, 中心) + 8 秒去重，结果 117 张里 113 张字节完全相同。
        """
        path = self.icon_path + 'landing_permitted.png'
        conf = self.LANDING_PERMITTED_CONF
        score, center = self.adb.locate_image_scored(
            path, confidence=conf, screen_image=screen)
        self._last_match_score = score
        self._last_sample_event = None
        try:
            from core import sampler
            ev = sampler.new_event_id()
            r = sampler.gray_zone_crop(
                screen, ev, "landing_match",
                "landing_%.3f" % score, center, self.adb.template_size(path),
                score, "hit" if score >= conf else "miss", tag=tag)
            # 只有真存下来才留 event_id，否则点击处会去挂一个数据集里没有的事件。
            # 三处传进来的 screen 都来自 get_screenshot()（不走缓存）—— 用缓存帧
            # 裁片会存到同一帧的复制品上，那是本步骤最容易犯的错。
            self._last_sample_event = ev if r == "saved" else None
            if r == "budget_full" and not self._sample_budget_warned:
                self._sample_budget_warned = True
                self.log("⚠️ [采样] 今日样本预算已用满，之后的灰区不再落盘")
        except Exception as e:
            if not self._sample_error_warned:
                self._sample_error_warned = True
                self.log("⚠️ [采样] 采样器异常，本次运行不再采样：%r" % (e,))
        self._family_shadow(screen, center, tag)
        return score, center

    def _card_identity(self, screen, center):
        """卡片正面条带的像素哈希 —— 「是不是同一架」的可核证据。

        位置不是身份：列表会重排，别的飞机补进同一个槽位就会伪装成 reappeared。
        实测（2026-10-11 真机）：同一列连拍三帧，14 个 64px 窗口零差异（卡片正面
        不自己动）；同一帧内 7 张卡片的哈希 7/7 互不相同。所以这条带能把「真没落地」
        和「位置撞了」分开。
        """
        try:
            x0, x1 = self.CARD_ID_X
            top = int(center[1]) - self.UNASSIGNED_CARD_TOP_DY
            y0 = max(0, top)
            y1 = min(screen.shape[0], top + self.CARD_ID_H)
            if x1 > screen.shape[1] or (y1 - y0) < self.CARD_ID_H // 2:
                return None
            return hashlib.md5(screen[y0:y1, x0:x1].tobytes()).hexdigest()[:12]
        except Exception:
            return None

    def _arm_landing_label(self, tag, screen=None):
        """点完降落挂一个待判事件：同一架再出现在候选里，就说明那一下没生效。

        每次命中都得有一行事件可 join。原先只在"这次恰好存了裁片"时才挂，而裁片
        本来就稀有（要落在灰区或抽中 1/40），实测一小时 65 次点击、0 条标签 ——
        等于交了个不会响的标签器。

        `screen` 是**点这一下当时的那一帧**，存它的缩略图（320x180，约 230KB）；
        resolve 时拿它和"稳定后的那一帧"比，得到 `settle_sim` —— 这是把"点击到底
        生效没有"从位置和 60 秒的猜测变成画面证据的那一步。
        """
        fp = (self._current_task or {}).get('center')
        # 点出去就算「这条链路还活着」，进场失败累计计数在这里归零（见下面诊断行）
        self._approach_click_miss_streak = 0
        ev = self._last_sample_event
        self._last_sample_event = None
        if not fp:
            return
        if ev is None:
            try:
                from core import sampler
                ev = sampler.new_event_id()
                sampler.record_hit(ev, "landing_match", self._last_match_score,
                                   "hit", tag)
            except Exception:
                return
        self._pending_landing_label = {"event_id": ev, "fp": tuple(fp),
                                       "ts": time.time(),
                                       "name": (self._current_task or {}).get('name'),
                                       "card": (self._current_task or {}).get('card'),
                                       "thumb": _thumb(screen),
                                       "score": round(self._last_match_score, 4),
                                       "tag": tag}

    def _note_approach_blocked(self):
        """一轮「处理进场」跑完却一次降落都没点到：攒到一定次数补一行程序自己的账。

        要补的是**状态**不是分数 —— 分数已经有 `[族影子]` 每 8 次打一行，够看。2026-11-15
        04:33 SXM→NGO 切换后连排 17 分钟进场、每次都是 `进场超时`，日志里却看不出程序
        以为塔台开着还是关着：槽位账停在续延之前读到的「全关」时，「塔台全开时仅停机位」
        那条规则不生效，任务表照旧排 pending_approach，可那块屏幕上的黄底按钮已经不是
        落地许可了。这一行把三个开关和槽位账一起打出来，能直接区分这两种解释。

        文案刻意不含 ⚠️ 和「超时」：那两个字会让这行有资格喂防卡死计数并真去点 back。
        """
        n = self._approach_click_miss_streak
        if n != 1 and n % 10:
            return
        slots = ",".join(str(i + 1)
                         for i, a in enumerate(self._tower_active_slots) if a) or "无"
        self.log("🔬 [进场] 连续 %d 次没点到降落｜塔台账: 活跃槽=%s 已确认关闭=%s"
                 "｜全开仅机位=%s 自动续延=%s 视角2D=%s"
                 % (n, slots, self._tower_disabled,
                    self.enable_filter_stand_only_when_tower_open,
                    self.enable_auto_delay, self.enable_2d_mode))

    def _resolve_landing_label(self):
        """弱标签 reappeared：上一次点完降落，同一架又在候选里出现 → 负样本。

        身份优先用**卡片正面条带哈希**（`_card_identity`）：位置撞上但卡片内容变了，
        是列表重排把别的飞机补进了同一个槽位，不算同一架。拿不到哈希时才退回
        「位置 ±80px + 模板名」这套**弱**判据，并把 `id` 写成 `pos`，下游能分开算。
        ±80px 只在弱判据下用：列表会滚动，太紧会把同一架判成两架。

        标签行必须带上当时的分数与出口，下游才能按簇拆开看（巡检就发现过把 48%
        误读成阈值失效，其实 54/56 的命中分数是 0.997 的真「落地许可」）。
        """
        p = self._pending_landing_label
        if not p:
            return
        self._pending_landing_label = None
        now = time.time()
        if now - p["ts"] > 60.0:
            return
        cur = self._current_task or {}
        fp = cur.get('center')
        if not fp:
            return
        # 模板名也要一样：位置撞上但类别不同（stand 位补进来一架 takeoff）不算同一架
        if cur.get('name') != p.get("name"):
            return
        cur_card = cur.get('card')
        if cur_card and p.get('card'):
            ident = "card"
            if cur_card != p['card']:
                return
        else:
            ident = "pos"
            if abs(fp[0] - p["fp"][0]) > 80 or abs(fp[1] - p["fp"][1]) > 80:
                return
        try:
            from core import sampler
            settle = _sim(p.get("thumb"), getattr(self, '_last_thumb', None))
            sampler.append_record({"event_id": p["event_id"], "kind": "label",
                                   "ts": now,
                                   "local": time.strftime("%Y-%m-%d %H:%M:%S"),
                                   "downstream": "reappeared",
                                   "gap_s": round(now - p["ts"], 1),
                                   "settle_sim": None if settle is None else round(settle, 4),
                                   "score": p.get("score"), "tag": p.get("tag"),
                                   "id": ident,
                                   "card": cur_card or p.get('card'),
                                   "task": p.get("name")})
        except Exception:
            pass

    def _route_blocked(self, screen, where=""):
        """卡片左下写着「指派航线」= 这架没有航线，得玩家手动指派，脚本别碰。

        为什么不挂在 `_verify_and_redirect` 里：那个函数第一行就是
        `if self.enable_speed_mode: return True`，而这份配置 speed_mode 是开的
        （真机日志里「状态校验不匹配」出现 0 次可以证明）—— 挂在它后面等于没挂。
        这里要防的是**具体那一下点击**：离场阶段1 用 confidence=0.8 在底部 ROI 里
        找动作按钮，而 push_back / takeoff_by_gliding / takeoff 打在「指派航线」上
        分别有 0.9063 / 0.9079 / 0.8990，跑道穿越那条 cross_runway 也有 0.8371，
        全会被点下去 —— 一点就进航线指派界面并把视角带到 3D，脚本再切回 2D，来回打转。
        """
        if screen is None:
            return False
        bx, by, bw, bh = self.REGION_BOTTOM_ROI
        roi = screen[by:by + bh, bx:bx + bw]
        if not self.adb.locate_image(self.icon_path + 'assign_route.png',
                                     confidence=self.ASSIGN_ROUTE_CONF,
                                     screen_image=roi):
            return False
        self.log("⏭ [跳过] 航班暂无航线（需手动指派航线）%s，关闭窗口" % (where,))
        self.close_window()
        return True

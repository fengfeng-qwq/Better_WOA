# -*- coding: utf-8 -*-
"""WoaBot 的 filter_menu：筛选模式应用、右栏展开状态与视角切换。"""

from mixins.filter_locate import BotFilterLocateMixin


class BotFilterMenuMixin(BotFilterLocateMixin):
    def _filter_menu_state(self, screen):
        """右侧筛选栏的展开状态：'open' / 'closed' / 'unknown'。

        以前只问"是不是深色"，两者都不是（被徽标盖住、动画中间态、栏子弹出到一半）
        就被当成"已展开"继续读按钮，于是对着收起的栏子盲点。"""
        mx, my = self.FILTER_MENU_BTN
        if self._is_pixel_dark(screen, mx, my):
            return 'open'
        if self._is_pixel_light(screen, mx, my):
            return 'closed'
        return 'unknown'

    def _filter_btn(self, key):
        for btn in self.FILTER_BUTTONS:
            if btn['key'] == key:
                return btn
        return None

    def _detect_filter_button_state(self, screen, btn):
        """用 on/off 模板比对一个按钮的选中状态，返回 True=选中, False=未选中, None=无法判断"""
        if btn['key'] == 'pending':
            state, cx, cy, on_s, off_s = self._locate_filter_pending(screen)
            if state is not None:
                return state
            # 回退旧小框逻辑（兼容合成测试帧/窄带外的旧摆位）
        elif btn['key'] in ('arrival', 'ground', 'departure'):
            # 前三个圆钮紧挨漏斗下方，右栏整体上滑时它们同样会偏离写死 y。
            # 在右栏窄带内搜 on/off（要求 ≥FILTER_MIN_SCORE 且落在原 y±90 内，防串到别的按钮），
            # 找到就把真实中心记到 _filter_btn_pos[key]，点击时优先用它。
            cx, cy = self._locate_rail_slot(btn, screen)
            if cx is not None:
                return self._match_slot_state(screen, btn, cx, cy)
        cx, cy = btn['click']
        margin = 36  # 扩大搜索范围提高匹配鲁棒性
        roi = (cx - margin, cy - margin, margin * 2, margin * 2)
        score_on = self._match_template_score(screen, btn['tpl_on'], roi)
        score_off = self._match_template_score(screen, btn['tpl_off'], roi)
        if score_on is not None or score_off is not None:
            # 原来这里是"on>=off 就算选中；off 只比 on 高一点点也算选中"——偏向 ON。
            # 实测右栏收起或被遮挡时两张模板都只有 0.2~0.4，旧判据会把四个按钮全报成
            # ON，于是 mode1/mode2 都"不满足"，引擎就照固定坐标盲点 8 轮且不打一行日志。
            # 真机正常帧的分差是 0.60~0.77，这两道闸只拦得住"确实读不出"的情况。
            on = 0.0 if score_on is None else score_on
            off = 0.0 if score_off is None else score_off
            if max(on, off) < self.FILTER_MIN_SCORE:
                return None       # 两张都不像：栏子收着/被盖住，不许猜成"已选中"
            if abs(on - off) <= self.FILTER_MIN_GAP:
                return None       # 分差太小：分不清，交给调用方决定（不盲点）
            return on > off
        # ── 模板缺失/匹配失败 → 像素回退 ──
        # 深色圆底=选中(on), 亮色圆底=未选中(off)
        # 取 5×5 邻域均值提高抗锯齿能力
        h, w = screen.shape[:2]
        if cx >= w or cy >= h:
            return None
        samples = []
        for ox in (-2, -1, 0, 1, 2):
            for oy in (-2, -1, 0, 1, 2):
                nx, ny = cx + ox, cy + oy
                if 0 <= nx < w and 0 <= ny < h:
                    px = screen[ny, nx]
                    if len(px) >= 3:
                        b, g, r = int(px[0]), int(px[1]), int(px[2])
                    else:
                        b = g = r = int(px[0])
                    samples.append((b, g, r))
        if not samples:
            return None
        avg_b = sum(s[0] for s in samples) / len(samples)
        avg_g = sum(s[1] for s in samples) / len(samples)
        avg_r = sum(s[2] for s in samples) / len(samples)
        # 与亮色/深色参考值比较
        # COLOR_LIGHT=(203,191,179) BGR → 亮灰圆底 → 未选中(off)
        # COLOR_DARK=(101,85,70) BGR   → 深灰圆底 → 选中(on)
        diff_light = abs(avg_b - self.COLOR_LIGHT[0]) + abs(avg_g - self.COLOR_LIGHT[1]) + abs(avg_r - self.COLOR_LIGHT[2])
        diff_dark  = abs(avg_b - self.COLOR_DARK[0])  + abs(avg_g - self.COLOR_DARK[1])  + abs(avg_r - self.COLOR_DARK[2])
        # 放宽颜色容差以提高低画质下的识别率
        if diff_dark < diff_light and diff_dark < 100:
            return True   # 接近深色 → 已选中(on)
        if diff_light < diff_dark and diff_light < 100:
            return False  # 接近亮色 → 未选中(off)
        return None       # 无法判断，不操作

    def _detect_filter_state(self, screen):
        """返回所有按钮的当前状态 dict: {key: True/False/None}"""
        state = {}
        for btn in self.FILTER_BUTTONS:
            state[btn['key']] = self._detect_filter_button_state(screen, btn)
        return state

    def _filter_state_matches(self, state, expected):
        """检查实际状态是否匹配期望状态"""
        for key, want_selected in expected.items():
            current = state.get(key)
            if current is None:
                return False
            if current != want_selected:
                return False
        return True

    def _filter_buttons_read(self, screen):
        """读四个筛选按钮，返回 (状态 dict, 读不出的键名列表)。"""
        state = self._detect_filter_state(screen)
        return state, [btn['key'] for btn in self.FILTER_BUTTONS
                       if state.get(btn['key']) is None]

    def _filter_rail_visible(self, screen):
        """右栏在不在画面上：四个里只要读得出一个，就不可能处于收起状态。

        顺序倒过来说话的依据：右栏收起时那四个按钮压根不在画面上、必然全读不出，所以
        「读不读得出」本身就是栏子展开没有的可靠证据，比右上角那一个像素强。那个像素
        会被徽标和展开动画盖住，误判成"收起"时点下去的那一下正好把已展开的栏关掉。"""
        return len(self._filter_buttons_read(screen)[1]) < len(self.FILTER_BUTTONS)

    def _ensure_filter_menu_open(self, screen=None):
        """确保筛选栏可用，返回可用的那一帧。

        先读四个按钮：读得出就说明栏子是展开的，右上角那个图标看都不看；四个都读不出
        才去判图标收没收起。第一轮优先用调用方给的那帧，省掉一次截图。"""
        frame = screen
        for _ in range(6):
            if frame is None:
                frame = self.adb.get_screenshot()
            screen = frame
            if screen is None:
                return None
            if self._filter_rail_visible(screen):
                return screen
            mx, my = self.FILTER_MENU_BTN
            if self._filter_menu_state(screen) == 'open':
                # 图标说展开了却一个按钮都读不出：栏子被盖住了，再点图标只会把它关掉
                return screen
            self._click_filter_point(mx, my)
            self.sleep(0.18)
            frame = None          # 点过之后画面变了，下一轮必须重截
        return self.adb.get_screenshot()

    def _filter_scores_line(self, screen):
        """把四个按钮的 on/off 分数拼成一行，给失败日志用（读不出的原因要看得出来）。"""
        parts = []
        for btn in self.FILTER_BUTTONS:
            cx, cy = btn['click']
            on = self._match_template_score(screen, btn['tpl_on'], (cx - 36, cy - 36, 72, 72))
            off = self._match_template_score(screen, btn['tpl_off'], (cx - 36, cy - 36, 72, 72))
            if btn['key'] == 'pending':
                _st, px, py, on_s, off_s = self._locate_filter_pending(screen)
                parts.append("pending on=%s/off=%s@%s" % (
                    on_s if on_s is not None else "—",
                    off_s if off_s is not None else "—",
                    "(%d,%d)" % (px, py) if py is not None else "未找到"))
                continue
            parts.append("%s on=%s/off=%s" % (
                btn['key'], "—" if on is None else "%.2f" % on,
                "—" if off is None else "%.2f" % off))
        return " ".join(parts)

    def _apply_filter_state(self, expected_state, max_rounds=8):
        """循环把筛选栏修正到目标状态：先读四个按钮，四个都读不出才去管右上角图标。

        以前反过来：每轮先看图标判展开没有。可那个像素会被徽标/动画中间态盖住，误判
        成"收起"时点下去的那一下，正好把已经展开的栏关掉 —— 越修越坏。按钮读得出的
        时候栏子必然展开，这时图标判断纯属多余。

        再往前还有两处会"看起来没反应"：判据偏向 ON（见 _detect_filter_button_state），
        右栏收起时四个按钮全被读成选中，于是照着固定坐标连点 8 轮点在空处；以及判成
        "无法判断"时直接 continue 跳过，最后一句日志都不留。"""
        mx, my = self.FILTER_MENU_BTN
        unknown_menu_clicks = 0
        rail_restored = False
        last_clicked_key = None
        for _ in range(max_rounds):
            screen = self.adb.get_screenshot()
            if screen is None:
                return
            state, unread = self._filter_buttons_read(screen)
            # 上一轮刚点过的按钮此刻读不出（大概率还在切换过渡帧）：本轮只等不点，防补点反相
            if last_clicked_key is not None and state.get(last_clicked_key) is None:
                self.sleep(0.5)
                last_clicked_key = None
                continue
            last_clicked_key = None
            # 感叹号（pending）不在前三个固定槽位：读不出且右栏像开着时，
            # 多半是右栏被滑动或徽标位置变了，先下拉回顶部再读一次，别直接放弃。
            if 'pending' in unread and not rail_restored and self._filter_menu_state(screen) == 'open':
                rail_restored = True
                self.log("🔬 [筛选] 感叹号按钮未在预期位置找到，下拉右栏回顶部重试一次")
                self._restore_filter_rail_top()
                continue
            if len(unread) < len(self.FILTER_BUTTONS):
                # 至少读得出一个 = 栏子必然展开，图标不用看；读不出的那几格这轮跳过
                wrong = [btn for btn in self.FILTER_BUTTONS
                         if expected_state.get(btn['key']) is not None
                         and state[btn['key']] is not None
                         and state[btn['key']] != expected_state[btn['key']]]
                if not wrong:
                    if unread:
                        self.log("🔬 [筛选] %s 读不出选中状态（右栏被遮挡或模板不认），不盲点：%s"
                                 % ("、".join(unread), self._filter_scores_line(screen)))
                    return
                target = wrong[0]
                if target['key'] == 'pending':
                    pos = getattr(self, '_filter_pending_pos', None)
                    self._click_filter_point(*(pos or target['click']))
                    self.log("📋 [筛选] 点亮/切换感叹号待处理按钮 @ (%d,%d) 目标=%s"
                             % (*(pos or target['click']), expected_state.get('pending')))
                else:
                    pos = (getattr(self, '_filter_btn_pos', None) or {}).get(target['key'])
                    self._click_filter_point(*(pos or target['click']))
                # 实测点击后约 0.7s 完成切换，且弹出「待处理」提示气泡挂 ~1.5~2s 遮挡邻钮；
                # 等气泡消散再复查，避免邻钮低分和过渡帧引起补点。
                last_clicked_key = target['key']
                self.sleep(2.0)
                continue
            # 四个都读不出：这时候才需要右上角图标来分辨栏子是收起还是被盖住
            if self._filter_menu_state(screen) == 'open':
                self.log("🔬 [筛选] 四个按钮都读不出选中状态（图标是展开的，右栏多半被盖住），"
                         "不盲点：%s" % self._filter_scores_line(screen))
                return
            # 连"展开没有"都读不出：点一下试试，两次还不行就报出来收手 ——
            # 再往下就是对着收起的栏子按固定坐标盲点。
            unknown_menu_clicks += 1
            if unknown_menu_clicks > 2:
                self.log("🔬 [筛选] 读不出右侧栏是否展开（菜单点 (%d,%d) 既不像展开也不像收起），"
                         "本轮不动筛选" % (mx, my))
                return
            self._click_filter_point(mx, my)
            self.sleep(0.18)

    def _matches_filter_mode3(self, screen):
        """不起飞模式：菜单深色、待处理选中、离港不选，进港/机场内有且仅有一个选中"""
        mx, my = self.FILTER_MENU_BTN
        if not self._is_pixel_dark(screen, mx, my):
            return False
        state = self._detect_filter_state(screen)
        if state.get('pending') != True:
            return False
        if state.get('departure') != False:
            return False
        a = state.get('arrival')
        b = state.get('ground')
        if a is None or b is None:
            return False
        return (a and not b) or (not a and b)

    def _get_mode3_side(self, screen):
        """返回不起飞模式的当前侧：'landing' 或 'stand'，无法判断返回 None"""
        state = self._detect_filter_state(screen)
        a = state.get('arrival')
        b = state.get('ground')
        if a and not b:
            return 'landing'
        if b and not a:
            return 'stand'
        return None

    def _force_switch_filter_mode1(self):
        """强制切换至模式1（仅待处理）- 识图版"""
        if not self.safe_locate('main_interface.png', region=self.REGION_MAIN_ANCHOR, confidence=0.8):
            return
        screen = self._ensure_filter_menu_open()
        if screen is None:
            return
        state = self._detect_filter_state(screen)
        mode1 = self.FILTER_MODE_STATES['mode1']
        if self._filter_state_matches(state, mode1):
            return
        self.log("📋 [筛选] 强制切换至模式1(仅待处理)...")
        self._apply_filter_state(mode1)

    def _click_filter_point(self, x, y):
        self.adb.click(x, y, random_offset=10)

    def _ensure_view_mode(self, screen=None):
        """确保游戏视角为期望的2D/3D模式。使用模板匹配检测当前按钮状态并切换。

        返回是否真的点了切换：调用方据此判断手里那帧还能不能用。"""
        if screen is None:
            screen = self.adb.get_screenshot() if self.adb else None
        if screen is None:
            return False
        if not self._main_anchor_on(screen):
            return False
        # 用 on/off 模板检测 2D 按钮状态
        import cv2, os
        def _match_btn(tpl_name, x, y, margin=28):
            tpl, tw, th = self._validate_template_roi(tpl_name, (0, 0, margin*2, margin*2), log_label=f"视角按钮{tpl_name}")
            if tpl is None:
                return 0.0
            sx = max(0, x - margin)
            sy = max(0, y - margin)
            sw = min(margin * 2, screen.shape[1] - sx)
            sh = min(margin * 2, screen.shape[0] - sy)
            if sw < tw or sh < th:
                return 0.0
            roi = screen[sy:sy+sh, sx:sx+sw]
            try:
                res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
                return float(cv2.minMaxLoc(res)[1])
            except Exception:
                return 0.0

        # 2D 按钮模板: 2D_on=深色=当前在2D模式, 2D_off=亮色=不在2D模式
        vx, vy = self.VIEW_2D_BTN
        score_2d_on = _match_btn('2D_on.png', vx, vy)
        score_2d_off = _match_btn('2D_off.png', vx, vy)
        is_2d = score_2d_on > score_2d_off and score_2d_on > 0.55
        is_3d = score_2d_off > score_2d_on and score_2d_off > 0.55

        if self.enable_2d_mode and is_3d:
            self.log("🖥️ [视角] 当前为3D模式，切换至2D...")
            self._click_filter_point(vx, vy)
            return True
        if not self.enable_2d_mode and is_2d:
            self.log("🖥️ [视角] 当前为2D模式，切换至3D...")
            # 点击3D按钮
            v3x, v3y = self.VIEW_3D_BTN
            self._click_filter_point(v3x, v3y)
            return True
        return False

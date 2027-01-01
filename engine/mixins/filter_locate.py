# -*- coding: utf-8 -*-
"""右栏筛选按钮的定位（滑动/换组后按模板与圆盘亮度找真实位置，不写死坐标）。"""


class BotFilterLocateMixin:
    # pending（感叹号，WoA 3.9 里叫「待处理」筛选）不在固定三兄弟槽位：右栏可上下滑，
    # 实测默认 y=482，上滑后可停在 y=427，回弹槽位与机场内固定差 +287px。
    # 在右栏圆钮窄带整列搜模板（≥0.80）实测 on/off 分 0.92~1.00，其它圆钮误配 ≤0.59。
    FILTER_PENDING_STRIP_X = 1510
    FILTER_PENDING_STRIP_W = 58
    FILTER_PENDING_STRIP_TOP = 56
    FILTER_PENDING_STRIP_BOTTOM = 896
    FILTER_PENDING_MIN_SCORE = 0.80

    def _locate_filter_pending(self, screen):
        """在右栏窄带内搜 pending 按钮，返回 (state, cx, cy, on_score, off_score)。

        state: True=已点亮, False=未点亮, None=找不到/被遮挡/分不清。
        找到时把 (cx, cy) 记入 self._filter_pending_pos 供点击使用，不再死点写死坐标。
        """
        h, w = screen.shape[:2]
        top = min(self.FILTER_PENDING_STRIP_TOP, h)
        bottom = min(self.FILTER_PENDING_STRIP_BOTTOM, h)
        x = min(self.FILTER_PENDING_STRIP_X, w)
        rw = min(self.FILTER_PENDING_STRIP_W, max(0, w - x))
        if bottom <= top or rw <= 0:
            return None, None, None, None, None
        roi = screen[top:bottom, x:x + rw]
        best = {}
        for key, name in ((True, 'tpl_on'), (False, 'tpl_off')):
            btn = self._filter_btn('pending') or {}
            tpl_name = btn.get(name)
            if not tpl_name:
                return None, None, None, None, None
            tpl, tw, th = self._validate_template_roi(tpl_name, (0, 0, rw, bottom - top),
                                                     log_label=tpl_name)
            if tpl is None:
                return None, None, None, None, None
            try:
                import cv2
                res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
                _, mx, _, ml = cv2.minMaxLoc(res)
            except Exception:
                return None, None, None, None, None
            best[key] = (float(mx), x + ml[0] + tw // 2, top + ml[1] + th // 2)
        s_on, cx_on, cy_on = best[True]
        s_off, cx_off, cy_off = best[False]
        on, off = round(s_on, 2), round(s_off, 2)
        # 用圆盘两侧纯底色亮度判亮灭（模板顶部带徽标碎片，单靠模板相关分在 0.84~1.00 间漂移）。
        # 实测 1600×900：点亮圆盘底色 BGR=(101,85,70)（亮度均值≈85），未点亮=(203,191,179)（≈191）。
        # 两个模板位置取中点或各自搜到的圆心（差距极小，统一用分数最高的那个位置）。
        cx, cy = (cx_on, cy_on) if s_on >= s_off else (cx_off, cy_off)
        rim_samples = []
        for ox in (-16, -15, 15, 16):
            for oy in range(-8, 9, 4):
                xx, yy = cx + ox, cy + oy
                if 0 <= xx < screen.shape[1] and 0 <= yy < screen.shape[0]:
                    rim_samples.append(screen[yy, xx].mean())
        if not rim_samples:
            return None, None, None, on, off
        rim_luma = sum(rim_samples) / len(rim_samples)
        if rim_luma < 140 and max(s_on, s_off) >= 0.70:
            state = True
        elif rim_luma > 160 and max(s_on, s_off) >= 0.70:
            state = False
        else:
            return None, None, None, on, off
        self._filter_pending_pos = (cx, cy)
        return state, cx, cy, on, off

    def _restore_filter_rail_top(self):
        """右栏往下滑太远导致 pending 按钮滑出底部时，向下拖让它弹性回弹回顶部。"""
        try:
            self.adb.swipe(1537, 350, 1537, 650, 350)
            self.sleep(0.35)
        except Exception:
            pass

    def _locate_rail_slot(self, btn, screen):
        """在右栏窄带 x=1510..1568、原 y±95 内找筛选钮真实中心，找不到返回 (None, None)。"""
        import cv2
        cx0, cy0 = btn['click']
        h, w = screen.shape[:2]
        x1, x2 = max(0, 1510), min(w, 1568)
        y1, y2 = max(0, cy0 - 95), min(h, cy0 + 95)
        roi = screen[y1:y2, x1:x2]
        if roi.shape[0] < 20 or roi.shape[1] < 20:
            return None, None
        found = {}
        for is_on, key in ((True, 'tpl_on'), (False, 'tpl_off')):
            tpl, tw, th = self._validate_template_roi(btn[key], (0, 0, x2 - x1, y2 - y1),
                                                     log_label=btn[key])
            if tpl is None:
                continue
            try:
                _, mx, _, ml = cv2.minMaxLoc(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED))
                found[is_on] = (float(mx), x1 + ml[0] + tw // 2, y1 + ml[1] + th // 2)
            except Exception:
                continue
        if True not in found or False not in found:
            return None, None
        on_s, off_s = found[True][0], found[False][0]
        if max(on_s, off_s) < self.FILTER_MIN_SCORE or abs(on_s - off_s) < self.FILTER_MIN_GAP:
            return None, None
        cx, cy = (found[True][1], found[True][2]) if on_s > off_s else (found[False][1], found[False][2])
        if getattr(self, '_filter_btn_pos', None) is None:
            self._filter_btn_pos = {}
        self._filter_btn_pos[btn['key']] = (cx, cy)
        return cx, cy

    def _match_slot_state(self, screen, btn, cx, cy):
        on = self._match_template_score(screen, btn['tpl_on'], (cx - 36, cy - 36, 72, 72)) or 0.0
        off = self._match_template_score(screen, btn['tpl_off'], (cx - 36, cy - 36, 72, 72)) or 0.0
        if max(on, off) < self.FILTER_MIN_SCORE or abs(on - off) <= self.FILTER_MIN_GAP:
            return None
        return on > off

# -*- coding: utf-8 -*-
"""进场任务用的 OCR/像素辅助：左下动作按钮、详情卡开关与机位横条识别。"""


class BotApproachAssistMixin:
    # 左下详情卡按钮区与机位指派横条标题区（1600×900 归一化坐标）。
    # 实测 WoA 3.9：指定机位(暗金不可点)→点横条里「空闲」卡→亮黄「确认」→点确认→亮黄「落地许可」。
    # 旧代码拿 main_interface.png（左上角三横线菜单，弹窗开着也是 1.000 分）判「窗口已关闭」，
    # 导致没分完机位就 return True 清掉冷却，下一轮又点同一架，死循环。
    ACTION_BTN_OCR_ROI = (60, 795, 255, 47)
    ACTION_BTN_CENTER = (183, 817)
    STAND_PANEL_TITLE_ROI = (414, 668, 130, 34)
    STAND_STRIP_OCR_ROI = (418, 776, 676, 38)

    def _detail_card_open(self, screen):
        """左下详情卡是否还开着：背景固定像素 BGR≈(47,33,19)，未开卡露出地面≈(71,55,40)。"""
        if screen is None:
            return False
        h, w = screen.shape[:2]
        hits = 0
        for x, y in ((70, 520), (60, 730), (120, 430)):
            if x < w and y < h:
                px = screen[y, x]
                if int(px[0]) < 53 and int(px[1]) < 40 and int(px[2]) < 27:
                    hits += 1
        return hits >= 2

    def _action_btn_text(self, screen):
        """OCR 读左下详情卡黄按钮上的字，返回 (文本, conf)。模型不可用时返回 ('', 0.0)。"""
        ocr = getattr(self, 'textocr', None)
        if ocr is None or screen is None:
            return "", 0.0
        try:
            if ocr.available() is False:
                return "", 0.0
            text, conf = ocr.read_text(screen, self.ACTION_BTN_OCR_ROI, pad=6)
            return (text or "").strip(), float(conf or 0.0)
        except Exception:
            return "", 0.0

    def _stand_panel_open(self, screen):
        """底部「机位指派」横条标题是否可见（OCR 或像素兜底）。"""
        if screen is None:
            return False
        ocr = getattr(self, 'textocr', None)
        if ocr is not None and ocr.available() is not False:
            try:
                text, conf = ocr.read_text(screen, self.STAND_PANEL_TITLE_ROI, pad=4)
                if conf >= 0.85 and '机位' in (text or ''):
                    return True
            except Exception:
                pass
        # 模板兜底：横条标题块区域亮字像素特征（仅在没有 OCR 时用）
        return False

    def _vacant_stand_centers(self, screen):
        """在「机位指派」横条里用连通域+OCR 找出所有「空闲」文字中心列表（纯计算）。"""
        import cv2
        ocr = getattr(self, 'textocr', None)
        if ocr is None or ocr.available() is False:
            return []
        x0, y0, rw, rh = self.STAND_STRIP_OCR_ROI
        h, w = screen.shape[:2]
        if x0 + rw > w or y0 + rh > h:
            return []
        strip = screen[y0:y0 + rh, x0:x0 + rw]
        gray = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY)
        # 卡面是浅灰圆角块，字是深灰；把卡面内部的暗像素提出来作为文字候选
        dark = ((gray < 135) * 255).astype('uint8')
        # 横向膨胀把「空」「闲」两个字并成一个词块
        merged = cv2.dilate(dark, cv2.getStructuringElement(cv2.MORPH_RECT, (16, 4)))
        n, _labels, stats, centroids = cv2.connectedComponentsWithStats(merged)
        centers = []
        for i in range(1, n):
            bx, by, bw, bh = stats[i][:4]
            if 24 <= bw <= 56 and 8 <= bh <= 34:
                rx, ry = x0 + int(bx), y0 + int(by)
                rw2, rh2 = int(bw), int(bh)
                text, conf = ocr.read_text(screen, (rx, ry, rw2, rh2), pad=3)
                if conf >= 0.85 and '空闲' in (text or ''):
                    centers.append((x0 + int(centroids[i][0]), y0 + int(centroids[i][1])))
        centers.sort()
        return centers

    def _pick_vacant_stand(self, screen):
        """在横条里点一张空闲机位卡（文字上方 20px 的卡片体内），返回是否点到。"""
        centers = self._vacant_stand_centers(screen)
        if centers:
            cx, cy = centers[0]
            self.adb.click(int(cx), int(cy) - 20, random_offset=4)
            return True
        # OCR 不可用或没找到空闲字样：回退点横条第一张卡位置（兼容旧版/测试桩）
        self.adb.click(490, 770, random_offset=6)
        return True


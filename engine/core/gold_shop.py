# -*- coding: utf-8 -*-
"""金币商店：常量与纯 helper（解析/排程/视觉）。不碰 adb、不读 self，可离线测。"""
import re

import cv2

PACKS = ("10", "1")                      # 处理顺序：先 10 档后 1 档
PERIOD_SEC = {"10": 7 * 24 * 3600, "1": 24 * 3600}
PRICE = {"10": 10000, "1": 1500}         # 安全常量：不符=放弃，不自适应
QTY = {"10": 10, "1": 1}
CONF_MIN = 0.85

_NUM_RE = re.compile(r"^\d+$")
_REMAIN_RE = re.compile(r"^(?:(\d+)d)?\s*(?:(\d+)h)?\s*(?:(\d+)m)?$")
# 千分位点号只在「点后正好三位」时去掉：游戏里 10 000 会被 OCR 读成 "10.000"，
# 而真钱档的 "9.99" 是两位小数，必须留着当拒读依据。
_THOUSAND_DOT_RE = re.compile(r"(?<=\d)\.(?=\d{3}$)")


def normalize_num(text):
    """去空格/千分位后必须是纯数字，否则 None（US$、空串都拒）。"""
    if not text:
        return None
    s = re.sub(r"[\s,，]", "", str(text))
    s = _THOUSAND_DOT_RE.sub("", s)
    return int(s) if _NUM_RE.match(s) else None


def classify_price(text):
    n = normalize_num(text)
    if n == PRICE["10"]:
        return "10"
    if n == PRICE["1"]:
        return "1"
    return None


def parse_remaining(text):
    """「距下次刷新：6d 23h」/「23h 59m」/「59m」→ 秒；读不出 None。"""
    if not text:
        return None
    s = re.sub(r"^距下次刷新[:：]\s*", "", str(text).strip())
    m = _REMAIN_RE.match(s)
    if not m or not any(m.groups()):
        return None
    d, h, mi = (int(g) if g else 0 for g in m.groups())
    return d * 86400 + h * 3600 + mi * 60


def remaining_margin(text):
    """向下取整的粒度余量：带 d 补 3599s，否则补 59s。"""
    return 3599 if re.search(r"\d+d", str(text or "")) else 59


def next_check_after(data, now, rng):
    """下次进店检查时刻。无记录=20s 探针；否则 min(next_due)+rng(60,300)，不早于 now+60。"""
    dues = [p.get("next_due") for p in (data or {}).get("packs", {}).values()
            if p.get("next_due") is not None]
    if not dues:
        return now + 20.0
    return max(now + 60.0, min(dues) + rng(60.0, 300.0))


# --- 视觉 helper：纯函数，坐标全在 1600×900 逻辑空间（截图已归一化）---

REGION_TOPBAR_ICONS = (700, 12, 340, 44)
SILVER_ICON_TPL = "shop_silver_coin.png"
GOLD_ICON_TPL = "shop_gold_coin.png"
REGION_SHOP_BACK = (25, 20, 65, 65)
BACK_TPL = "back.png"
TAB_LABEL_BAND = (0, 822, 1600, 42)
BTN_BAND = (0, 608, 1600, 64)
BTN_HSV_LO = (15, 150, 200)
BTN_HSV_HI = (35, 255, 255)
PILL_BAND = (0, 622, 1600, 50)
PILL_HSV_LO = (0, 0, 200)
PILL_HSV_HI = (179, 90, 255)
POPUP_ROI = (550, 217, 500, 463)
POPUP_QTY_ROI = (760, 340, 120, 40)
POPUP_PRICE_ROI = (660, 578, 180, 30)
POPUP_YES = (641, 607, 151, 45)
POPUP_NO = (810, 607, 150, 45)
# 弹窗在/不走「是」按钮框的亮黄覆盖率：实测弹窗帧 0.945，其余帧 0.000~0.544，
# 两道门留出的余量足够宽，误判需要按钮铺满到八成以上。
POPUP_YES_ON = 0.85
POPUP_YES_OFF = 0.60
# 价格数字行在 y=592~609（按钮顶 y=617 上方）；ROI 下沿须 ≥610 且 ≤586 起点带 6px pad，
# 否则切掉数字下半截后 trim 分组只读出 '1'。y=578~585 在新旧帧上均 conf 0.999。
PRICE_ROI_Y = 582


def _mask_rects(frame, band, lo, hi, min_w, min_h):
    x, y, w, h = band
    hsv = cv2.cvtColor(frame[y:y + h, x:x + w], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, lo, hi)
    cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cnts:
        bx, by, bw, bh = cv2.boundingRect(c)
        if bw >= min_w and bh >= min_h:
            out.append((bx + x, by + y, bw, bh))
    return sorted(out)


def yellow_buttons(frame):
    """整行亮黄购买按钮（含贴边半截）；y 带限制把金卡卡身挡在外面。"""
    return _mask_rects(frame, BTN_BAND, BTN_HSV_LO, BTN_HSV_HI, 40, 30)


def cream_pills(frame):
    """冷却态胶囊：价格+按钮整行被奶油色胶囊替换。"""
    return _mask_rects(frame, PILL_BAND, PILL_HSV_LO, PILL_HSV_HI, 150, 20)


def underline_center(frame):
    """选中 tab 的下划线中心 x；落点 tab 会变，所以只认这个不认位置。"""
    rs = _mask_rects(frame, (0, 805, 1600, 10), BTN_HSV_LO, BTN_HSV_HI, 100, 1)
    if not rs:
        return None
    x, y, w, h = max(rs, key=lambda r: r[2])
    return x + w / 2.0


def tab_word_boxes(frame):
    """标签行列投影分词：亮像素列和，空列 gap>=18 切词；返回 [(x0,x1)]。

    代理/地区不同会让「组合包」标签消失、整排重居中，所以按文字定位而不是按位置。
    """
    x, y, w, h = TAB_LABEL_BAND
    hsv = cv2.cvtColor(frame[y:y + h, x:x + w], cv2.COLOR_BGR2HSV)
    col = (hsv[:, :, 2] > 140).sum(axis=0)
    boxes, start, gap = [], None, 0
    for i, v in enumerate(col):
        if v > 0:
            if start is None:
                start = i
            gap = 0
        elif start is not None:
            gap += 1
            if gap >= 18:
                boxes.append((start + x, i - gap + 1 + x))
                start = None
    if start is not None:
        boxes.append((start + x, w + x))
    return [(a, b) for a, b in boxes if b - a >= 12]


def price_roi(btn):
    bx, by, bw, bh = btn
    return (bx + bw // 2 - 90, PRICE_ROI_Y, 180, 26)


def header_roi(pill_x):
    """胶囊所在卡片顶部的「数额」——这是冷却胶囊唯一的身份来源。

    滚动位置会变（f6 的胶囊在 497/794，f8 同样两档在 92/389），所以不能按 x 槽位认档；
    计划给的「卡片中心 x ±90」实测读出 '+/?' conf 0.4~0.7。数额写在卡片左沿 +146 一带，
    胶囊比卡片左沿内缩约 16px，故按胶囊左沿 +130 取，实测 "10"/"1" conf 1.00。
    """
    return (int(pill_x) + 130, 252, 60, 26)


def balance_roi(icon_pos, kind):
    """顶栏余额 ROI：固定 y=20、左沿避开图标（±26~28），配合不外扩的 ocr.read 直读。

    read_text 自带 6px 外扩会把图标右沿（亮黄灰度>140）连进 trim 连通组，真机上
    '305' 曾被读成 '人'（conf 0.39）。本 ROI 在 11 张新旧真帧上直读 conf 0.97~1.00。
    """
    ix = int(icon_pos[0])
    return (ix + (11 if kind == "silver" else 14), 20, 108 if kind == "silver" else 68, 26)


def popup_yes_score(frame):
    """弹窗「是」按钮在固定框内的亮黄覆盖率。

    判弹窗在不在不能看「弹窗 ROI 内还有没有亮黄块」：商店 1 档按钮 (818,617,232,45)
    整个落在 POPUP_ROI 里，买完 10 档那一帧会把「弹窗已消失」判成「还在」。
    实测覆盖率：弹窗帧 0.945，其余帧 0.000~0.544。
    """
    x, y, w, h = POPUP_YES
    hsv = cv2.cvtColor(frame[y:y + h, x:x + w], cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, BTN_HSV_LO, BTN_HSV_HI)
    return float(m.mean()) / 255.0


# -*- coding: utf-8 -*-
"""机场身份：主界面徽章三字码 + `airports.json` 配置档。

两块东西放在一起，是因为它们回答的是同一个问题（"现在在哪个机场"），只是一个是
看出来的、一个是记下来的。

识别口径：

* 旧界面（≤3.7.x，2026-10-17，见 tmp/airport_probe/findings.md §1）：ROI = (155, 27, 47, 26)。
  新界面（3.9.0）：三字码右移到 x≈223..258，新 ROI = (221, 27, 42, 26)，旧 ROI 在新版读
  空串。两版几何不兼容，旧 ROI 留作回退。
* pad 取 2：ROI 自己留了 ≥4px，再外扩会把国旗圆盘（旧）或白色温度数（新）拉进裁片。
* 读不出来（非 3 个大写字母）就保持当前档、只记一行日志，绝不猜。同一批真帧里另外
  63 张非主界面帧，旧 ROI 交回 'f' / 'fe'，全被形状判据挡掉。

存储口径：`airports.json` 只存三字码、备注和覆盖键，不存截图。写盘照 config.json
规矩，临时文件 + os.replace，只改自己那部分。
"""
import json
import os
import re

#: 新界面（3.9.0 起）左上角三字码 ROI；旧界面（≤3.7.x）徽章 ROI 作回退；阶梯 = 新→旧。
REGION_AIRPORT_CODE = (221, 27, 42, 26)
REGION_AIRPORT_CODE_LEGACY = (155, 27, 47, 26)
AIRPORT_CODE_ROIS = (REGION_AIRPORT_CODE, REGION_AIRPORT_CODE_LEGACY)
#: 认机场的节拍。30s 是一次识别 28ms 的近千倍余量，再快只是白烧 CPU。
AIRPORT_CHECK_SEC = 30.0

CODE_RE = re.compile(r"^[A-Z]{3}$")

#: 允许被机场档携带的键（配置档 beta 定的是 17 个）。
#:
#: 白名单之外一律不碰：手滑把 adb_path / public_adb_targets 这类"只在启动时读"的键
#: 写进某一档，等于在下一次重启时埋雷，而且雷响的时候没人记得是三个月前那个档干的。
#:
#: **加键必须过"热更门"**（bridge/test_override_keys.py 钉着）：键要同时满足
#: ① 在 `engine_glue.RUNTIME_KEYS` 里（config.apply 打得上去）；② 不在 `NEEDS_RESTART`
#: 里。否则会出现"HKG 档里改了这项，界面上说生效了，其实要重启"——那是解释不清的账。
#:
#: 为什么不按机场分的几类：`speed_mode` / `route_auto_pause` / `2d_mode` 是"这段时间
#: 我怎么跑"（跟进程走）；`category_selection` / `modules` 是子映射，档里带整套值会让
#: "这一档特殊在哪"看不出来；操作手感、防卡死、通知、设备、外观都不是机场的属性。
#:
#: `auto_delay_enabled` 在名单里（档可以携带它），但工作区硬约束是**它必须保持关闭**：
#: 出厂基线与用户默认都是 false，建档与对齐一律只是照抄现值，任何代码都不得把它写成 true。
OVERRIDE_KEYS = (
    # 任务与航线
    "bonus_staff", "vehicle_buy", "skip_staff", "delay_bribe",
    "random_task_order", "skip_unassigned", "route_back_minutes",
    # 塔台与延迟
    "auto_delay_enabled", "auto_delay_units",
    # 按类别处理
    "category_processing_enabled", "tower_open_stand_only", "cancel_stand_filter",
    # 不起飞模式（整组按机场分：有的机场就只落地不飞）
    "no_takeoff_mode", "no_takeoff_switch_interval", "no_takeoff_logout_enabled",
    "no_takeoff_auto_logout_interval", "standalone_logout_interval",
)


def split_overrides(overrides):
    """→ (这一档真正要覆盖的键, 被白名单挡掉的键)。"""
    ok = {k: v for k, v in (overrides or {}).items() if k in OVERRIDE_KEYS}
    return ok, sorted(set(overrides or {}) - set(ok))


def read_airport(ocr, frame, roi=REGION_AIRPORT_CODE, pad=2):
    """返回 (三字码或 None, 置信度, 原始文本)。

    第三个值留着是为了日志能说出"到底读成了什么"。只报"没认出来"的话，下一次还是
    不知道该改 ROI 还是该改判据 —— 真机上 'ZRH' 和 '7RH' 是两种完全不同的修法。

    `roi` 可以是单个 ROI 元组，也可以是 ROI 阶梯（逐项 4 元组），按顺序试、先读出
    合法三字码的为准（新版 3.9.0 与旧版 ≤3.7.x 位置不兼容）。

    `ocr` 由调用方给（引擎自己那一份 TextOcr）。刻意不在模块里建单例：那样引擎的
    `self.textocr` 和这里这份就是两个 15MB 会话，而 T6 刚刚花力气把"只加载一份"钉死。
    """
    if ocr is None or frame is None:
        return None, 0.0, ""
    rois = roi if isinstance(roi[0], (tuple, list)) else (roi,)
    text, conf = "", 0.0
    for r in rois:
        text, conf = ocr.read_text(frame, r, pad=pad)
        s = (text or "").strip()
        if CODE_RE.match(s):
            return s, conf, s
    return None, conf, (text or "").strip()


def default_path(config_dir):
    return os.path.join(config_dir, "airports.json")


# ── 机场选择页：右侧列表 + 左栏大字（findings §3/§8，2026-10-17 两轮实测）──

#: 列表里「三字码」那一栏的 x 范围（全屏坐标）。
LIST_CODE_X = (1328, 1420)
#: 列表整体。扫亮字带只许在这块 y 里做 —— 列表外面同一列 x 上还有别的东西。
LIST_ROI = (1243, 31, 337, 849)
#: 点卡片用的 x（卡心）。实测 `input tap 1411 290` 点中 PRG 卡、左栏立刻刷成它。
LIST_TAP_X = 1411
#: 一次向下的滚动手势（x1,y1,x2,y2,duration_ms）：实测把内容推 521px ≈ 4.29 张卡。
SCROLL_FORWARD = (1411, 700, 1411, 250, 300)
#: 反向（把内容推回去，也就是往列表顶部走）。同一颗手势反过来用，实测同样有效。
SCROLL_BACK = (1411, 250, 1411, 700, 300)
#: 选择页左上角的返回箭头：它回到的是 **WoA 标题页**，不是主界面（findings §2）。
AIRPORT_BACK_TPL = 'back.png'
#: 标题页底部那颗「开始」所在的框（实测中心 (800,840)）。
AIRPORT_TITLE_START_ROI = (640, 770, 320, 120)
#: 找国旗圆盘的范围（x, y, w, h → x30..75 / y340..520）。
FLAG_ROI = (30, 340, 46, 181)
#: 左栏大字码那一列的扫描框（x, y, w, h → x61..109 / y340..540）。
LEFT_SCAN = (61, 340, 48, 200)
#: 左栏大字窗口的取样高度（真行高实测 18px，窗给 28 留 rec 的余量）。
LEFT_CODE_H = 28
#: 左栏大字码相对圆心的位置：圆心 y-13 起、48×28。pad 只许给 0 ——
#: x 110 起就是城市名，圆盘左边就是卡片边框，外扩一律读成杂字。
LEFT_CODE = (61, -13, 48, 28)

_BRIGHT = 195         # 三字码是白字：实测框内白字占 17%，亮度顶到 255


def code_row_bands(frame, x_range=LIST_CODE_X, roi=LIST_ROI, bright=_BRIGHT,
                   start_px=6, keep_px=2, min_h=10, max_h=26):
    """把列表当前视口里的三字码行切成 [(y_top, y_bot)]。

    为什么不套固定行距（121.4）：一次 swipe 推 521px，**不是卡距的整数倍**，滚完之后
    行顶落在任意 y 上（findings §8 实测 HKG 停在行顶 544）。按亮字带切是唯一不受
    滚动量影响的读法。

    `start_px`/`keep_px` 是行的起/续门槛（一行至少 6 个亮像素才算开始，之后 2 个就续上），
    这两个数和 10..26 的高度窗口都是从 a00_top.png 上量出来的，不是挑的：三字码带实测
    高 21px，被上下边缘切到的首尾行高不足 10 就不算一行。
    """
    if frame is None or not getattr(frame, "shape", None):
        return []
    import cv2
    import numpy as np
    x0, x1 = x_range
    _, y, _, h = roi
    fh = frame.shape[0]
    y0, y1 = max(0, int(y)), min(fh, int(y + h))
    gray = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    per_row = (gray > bright).astype(np.uint8).sum(axis=1)
    out = []
    i = 0
    while i < len(per_row):
        if per_row[i] < start_px:
            i += 1
            continue
        j = i
        while j + 1 < len(per_row) and per_row[j + 1] >= keep_px:
            j += 1
        if min_h <= j - i <= max_h:
            out.append((y0 + i, y0 + j + 1))
        i = j + 1
    return out


def read_list_codes(ocr, frame, x_range=LIST_CODE_X):
    """当前视口里读得出的行 → [(code, y_top, y_bot, conf)]。读不成 3 个大写字母就丢。

    逐行只喂裁片给 rec、不做 det：整屏 det 会把这些码当成一列文字，行与行之间的间距
    又比卡距小，框会粘连 —— 分栏位置是量死的，没必要再让 det 猜一次。
    """
    out = []
    if ocr is None or frame is None:
        return out
    x0, x1 = x_range
    for top, bot in code_row_bands(frame, x_range=x_range):
        text, conf = ocr.read(frame[top:bot, x0:x1])
        s = (text or "").strip().upper()
        if CODE_RE.match(s):
            out.append((s, top, bot, float(conf)))
    return out


def find_list_row(codes, target):
    """在 read_list_codes 的结果里找 target → 该行的中心 y；不在这一屏返回 None。"""
    for code, top, bot, _conf in codes or []:
        if code == target:
            return (top + bot) // 2
    return None


def flag_center(frame, roi=FLAG_ROI):
    """选择页左栏的国旗圆盘中心 y；找不到返回 None。

    判据来自 findings §8：圆盘实测 21×22、面积 279~310，HSV 里 S>90 且 V>80。
    面积下限放到 180、边长窗口放到 14..30，是给同一次量测里三帧之间的抖动留余量，
    再松就会把城市名首字母那种白块收进来。
    """
    if frame is None or not getattr(frame, "shape", None):
        return None
    import cv2
    x, y, w, h = roi
    sub = frame[y:y + h, x:x + w]
    if sub.size == 0:
        return None
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 90, 80), (180, 255, 255))
    n, _lab, stats, cent = cv2.connectedComponentsWithStats(mask, 8)
    best = None
    for i in range(1, n):
        bw = int(stats[i, cv2.CC_STAT_WIDTH])
        bh = int(stats[i, cv2.CC_STAT_HEIGHT])
        area = int(stats[i, cv2.CC_STAT_AREA])
        if 14 <= bw <= 30 and 14 <= bh <= 30 and area >= 180:
            if best is None or area > best[0]:
                best = (area, float(cent[i][1]) + y)
    return None if best is None else best[1]


def left_code_bands(frame, scan=LEFT_SCAN, bright=170, min_run=8, keep_run=3,
                    min_h=10):
    """左栏那一列里的候选文字带 [(y_top, y_bot)]（大字码、星星行、等级行都在里面）。"""
    if frame is None or not getattr(frame, "shape", None):
        return []
    import cv2
    import numpy as np
    x, y, w, h = scan
    fh, fw = frame.shape[:2]
    y0, y1 = max(0, int(y)), min(fh, int(y + h))
    gray = cv2.cvtColor(frame[y0:y1, x:min(fw, x + w)], cv2.COLOR_BGR2GRAY)
    per_row = (gray > bright).astype(np.uint8).sum(axis=1)
    out, i = [], 0
    while i < len(per_row):
        if per_row[i] < min_run:
            i += 1
            continue
        j = i
        while j + 1 < len(per_row) and per_row[j + 1] >= keep_run:
            j += 1
        if j - i >= min_h:
            out.append((y0 + i, y0 + j + 1))
        i = j + 1
    return out


def read_left_card(ocr, frame):
    """选择页左栏（当前选中机场）的大字三字码 → (code 或 None, conf)。

    这块的 y **会随卡片内容整块位移**：ZRH 版多一行「特殊进港航班数」，码在 y 380..406；
    HKG 版没那行，码在 450..476 —— 差 70px。所以两个"看起来都对"的固定 ROI 其实都不
    通用（findings §8 复核明确否掉了手册里的 (61,456,48,27)）。

    两条读法，顺序试：① 国旗圆盘定 y（findings §8 的主意，真帧 conf 1.00）；② 圆盘给不出
    就在左栏那一列逐行试读。②不是备胎而是必要 —— **圆盘判据是颜色相关的**：三色旗中间
    那道白条 S≈0，会把 21×22 的圆盘切成上下两条 21×7，够不上圆盘的高度窗口，于是
    `flag_center` 只找得到别的东西。2026-10-18 真机 INN（奥地利旗）实测：圆盘中心报在
    下面那排黄星上（y 494），而大字码在 y 461；逐行试读第一带就读出 'INN' conf 0.99，
    黄星那带读成 '女女'、等级那带读成 '号'，都被形状判据挡掉。
    """
    if ocr is None or frame is None:
        return None, 0.0
    cand = []
    cy = flag_center(frame)
    if cy is not None:
        lx, dy, lw, _lh = LEFT_CODE
        cand.append((lx, int(round(cy)) + dy, lw, LEFT_CODE_H))
    for top, _bot in left_code_bands(frame):
        cand.append((LEFT_SCAN[0], top, LEFT_SCAN[2], LEFT_CODE_H))
    best = (None, 0.0)
    for roi in cand:
        text, conf = ocr.read_text(frame, roi, pad=0)
        s = (text or "").strip().upper()
        if CODE_RE.match(s):
            return s, float(conf)
        if float(conf) > best[1]:
            best = (None, float(conf))   # 一条都没读成时，把最高那个分数交回去给日志用
    return best


class AirportStore(object):
    """`{"current": "ZRH", "profiles": {"ZRH": {"note": "苏黎世", "overrides": {...}}},
    "order": ["ZRH", "HKG"]}`

    文件不存在 = 谁都没配过档：`current` 为 None、任何三字码都没有覆盖键。
    这种状态下整套机制必须完全惰性，不许因为"没这个文件"就改变引擎行为。

    `order` 是**显示顺序的唯一真源**（2026-11-14 加）：建档追加到末尾，用户可以手动
    重排，删档时一并移除。它只管界面顺序，不参与引擎轮转判定 —— 轮转读的是机场档内容
    与识别结果，跟这张表谁在前谁在后无关。
    """

    def __init__(self, path):
        self.path = path
        self.data = {"current": None, "profiles": {}, "order": []}
        self.error = None            # 读不动/写不动的原因，只报一次

    # ── 读 ──
    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except FileNotFoundError:
            self.data = {"current": None, "profiles": {}, "order": []}
            return self.data
        except Exception as e:
            # 坏文件不能拖死引擎：按"没有档"继续跑，但把原因留住，日志要能说出来
            self.error = "%s: %s" % (type(e).__name__, e)
            self.data = {"current": None, "profiles": {}, "order": []}
            return self.data
        if not isinstance(raw, dict):
            self.error = "顶层不是对象（%s）" % type(raw).__name__
            self.data = {"current": None, "profiles": {}, "order": []}
            return self.data
        prof = raw.get("profiles")
        self.data = {
            "current": raw.get("current") if _valid(raw.get("current")) else None,
            "profiles": prof if isinstance(prof, dict) else {},
            "order": _reconcile_order(prof if isinstance(prof, dict) else {},
                                      raw.get("order")),
        }
        return self.data

    def order(self):
        """显示顺序；与 profiles 键集合严格一致（load/reconcile 之后必然成立）。"""
        return list(self.data.get("order") or [])

    @property
    def current(self):
        return self.data.get("current")

    def profile(self, code):
        p = self.data.get("profiles", {}).get(code)
        return p if isinstance(p, dict) else {}

    def note(self, code):
        n = self.profile(code).get("note")
        return n if isinstance(n, str) and n else None

    def overrides(self, code):
        """这一档要覆盖的键。只认对象里的 overrides，其余一概不读。"""
        ov = self.profile(code).get("overrides")
        return dict(ov) if isinstance(ov, dict) else {}

    # ── 写 ──
    def set_current(self, code):
        """只改 current 一个字段：先读盘上现有内容再合并，别拿内存快照替全世界保存。"""
        self._reload_for_write()
        self.data["current"] = code if _valid(code) else None
        return self._write()

    def put_profile(self, code, note=None, overrides=None):
        if not _valid(code):
            raise ValueError("三字码不合法：%r" % (code,))
        self._reload_for_write()
        prof = self.data["profiles"].setdefault(code, {})
        if note is not None:
            prof["note"] = str(note)
        if overrides is not None:
            prof["overrides"] = dict(overrides)
        self._append_order(code)
        return self._write()

    def delete_profile(self, code):
        """删一档：profiles 与 order 一起少掉它，`current` 不动。

        生效值自然回退默认 —— 识别态（current）记的是"引擎现在认到哪个机场"，
        跟有没有建档是两件事，删档不该去改它。
        """
        if not _valid(code):
            raise ValueError("三字码不合法：%r" % (code,))
        self._reload_for_write()
        had = self.data["profiles"].pop(code, None) is not None
        self.data["order"] = [c for c in self.order() if c != code]
        return self._write(), had

    def reorder(self, codes):
        """按给定顺序写 order；必须是 profiles 键的一个排列（集合相等、无重复）。"""
        if not isinstance(codes, list):
            raise ValueError("order 要是一个列表（收到 %r）" % type(codes).__name__)
        self._reload_for_write()
        keys = list(self.data["profiles"])
        if len(set(codes)) != len(codes) or set(codes) != set(keys):
            raise ValueError("order 必须是现有档的排列：表里 %s，收到 %s" % (keys, codes))
        self.data["order"] = list(codes)
        return self._write()

    def _append_order(self, code):
        order = self.data.get("order")
        if not isinstance(order, list):
            order = self.data["order"] = list(self.data["profiles"])
        if code not in order:
            order.append(code)

    def _reload_for_write(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict) and isinstance(raw.get("profiles"), dict):
                self.data = {"current": raw.get("current"),
                             "profiles": raw["profiles"],
                             "order": _reconcile_order(raw["profiles"], raw.get("order"))}
        except Exception:
            pass          # 没有/读不动就按内存里这份写，等于首次创建

    def _write(self):
        d = os.path.dirname(self.path)
        if d:
            os.makedirs(d, exist_ok=True)
        tmp = "%s.tmp-%d" % (self.path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)
        return self.data


def _reconcile_order(profiles, order):
    """order 与 profiles 键集合对账：剔掉没档的、把漏掉的档追加到末尾、去重。

    旧文件（2026-11-14 之前建的）没有 order 字段 —— 这里用 profiles 的插入序生成一次，
    所以老档不会凭空换顺序，也不需要迁移脚本。
    """
    keys = list(profiles)
    if not isinstance(order, list):
        return keys
    out = [c for c in order if isinstance(c, str) and c in set(keys)]
    # 去重但保留首次出现的位置
    seen = set()
    out = [c for c in out if not (c in seen or seen.add(c))]
    out += [c for c in keys if c not in seen]
    return out


def _valid(code):
    return isinstance(code, str) and bool(CODE_RE.match(code))

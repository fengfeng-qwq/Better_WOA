# -*- coding: utf-8 -*-
"""地勤读数的判定器（纯函数，不碰设备）。

2026-10-24 的 150 张失败偏置金标上：
- 模板 9/150，ONNX 149/150（L0009 已按图修正）；
- ONNX conf < 0.85 时回退模板，能修掉 L0063（65/71 被 ONNX 读成 46/57，conf 0.77）。

规则刻意保持小：高置信 ONNX > 模板 > 低置信 ONNX > None。
总数先验/帧投票留到后续，先用这一条能解释清楚的规则。
"""

CONF_THRESHOLD = 0.85


def choose_staff(template_val, onnx_val, onnx_conf, threshold=CONF_THRESHOLD):
    """返回 (可用地勤数, 理由)。三个输入都应是已解析的“可用数”。"""
    try:
        conf = float(onnx_conf or 0.0)
    except (TypeError, ValueError):
        conf = 0.0
    if onnx_val is not None and conf >= threshold:
        return onnx_val, "onnx_high_conf"
    if template_val is not None:
        return template_val, "template_fallback"
    if onnx_val is not None:
        return onnx_val, "onnx_only"
    return None, "none"


STAFF_TOTAL_SANITY = 700


def parse_staff_val(text, limit=STAFF_TOTAL_SANITY):
    """影子专用解析器：从 rec 交回的串里取「可用/总数」，算出可用数。

    来源：逻辑自 `engine/main_adb.py` 的 `_parse_staff_val` 外提，判式逐字照抄；
    唯一改动是总数上限由调用方传（原来是 `getattr(self, "STAFF_TOTAL_SANITY", 700)`）。

    不复用 ocr.parse_staff_count —— 它把 '/' 后面的整串数字都当分母，而 rec 在真机上
    经常把邻居胶囊或飞机光标一起吞进来：'40/71 4' 被读成 40 和 714，交回 674，于是
    一次本来**一致**的读取被记成不一致（10-17 夜里 19 条不一致离线重放：4 条其实一致、
    5 条本就含糊，只有 10 条是真不一致，且全属同一次模板误读）。
    影子存在的意义就是独立复核，跟着同一个 bug 走就没意义了，所以这里自己扫：
    分子取 '/' 前紧邻的 ≤3 位，分母取 '/' 后紧邻的 ≤3 位；分母后面还跟着数字
    （'68/714'）就是含糊串，不猜 —— 交回 None 让它落进「onnx 没读出」。
    总数还要过与模板同一条 STAFF_TOTAL_SANITY（现值 700）：2026-10-24 20:03 那个机场
    总人数是 103（'49/103'），原来只收两位分母，整晚 98% 被记成「onnx 读不出」。
    前缀杂点（'¥41/71'、'-‘61/71'）天然被跳过，因为分子只往回吃数字。
    """
    if not text:
        return None
    i = text.find("/")
    if i <= 0:
        # rec 偶尔把斜杠读成 '1'：'52/75' → '52175'。只在整串正好 5 位、
        # 中间那位是 '1' 时按 2+1+2 拆，别把普通杂串也猜成数字。
        # 2026-10-24 14:49 的真机帧就是这个（模板读 73/75→可用 2，真值 52/75→23）。
        if len(text) == 5 and text.isdigit() and text[2] == "1":
            av, bv = int(text[:2]), int(text[3:])
            return bv - av if bv >= av else None
        return None
    a = ""
    j = i - 1
    while j >= 0 and text[j].isdigit() and len(a) < 3:
        a = text[j] + a
        j -= 1
    b = ""
    k = i + 1
    while k < len(text) and text[k].isdigit() and len(b) < 3:
        b += text[k]
        k += 1
    if not a or not b or (k < len(text) and text[k].isdigit()):
        return None
    av, bv = int(a), int(b)
    if bv > limit or av > bv:
        return None
    return bv - av

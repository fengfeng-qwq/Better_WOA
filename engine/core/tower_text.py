# -*- coding: utf-8 -*-
"""塔台倒计时读数里的文本判据（纯函数，不碰设备）。

来源：逻辑自 `engine/main_adb.py` 的 `_tower_time_marked` 外提，判据逐字照抄。
"""


def tower_time_marked(text):
    """串里有没有小时/分钟标记。

    没有就是漏位的可疑形状 —— '8m35s' 被读成 '35s' 正是这个（少一个分钟位就少
    8 分钟，剩余时间偏小会让续延提前）。这种一律交给模板阶梯交叉核。"""
    t = (text or "").lower()
    return "h" in t or "m" in t

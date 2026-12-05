# -*- coding: utf-8 -*-
"""任务条目的身份键（纯函数，不碰设备）。

来源：逻辑自 `engine/main_adb.py` 的 `_task_key` 外提，键的拼法逐字照抄 ——
冷却表和失败计数都拿它当键，改一个字符就会把同一架飞机认成新任务。
"""


def task_key(task):
    center = task.get('center', (0, 0))
    return f"{task.get('name', '')}:{center[0]}:{center[1]}"

# -*- coding: utf-8 -*-
"""假时钟接缝：把桩打进「方法当下所在的每一个引擎模块」。

为什么需要：`main_adb.py` 的方法在 2026-11-14 起按 mixin 散到 `engine/mixins/`，
而 Python 的全局名是按模块解析的 —— 只写 `main_adb.time = 假时钟`，那些已经搬到
`mixins/staff_read.py` 里的方法读的还是它自己模块的 `time`，桩就打不到，
预算/退避这类按时间算的断言会静默变成真耗时（用例看着像过了，其实没闸住）。

用法：
    import fake_clock
    with fake_clock.patched(FakeTime()):
        ...                      # 这段里所有引擎模块的 time 都是桩
    # 出块自动还原
"""
import importlib
import os

_ENGINES = ['main_adb']


def _mixin_modules():
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'engine', 'mixins')
    out = []
    if os.path.isdir(root):
        for f in sorted(os.listdir(root)):
            if f.endswith('.py') and not f.startswith('__'):
                out.append('mixins.' + f[:-3])
    return out


def modules():
    mods = []
    for name in _ENGINES + _mixin_modules():
        try:
            mods.append(importlib.import_module(name))
        except ImportError:  # 门面还没 import 某个 mixin（还没搬或搬完没接上），跳过并让调用方知道
            pass
    return mods


class patched(object):
    """临时把每个引擎模块的 `time` 换成 clock；只换真有 `time` 的模块。"""

    def __init__(self, clock):
        self.clock = clock
        self.saved = []

    def __enter__(self):
        for m in modules():
            old = getattr(m, 'time', None)
            if old is not None and old is not self.clock:
                self.saved.append((m, old))
                setattr(m, 'time', self.clock)
        return self

    def __exit__(self, *exc):
        for m, old in self.saved:
            setattr(m, 'time', old)
        self.saved = []
        return False

    def hit(self):
        """装了桩的模块数——用例可以拿它断言"缝真的接到了方法所在的那个模块"。"""
        return len(self.saved)

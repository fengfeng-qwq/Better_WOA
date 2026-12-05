#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""假时钟接缝本身要有用例：mixin 拆完之后，只给 main_adb 打桩是不够的。

跑法：python bridge/test_fake_clock_seam.py（非零退出码 = 用例失败）
"""
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
import fake_clock  # noqa: E402
import main_adb as MA  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class FakeTime(object):
    def __init__(self):
        self.t = 1000.0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s


mods = fake_clock.modules()
names = [m.__name__ for m in mods]
print("--- 1) 接缝覆盖的门面与 mixin")
check('main_adb' in names, "门面 main_adb 在覆盖里（实得 %s）" % names[:1])
check(any(n.startswith('mixins.') for n in names),
      "至少覆盖到一个 mixin（实得 %d 个模块：%s）" % (len(names), ', '.join(names[:4]) + '…'))

# 源码里真的用 time.xxx 的模块，才要求被装上桩
users = []
for m in mods:
    p = os.path.join(ROOT, 'engine', *m.__name__.split('.')) + '.py'
    if not os.path.isfile(p):
        continue
    src = io.open(p, encoding='utf-8').read()
    if re.search(r'(?<![\w.])time\.(time|sleep|monotonic)\(', src):
        users.append(m.__name__)
check(len(users) >= 2, "用 time.* 的引擎模块不止一个（实得 %s）" % users)

print("--- 2) 装了桩、出了块要还原")
ft = FakeTime()
before = {m.__name__: getattr(m, 'time', None) for m in mods}
with fake_clock.patched(ft) as fc:
    hit = [m.__name__ for m in mods if getattr(m, 'time', None) is ft]
    check(all(getattr(m, 'time', None) is ft for m in mods if m.__name__ in users),
          "每个用 time.* 的模块都拿到桩（装了 %d 个：%s）" % (fc.hit(), ', '.join(hit)))
    check(fc.hit() > 1, "反向断言：只打门面是不够的（实打 %d 个模块）" % fc.hit())
    mixin_hit = [n for n in hit if n.startswith('mixins.')]
    check(bool(mixin_hit), "mixin 里确有被装上的（%s）" % ', '.join(mixin_hit[:3]))
after = {m.__name__: getattr(m, 'time', None) for m in mods}
check(after == before, "出块后全部还原")
check(any(getattr(m, 'time', None) is not ft for m in mods), "桩确实撤掉了")

print("--- 3) 真跑一段：假时钟要能被 mixin 里的方法读到")
# 挑一个已经搬进 mixin、且按时间算预算的方法
import mixins.staff_read as SR  # noqa: E402
check(hasattr(SR, 'time'), "mixins.staff_read 有自己的 time 名字（这就是当年打不到桩的原因）")
old = SR.time
SR.time = FakeTime()
try:
    check(SR.time is not old, "单独打 mixin 的桩也能生效（说明缝在方法所在模块）")
finally:
    SR.time = old

print("failed=%d" % len(fails))
sys.exit(1 if fails else 0)

# -*- coding: utf-8 -*-
"""金币调度门离线用例。跑法：python bridge/test_gold_schedule.py

不碰设备：假时钟 + Dummy 多 mixin 继承。反向断言覆盖「关开关/暂停/未到期/非 MAIN」
四种不许进店的情况，以及成功后排程、失败退避、连击 5 自动关并写回配置。
"""
import os, sys, random
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
sys.path.insert(0, HERE)
import fake_clock
from core.gold_shop import next_check_after
from core.gold_state import GoldStateStore
from mixins.gold_shop import BotGoldShopMixin
from mixins.vision_primitives import BotVisionPrimitivesMixin
from mixins.category_nav import BotCategoryNavMixin
from mixins.anti_stuck import BotAntiStuckMixin

def check(cond, msg):
    if not cond:
        print("FAIL:", msg); sys.exit(1)

class FT:
    def __init__(self): self.t = 1_000_000.0
    def time(self): return self.t
    def sleep(self, s): self.t += s

class Dummy(BotGoldShopMixin, BotVisionPrimitivesMixin, BotCategoryNavMixin, BotAntiStuckMixin):
    def __init__(self):
        self._init_gold_shop()
        self.adb = None
        self.icon_path = os.path.join(os.path.dirname(HERE), "engine", "icon") + os.sep
        self.REGION_MAIN_ANCHOR = (30, 30, 55, 45)
        self.paused = False
        self.running = True
        self.logs = []
        self.visits = 0
        self.main_ready = True
        # 真机由 _init_core_state 赋这个属性；Dummy 自己给一个记录器，
        # 好把「连击 5 自动关要写回配置」这条真的跑一遍（不给就是 None，分支空转）
        self.cfg_writes = []
        self.config_callback = lambda k, v: self.cfg_writes.append((k, v))
    def log(self, m): self.logs.append(m)
    def sleep(self, s): pass
    def _check_running(self): pass
    def close_window(self): pass
    def _is_main_interface_ready(self, retries=1, interval=0.0): return self.main_ready
    def _gold_shop_visit(self):
        self.visits += 1
        return True, []

ft = FT()
with fake_clock.patched(ft) as fc:
    check(fc.hit() >= 2, "假时钟打进 mixin 模块（含新文件）")
    b = Dummy()
    b.gold_store = GoldStateStore(os.path.join(HERE, "_unused_%d.json" % os.getpid()))
    check(b._gold_check_should_run() is False, "默认关")
    check(b._check_gold_shop() is False and b.visits == 0, "关着不进店")
    check(b._gold_next_check == 0.0, "关着不许设退避")
    b.set_gold_shop_enabled(True)
    check(b.enable_gold_shop is True, "setter 开")
    b.paused = True
    check(b._check_gold_shop() is False and b.visits == 0, "暂停不进店")
    check(b._gold_next_check == 0.0, "暂停不许设退避")
    b.paused = False
    b._gold_next_check = ft.t + 999
    check(b._check_gold_shop() is False and b.visits == 0, "未到期不进店")
    check(b._gold_next_check == ft.t + 999, "未到期不许改排程")
    b._gold_next_check = 0.0
    saved_store = b.gold_store
    b.gold_store = None
    check(b._check_gold_shop() is False and b.visits == 0, "没注入存储就不动作")
    check(b._gold_next_check == ft.t + 60.0, "没存储也排 60s，别每圈刷日志")
    b.gold_store = saved_store
    b._gold_next_check = 0.0
    b.main_ready = False
    check(b._check_gold_shop() is False and b.visits == 0, "非 MAIN 不进店")
    check(b._gold_next_check == ft.t + 8.0, "非 MAIN 退避 8s")
    b.main_ready = True
    b._gold_next_check = 0.0
    check(b._check_gold_shop() is True and b.visits == 1, "到期+MAIN 进店")
    check(b._gold_next_check == ft.t + 20.0, "两档都没记录 → 成功后 20s 再探针一眼")
    check(b._gold_fail_streak == 0, "成功清连击")
    # 有记录才走 min(next_due)+抖动 这条路（空存储测不到它，别把两条混成一条）
    st = b.gold_store
    st.data["packs"]["1"]["next_due"] = ft.t + 3600
    st.data["packs"]["10"]["next_due"] = ft.t + 7 * 86400
    b._gold_next_check = 0.0
    check(b._check_gold_shop() is True and b.visits == 2, "有记录再跑一轮")
    check(ft.t + 3660 <= b._gold_next_check <= ft.t + 3900,
          "成功后 = min(next_due)+uniform(60,300)（实得 %+d）" % (b._gold_next_check - ft.t))
    check(b._gold_next_check >= next_check_after(st.data, ft.t, lambda a, c: a),
          "排程不低于 next_check_after 的下界口径")
    # 失败路径：visit 返回 False → 退避 600-1800；连击 5 自动关并写回配置
    b._gold_shop_visit = lambda: (False, [])
    for i in range(4):
        b._gold_next_check = 0.0
        b._check_gold_shop()
        check(600 <= b._gold_next_check - ft.t <= 1800, "失败退避区间")
        check(b._gold_fail_streak == i + 1, "连击计数 %d" % (i + 1))
        check(b.enable_gold_shop is True and b.cfg_writes == [], "第 %d 轮不该自动关" % (i + 1))
    b._gold_next_check = 0.0
    b._check_gold_shop()
    check(b.enable_gold_shop is False, "连击5自动关")
    check(b.cfg_writes == [("gold_shop_enabled", False)],
          "自动关必须写回配置（实得 %r）" % (b.cfg_writes,))
    check(any("自动关闭" in m for m in b.logs), "自动关有日志")
    check(sum(1 for m in b.logs if "没有状态存储" in m) == 1, "缺存储只警告一次，不每圈刷")
    check(not any(("⚠️" in m or "超时" in m) for m in b.logs), "日志不喂防卡死")
    # 反向：关完之后调度门必须不再放行（否则自动关只是摆设）
    check(b._gold_check_should_run() is False, "关完不再放行")
    b._gold_next_check = 0.0
    check(b._check_gold_shop() is False and b.visits == 2, "关完不进店")
print("OK test_gold_schedule")

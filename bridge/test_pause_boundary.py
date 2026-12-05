# -*- coding: utf-8 -*-
"""暂停要在「架次边界」生效，不能等整列候选跑完。

用户报的是：进入人力不足短缺模式后按暂停，还要很久继续找下一架飞机。
根因在 `scan_and_process` 末尾的执行循环没有自查 `paused` —— 暂停检查只在
`_do_main_loop` 顶部（`_check_paused`），而短缺模式下 `handle_stand_task`
人力不足走的是「`stand_skip_index += 1`；return False」（跳过这架试下一架），
一列十几架就会把整列走完才回到顶部。Doing 那条循环早就有这句自查（注释写着
"架次边界响应暂停"），漏了通用这条。

不需要设备：`WoaBot.__init__` 只置属性（`self.adb = None`、`self.ocr = None`），
不连 adb；被覆盖掉的 `_check_and_recover_interface` / `_locate_on_screen` 这些
才是真会拿截图去做模板匹配的。所以用真构造函数起，再把 I/O 方法换成桩。
跑法：python bridge/test_pause_boundary.py（非零退出码 = 用例失败）
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
from main_adb import WoaBot  # noqa: E402


class FakeAdb(object):
    def get_screenshot_cached(self, max_age_ms=30):
        return "frame"

    def get_screenshot(self):
        return "frame"


def make_bot(n_candidates=12, paused=False, on_execute=None):
    """造一个只够 scan_and_process 跑到执行循环的 WoaBot，全程不碰设备。"""
    b = WoaBot(log_callback=lambda m: None, config_callback=None, instance_id=1)
    b.paused = paused
    b.running = True
    b.adb = FakeAdb()

    # 短缺模式：用户报的那条路径
    b.in_staff_shortage_mode = True
    b.stand_skip_index = 0
    b.enable_no_takeoff_mode = False
    b.enable_random_task = False
    b.next_list_refresh_time = 0.0
    b.last_staff_check_time = time.time() + 3600   # 跳过阶段 3 的地勤 OCR

    # 只把真会做图像匹配 / adb 的方法换成桩，其余走真代码
    b._check_and_recover_interface = lambda current_screen=None: None
    b._periodic_15s_check = lambda screen=None, **kw: None
    b._cleanup_task_cooldown = lambda: None
    b._check_and_perform_auto_delay = lambda screen=None: False
    b._locate_on_screen = lambda *a, **kw: None
    b.close_window = lambda *a, **kw: None
    b._quick_detect_state = lambda screen: WoaBot.STATE_MAIN
    b._scan_tasks_ultra_fast = lambda screen: list(range(n_candidates))
    b._map_task_to_handler = lambda i: {"type": "stand", "handler": None,
                                        "score": 0.9, "name": "plane_%d" % i,
                                        "center": (10, 10)}
    b._is_task_on_cooldown = lambda t: False
    b._is_module_enabled = lambda name: True
    calls = []
    screens = []

    def _exec(t, screen=None):
        calls.append(t["name"])
        screens.append(screen)
        if on_execute is not None:
            on_execute(b, t, calls)
        return False                           # 短缺模式下每架都"跳过本架"
    b._execute_task = _exec
    b._exec_screens = screens
    return b, calls


def case_paused_walks_nothing():
    b, calls = make_bot(12, paused=True)
    r = b.scan_and_process()
    return (r is False and len(calls) == 0), {"执行次数": len(calls), "返回": r}


def case_not_paused_walks_all():
    """正对照：没暂停时这列必须被走完，否则上一条的 0 就没有意义。

    顺带钉住新契约：每次执行都要把**扫描那一帧**递给 _execute_task —— 卡片正面
    哈希（reappeared 的身份）只能取自"扫到这条候选的那一帧"，handler 里再截图
    就晚了，列表会重排。
    """
    b, calls = make_bot(12, paused=False)
    b.scan_and_process()
    got_frame = all(s is not None for s in b._exec_screens)
    return len(calls) == 12 and got_frame, {"执行次数": len(calls),
                                            "每次都带帧": got_frame}


def case_pause_during_walk_stops_next_frame():
    """最贴近用户动作的一测：跑到第 3 架时才按下暂停。"""
    b, calls = make_bot(12, paused=False,
                        on_execute=lambda bot, t, seen: setattr(bot, "paused", True)
                        if len(seen) == 3 else None)
    b.scan_and_process()
    return len(calls) == 3, {"按暂停前已执行": len(calls), "期望": 3}


def main():
    checks = [("暂停时整列一架都不该执行", case_paused_walks_nothing),
              ("没暂停时 12 架全部执行（正对照）", case_not_paused_walks_all),
              ("走到第 3 架才暂停，就停在第 3 架", case_pause_during_walk_stops_next_frame)]
    bad = 0
    for name, fn in checks:
        ok, info = fn()
        print("%-34s %s  %s" % (name, "PASS" if ok else "FAIL", info))
        bad += 0 if ok else 1
    print("failed=%d" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

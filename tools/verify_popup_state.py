"""验收改动 A：_quick_detect_state 会不会把"盖住中央的结算弹窗"误判成主界面。

正反两组都要跑，只跑一组等于没验：
  弹窗组 = 用户那张 19:07 的航线完成结算截图   → 期望 STATE_POPUP
  对照组 = 真机当前画面（无弹窗）              → 期望 STATE_MAIN
改之前弹窗组是 STATE_MAIN（main_interface.png 在它上面仍有 0.983），这正是
_handle_popup_state 永远跑不到、脚本连做 22 次盲做的直接原因。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))
DEV = "127.0.0.1:16384"

import cv2  # noqa: E402
from adb_controller import AdbController  # noqa: E402
from main_adb import WoaBot  # noqa: E402

# 截图路径不写死在仓库里（本仓库将来公开，个人机器路径不外发）：
# 用 WOA_POPUP_SHOT 环境变量，或把路径作为第一个参数传进来。
POPUP = os.environ.get("WOA_POPUP_SHOT") or (sys.argv[1] if len(sys.argv) > 1 else "")
if not POPUP:
    raise SystemExit("没给弹窗截图路径：设 WOA_POPUP_SHOT=<png> 或把路径当第一个参数传")

names = {v: k for k, v in {
    'STATE_MAIN': WoaBot.STATE_MAIN, 'STATE_POPUP': WoaBot.STATE_POPUP,
    'STATE_TOWER_MENU': WoaBot.STATE_TOWER_MENU,
    'STATE_TASK_DETAIL': WoaBot.STATE_TASK_DETAIL,
    'STATE_TRANSITION': getattr(WoaBot, 'STATE_TRANSITION', None),
    'STATE_UNKNOWN': WoaBot.STATE_UNKNOWN,
}.items() if v is not None}


def show(tag, screen, bot):
    st = bot._quick_detect_state(screen)
    reward = bot._reward_overlay_present(screen)
    print("  %-26s 判定=%-14s 领奖区有按钮=%s"
          % (tag, names.get(st, st), reward))
    return st


bot = WoaBot()
bot.adb = AdbController(target_device=DEV, control_method="adb",
                       screenshot_method="adb")
try:
    print("=== 改动 A 的正反对照 ===")
    img = cv2.imread(POPUP)
    h, w = img.shape[:2]
    popup = cv2.resize(img, (1600, 900), interpolation=cv2.INTER_AREA) \
        if (w, h) != (1600, 900) else img
    s_popup = show("弹窗截图（19:07）", popup, bot)

    live = bot.adb.get_screenshot()
    s_live = show("真机当前画面（无弹窗）", live, bot) if live is not None else None

    ok = (s_popup == WoaBot.STATE_POPUP
          and s_live == WoaBot.STATE_MAIN)
    print("\n%s" % ("PASS：弹窗判成 POPUP、干净画面仍判 MAIN" if ok else
                    "FAIL：期望 POPUP / MAIN，实得 %s / %s"
                    % (names.get(s_popup), names.get(s_live))))
    sys.exit(0 if ok else 1)
finally:
    try:
        bot.adb.close()
    except Exception:
        pass

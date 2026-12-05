# -*- coding: utf-8 -*-
"""WoaBot 的 vehicle（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

import cv2
import numpy as np
import time


class BotVehicleMixin:
    def _color_blobs(self, screen, window, kind, merge, shape):
        """在 window=(x,y,w,h) 内按颜色找连通块（先膨胀，把描边+文字合成整块）。"""
        if screen is None or screen.ndim != 3:
            return []
        x, y, w, h = window
        zone = screen[y:y + h, x:x + w]
        if zone.size == 0:
            return []
        b = zone[:, :, 0].astype(int)
        g = zone[:, :, 1].astype(int)
        r = zone[:, :, 2].astype(int)
        if kind == "yellow":
            m = ((r > 190) & (g > 140) & (b < 120) & ((r - b) > 80))
        elif kind == "green":
            m = ((g > 170) & (r < 160) & ((g - r) > 50))
        else:
            m = ((r > 190) & (g < 110) & (b < 110))
        m = cv2.dilate(m.astype(np.uint8), np.ones((merge, merge), np.uint8))
        count, _, stats, _ = cv2.connectedComponentsWithStats(m, 8)
        wmin, wmax, hmin, hmax = shape
        out = []
        for i in range(1, count):
            bw, bh, area = int(stats[i, 2]), int(stats[i, 3]), int(stats[i, 4])
            if area >= 200 and wmin <= bw <= wmax and hmin <= bh <= hmax:
                out.append((x + int(stats[i, 0]), y + int(stats[i, 1]), bw, bh, area))
        return out

    def _find_vehicle_popup_button(self, screen, kind="yellow"):
        """弹窗里按颜色找「购买」(黄) / 「确认」(绿) 按钮，返回逻辑坐标中心。

        不用固定坐标：不同车辆的弹窗左右位置不一样（实测差 65 像素）。
        """
        shape = (60, 140, 18, 45) if kind == "yellow" else (60, 140, 18, 50)
        blobs = self._color_blobs(screen, self.VEHICLE_POPUP_BTN_WIN, kind,
                                  9 if kind == "yellow" else 5, shape)
        if not blobs:
            return None
        bx, by, bw, bh, _ = max(blobs, key=lambda b: b[4])
        return bx + bw // 2, by + bh // 2

    def _vehicle_popup_open(self, screen):
        return (self._find_vehicle_popup_button(screen, "yellow") is not None
                or self._find_vehicle_popup_button(screen, "green") is not None)

    def _find_vehicle_shortage_icon(self, screen):
        """底部保障条里「黄色实心图标 + 右上角红色徽标」= 车辆/设备不足。

        返回图标中心：模板匹配只能给到红标自己的位置，而红标压在图标右上角，
        点它等于点图标的边角，弹窗不一定出来。
        """
        for ix, iy, iw, ih, _ in self._color_blobs(
                screen, self.VEHICLE_SUPPORT_ROW_WIN, "yellow", 5, (40, 90, 40, 90)):
            badge = self._color_blobs(screen, (ix + iw - 14, max(0, iy - 16), 36, 30),
                                      "red", 3, (10, 60, 10, 60))
            if badge:
                return ix + iw // 2, iy + ih // 2
        return None

    def _wait_vehicle_popup_button(self, kind, timeout):
        end = time.time() + timeout
        while time.time() < end:
            self._check_running()
            pos = self._find_vehicle_popup_button(self.adb.get_screenshot(), kind)
            if pos:
                return pos
            self.sleep(0.2)
        return None

    def _wait_vehicle_popup_closed(self, timeout):
        end = time.time() + timeout
        while time.time() < end:
            self._check_running()
            if not self._vehicle_popup_open(self.adb.get_screenshot()):
                return True
            self.sleep(0.2)
        return False

    def _buy_vehicle_flow(self):
        """黄「购买」→ 绿「确认」→ 弹窗关闭。返回是否确实买成。"""
        buy = self._wait_vehicle_popup_button("yellow", 2.5)
        if not buy:
            self.log("   -> ⚠️ 弹窗里没找到黄色「购买」按钮")
            return False
        self.log(f"   -> 🛒 点击「购买」 @{buy}")
        self._reliable_click(*buy)
        confirm = self._wait_vehicle_popup_button("green", 3.0)
        if confirm:
            self.log(f"   -> ✅ 点击「确认」 @{confirm}")
            self._reliable_click(*confirm)
        if not self._wait_vehicle_popup_closed(2.5):
            self.log("   -> ⚠️ 点完确认弹窗仍在（绿币不足？），本轮放弃")
            return False
        return True

    def _exit_vehicle_buy_scene(self, max_rounds=4):
        """尝试从车辆购买界面安全退回，避免在购买页卡死。"""
        max_rounds = max(1, int(max_rounds))
        for _ in range(max_rounds):
            self._check_running()
            screen = self.adb.get_screenshot()
            if screen is None:
                self.sleep(0.15)
                continue
            if not self._vehicle_popup_open(screen):
                return True
            # 依次尝试返回、取消和右上角关闭，尽量兼容不同弹窗层级。
            if self.wait_and_click('back.png', timeout=0.9, click_wait=0.3, random_offset=2):
                continue
            if self.wait_and_click('cancel.png', timeout=0.9, click_wait=0.3):
                continue
            self.close_window()
            self.sleep(0.25)
        return not self._vehicle_popup_open(self.adb.get_screenshot())

    def handle_vehicle_check_task(self, target_pos=None):
        self.sleep(0.2)
        self.log(">>> [任务] 检查 Doing 状态...")
        screen = self.adb.get_screenshot()
        batch_hits = self._batch_locate_on_screen(screen, [
            # 限定在保障条带内找红标：右侧类别栏也有一模一样的红色徽标，
            # 全屏匹配会在它上面命中，然后被下面的回退逻辑当成点击目标
            ('red_warning', 'red_warning.png', 0.75, self.VEHICLE_SUPPORT_ROW_WIN),
            ('ground_done', 'ground_support_done.png', 0.8, self.REGION_BOTTOM_ROI),
        ])
        red_warn = batch_hits.get('red_warning')
        icon_pos = self._find_vehicle_shortage_icon(screen)
        if red_warn or icon_pos:
            self._no_operable_count = 0
            if not self.enable_vehicle_buy:
                self.log("   -> 🚨 发现车辆不足但未开启购买，跳过当前任务")
                self.close_window()
                return False
            if not icon_pos:
                # 只匹配到红标、没定位到黄色图标本体：此时任何点击都是盲点，
                # 曾因此点到底部条其他图标把视角带进 3D，宁可不买也不能乱点
                self.log("   -> 🚨 只匹配到红色徽标，未定位到保障图标本体，本轮不点击")
                return False
            tap = icon_pos
            self.log("   -> 🚨 发现车辆不足，准备购买 @%s" % (tap,))
            self._reliable_click(*tap)
            self.sleep(0.5)
            bought = self._buy_vehicle_flow()
            if not self._exit_vehicle_buy_scene():
                self.log("⚠️ [Doing] 购买界面未能正常退出，临时禁止 Doing 任务 8s")
                self.doing_task_forbidden_until = time.time() + 8.0
                return False
            self.close_window()
            if not bought:
                # 不把开关永久关掉：原实现一次绿币不足就再也不自动买车了
                self.log("   -> 🚗 本轮未购买成功（开关保持开启）")
                return False
            self.log("   -> ✅ 车辆购买完成")
            return True
        if screen is not None:
            res_done = batch_hits.get('ground_done')
            if res_done:
                self._no_operable_count = 0
                self.log("   -> 🕒 发现延误/完成飞机")
                if self.enable_delay_bribe:
                    agent_loc = self._locate_on_screen('stand_agent_false.png', screen)
                    if agent_loc:
                        self.log("   -> [贿赂] 点击服务代理...")
                        self.adb.click(agent_loc[0], agent_loc[1])
                        self.sleep(0.25)
                        bribe_ok = False
                        verify_start = time.time()
                        while time.time() - verify_start < 2.0:
                            self._check_running()
                            verify_screen = self.adb.get_screenshot()
                            if self._locate_on_screen('stand_agent_true.png', verify_screen, confidence=0.8):
                                bribe_ok = True
                                break
                            self.sleep(0.1)
                        if bribe_ok:
                            self.log("   -> [贿赂] 代理已激活")
                        else:
                            self.log("   -> [贿赂] 激活未确认，跳过结束服务避免误推出")
                            self.close_window()
                            return False
                self.adb.click(res_done[0], res_done[1])
                self.log("   -> ✅ 点击结束服务")
                self.sleep(0.5)
                return True
        self._no_operable_count += 1
        self.log(f"   -> 未发现可操作项目 ({self._no_operable_count}/{self._no_operable_threshold})")
        self.close_window()
        if self._no_operable_count >= self._no_operable_threshold:
            self.log("📋 [调度] 未发现可操作项目达到阈值，切换下个任务")
            self._no_operable_count = 0
            return False
        return True

# -*- coding: utf-8 -*-
"""自动领取金币：调度门 + 进店子流程。绝不 import main_adb。"""
import random
import time

from core import gold_shop as G


class BotGoldShopMixin:
    def _init_gold_shop(self, log_callback=None, config_callback=None, instance_id=1):
        self.enable_gold_shop = False
        self._gold_next_check = 0.0
        self._gold_fail_streak = 0
        self.gold_store = None          # 桥在 m_bot_start 注入单例；裸跑/单测自注
        self._gold_store_warned = False

    def set_gold_shop_enabled(self, enabled):
        enabled = bool(enabled)
        if self.enable_gold_shop == enabled:
            return
        self.enable_gold_shop = enabled
        self.log(">>> [配置] 自动领取金币: %s" % ("已开启" if enabled else "已关闭"))
        if enabled:
            self._gold_fail_streak = 0
            self._gold_next_check = 0.0

    def _gold_check_should_run(self):
        # 照塔台先例：独立开关，不被 modules 门吃掉
        return bool(self.enable_gold_shop)

    def _check_gold_shop(self):
        now = time.time()
        if not self.enable_gold_shop or self.paused or not self.running:
            return False
        if now < self._gold_next_check:
            return False
        if self.gold_store is None:
            if not self._gold_store_warned:
                self._gold_store_warned = True
                self.log("🔬 [金币] 没有状态存储（桥未注入），本功能不动作")
            self._gold_next_check = now + 60.0
            return False
        if not self._is_main_interface_ready(retries=1, interval=0.08):
            self._gold_next_check = now + 8.0
            self.log("🔬 [金币] 不在主界面，延后 8s")
            return False
        ok, bought = self._gold_shop_visit()
        if ok:
            self._gold_fail_streak = 0
            self._gold_next_check = G.next_check_after(
                self.gold_store.data, time.time(), random.uniform)
        else:
            self._gold_fail_streak += 1
            if self._gold_fail_streak >= 5:
                self.set_gold_shop_enabled(False)
                self._gold_fail_streak = 0      # 照 delay_async 的口径，关掉就归零
                if self.config_callback:
                    self.config_callback("gold_shop_enabled", False)
                self.log("🪙 [金币] 连续 5 轮失败，已自动关闭开关")
                self._gold_next_check = time.time() + 3600.0
            else:
                self._gold_next_check = time.time() + random.uniform(600, 1800)
        return ok

    def _gold_frame(self):
        self._check_running()
        return self.adb.get_screenshot()

    def _gold_enter_shop(self, frame):
        """入口只有一个：顶栏银币胶囊。匹配失败=放弃，不做盲 fallback 点击。"""
        pos = self._locate_on_screen(G.SILVER_ICON_TPL, frame, confidence=0.8,
                                     region=G.REGION_TOPBAR_ICONS)
        if pos is None:
            return False
        self.adb.click(pos[0], pos[1], random_offset=4)   # 量与点原子：同一帧
        for _ in range(20):
            self.sleep(0.15)
            f = self._gold_frame()
            if f is not None and self._locate_on_screen(
                    G.BACK_TPL, f, confidence=0.8, region=G.REGION_SHOP_BACK):
                return True
        return False

    def _gold_goto_gold_tab(self):
        """银币兑换卡（10000/1500）在「银币」tab 左侧紧邻银币区，而「金币」tab 落在 JP¥ 内购区。

        3.9.0 商店是一条连续横轨：银币 tab 初始落点右侧能看到 1 档（1500），10 档/1 档
        完整位置只需往左滑约 500px。切到银币 tab 并停在这里即可，寻卡交给 _gold_find_target。
        """
        for _ in range(3):
            f = self._gold_frame()
            if f is None:
                return False
            target = None
            for a, b in G.tab_word_boxes(f):
                t, c = self.textocr.read(f[822:864, max(0, a - 2):b + 2])
                if t.strip() == "银币" and c >= 0.8:
                    target = (a + b) / 2.0
                    break
            if target is None:
                return False
            u = G.underline_center(f)
            if u is not None and abs(u - target) <= 24:
                return True
            self.adb.click(int(target), 841, random_offset=3)
            for _ in range(14):
                self.sleep(0.15)
                f2 = self._gold_frame()
                u2 = G.underline_center(f2) if f2 is not None else None
                if u2 is not None and abs(u2 - target) <= 24:
                    return True
        return False

    def _gold_find_packs(self, frame):
        """pack → {"btn": rect|None, "pill": rect|None}；价格分类排除 US$/银币档。"""
        out = {p: {"btn": None, "pill": None} for p in G.PACKS}
        if frame is None:
            return out
        if G.popup_yes_score(frame) >= G.POPUP_YES_ON:
            return out          # 弹窗还开着：这一帧上的亮黄不能当卡片用
        for btn in G.yellow_buttons(frame):
            t, c = self.textocr.read_text(frame, G.price_roi(btn))
            p = G.classify_price(t)
            if p and c >= G.CONF_MIN and out[p]["btn"] is None:
                out[p]["btn"] = btn
        for pill in G.cream_pills(frame):
            x, y, w, h = pill
            pt, pc = self.textocr.read(frame[y:y + h, x:x + w])
            if not pt.strip().startswith("距下次刷新") or pc < G.CONF_MIN:
                continue                      # 奶油色误报二次闸
            t, c = self.textocr.read_text(frame, G.header_roi(x))
            p = t.strip()
            if p in out and c >= G.CONF_MIN and out[p]["pill"] is None:
                out[p]["pill"] = pill
        return out

    def _gold_resync(self, pack, pill):
        """游戏内剩余时间权威：读出来就校准 next_due（source=game）。"""
        f = self._gold_frame()
        if f is None:
            return
        x, y, w, h = pill
        t, c = self.textocr.read(f[y:y + h, x:x + w])
        rem = G.parse_remaining(t)
        if rem is None or c < G.CONF_MIN:
            self.log("🔬 [金币] %s 档胶囊读不出（%r conf %.2f），保持本地排程" % (pack, t, c))
            return
        self.gold_store.set_next_due(pack, time.time(), rem, G.remaining_margin(t))
        self.log("🔬 [金币] %s 档游戏内剩余 %s，校准 next_due（source=game）" % (pack, t.strip()))

    def _gold_exit_shop(self):
        f = self._gold_frame()
        pos = self._locate_on_screen(G.BACK_TPL, f, confidence=0.8,
                                     region=G.REGION_SHOP_BACK) if f is not None else None
        if pos:
            self.adb.click(pos[0], pos[1], random_offset=3)
        for _ in range(20):
            self.sleep(0.15)
            f = self._gold_frame()
            if f is not None and self._main_anchor_on(f):
                return True
        self.close_window()
        return self._is_main_interface_ready(retries=3, interval=0.2)

    def _gold_abort(self, reason):
        self.log("🔬 [金币] 本轮放弃：%s" % reason)
        self._gold_exit_shop()
        return False, []

    def _gold_read_balances(self, frame):
        """顶栏金/银余额；图标锚定抗位数漂移。读不出 None（调用方放弃）。"""
        out = {}
        for kind, tpl in (("gold", G.GOLD_ICON_TPL), ("silver", G.SILVER_ICON_TPL)):
            pos = self._locate_on_screen(tpl, frame, confidence=0.8,
                                         region=G.REGION_TOPBAR_ICONS)
            if pos is None:
                return None
            rx, ry, rw, rh = G.balance_roi(pos, kind)
            t, c = self.textocr.read(frame[ry:ry + rh, rx:rx + rw])
            n = G.normalize_num(t)
            if n is None or c < G.CONF_MIN:
                return None
            out[kind] = n
        return out

    @staticmethod
    def _gold_pack_visible(info):
        """目标档有完整在屏内的按钮或胶囊（贴边半截不算，先滑出来再认）。"""
        b = info.get("btn")
        if b is not None and b[2] >= 200 and b[0] >= 20 and b[0] + b[2] <= 1580:
            return True
        p = info.get("pill")
        if p is not None and p[0] >= 20 and p[0] + p[2] <= 1580:
            return True
        return False

    def _gold_wait_track_still(self, timeout=4.0):
        """等商店横轨惯性停稳再截图量坐标：滚动态第一下点击只停滚动、不触发按钮。"""
        import cv2
        t0 = time.time()
        prev = None
        while time.time() - t0 < timeout:
            self._check_running()
            f = self._gold_frame()
            if f is None:
                return None
            band = f[200:700, 0:1600]
            if prev is not None and cv2.absdiff(band, prev).mean() < 1.0:
                return f
            prev = band
            self.sleep(0.35)
        return self._gold_frame()

    def _gold_find_for_pack(self, pack):
        """等横轨停稳后在当前位置找目标档；找不到就往左滑再右滑，滑完同样等停稳。

        银币 tab 初始落点已能看到 1 档；往左滑约 500px 后 10 档与 1 档通常同框居中。
        全程只认 10000/1500 价格与胶囊头数额，绝不碰 JP¥ 内购卡。
        """
        f = self._gold_wait_track_still()
        packs = self._gold_find_packs(f)
        if self._gold_pack_visible(packs.get(pack) or {}):
            return packs
        for finger_right in (True, True, False, False):
            if finger_right:
                self.adb.swipe(250, 450, 800, 450, duration_ms=300)
            else:
                self.adb.swipe(1350, 450, 800, 450, duration_ms=300)
            f = self._gold_wait_track_still()
            packs = self._gold_find_packs(f)
            if self._gold_pack_visible(packs.get(pack) or {}):
                return packs
        return packs

    def _gold_popup_confirm(self, pack):
        """弹窗复核闸：数量+价格吻合才点是；不吻合点不。返回 True=已点是。

        只允许在「确认弹窗开着」的那一帧上下手，而且 OCR 与点击用同一帧：
        POPUP_YES 与购买按钮的 y 带本来就重叠，拿一张没弹窗的帧去点 (885,629)
        正好落在 1 档购买带上 —— 那是开新弹窗，不是关弹窗，误点零容忍不许。
        """
        f = None
        best_sc = 0.0
        for _ in range(20):
            self.sleep(0.15)
            cand = self._gold_frame()
            if cand is not None:
                sc = G.popup_yes_score(cand)
                best_sc = max(best_sc, sc)
                if sc >= G.POPUP_YES_ON:
                    f = cand
                    break
        if f is None:
            self.log("🔬 [金币] %s 档没等到确认弹窗（最高覆盖率 %.3f），一个点都不下" % (pack, best_sc))
            return False
        qt, qc = self.textocr.read_text(f, G.POPUP_QTY_ROI)
        pt, pc = self.textocr.read_text(f, G.POPUP_PRICE_ROI)
        ok = (G.normalize_num(qt) == G.QTY[pack] and qc >= G.CONF_MIN
              and G.classify_price(pt) == pack and pc >= G.CONF_MIN)
        # 「是」/「不」是居中模态的固定几何（§1 在两种弹窗上都量过）
        x, y, w, h = G.POPUP_YES if ok else G.POPUP_NO
        self.adb.click(x + w // 2, y + h // 2, random_offset=3)
        if not ok:
            self.log("🔬 [金币] 弹窗内容不符（数量 %r 价 %r），点不放弃" % (qt, pt))
            return False
        return True

    def _gold_buy_pack(self, pack, balances):
        packs = self._gold_find_for_pack(pack)
        btn = (packs.get(pack) or {}).get("btn")
        if btn is None:
            return "skip"
        if balances["silver"] < G.PRICE[pack]:
            self.log("🔬 [金币] 银币 %d 不足 %d，跳过 %s 档" % (
                balances["silver"], G.PRICE[pack], pack))
            return "skip"
        bx, by = btn[0] + btn[2] // 2, btn[1] + btn[3] // 2
        self.log("🔬 [金币] %s 档点购买按钮 (%d,%d) 框=%r" % (pack, bx, by, btn))
        self.adb.click(bx, by, random_offset=4)
        if not self._gold_popup_confirm(pack):
            return "fail"
        for _ in range(20):
            self.sleep(0.15)
            f2 = self._gold_frame()
            if f2 is not None and G.popup_yes_score(f2) < G.POPUP_YES_OFF:
                break
        else:
            return "fail"
        after = None
        t_wait0 = time.time()
        while time.time() - t_wait0 < 4.0:
            self.sleep(0.3)
            cand = self._gold_read_balances(self._gold_frame())
            if cand is None:
                continue
            after = cand
            if (balances["silver"] - after["silver"] == G.PRICE[pack]
                    and after["gold"] - balances["gold"] == G.QTY[pack]):
                break
        if after is not None:
            d_s = balances["silver"] - after["silver"]
            d_g = after["gold"] - balances["gold"]
            if d_s == G.PRICE[pack] and d_g == G.QTY[pack]:
                self.gold_store.record_purchase(pack, time.time())
                self.log("✅ [金币] %s 档购买成功：银 -%d 金 +%d，下次 %s" % (
                    pack, d_s, d_g,
                    time.strftime("%m-%d %H:%M", time.localtime(
                        self.gold_store.data["packs"][pack]["next_due"]))))
                return "bought"
            reason = "银 %+d 金 %+d" % (-d_s, d_g)
        else:
            reason = "余额读不出"
        # 点「是」不可逆：购买大概率已在游戏里发生（01-01 01:07 真机现场）。
        # 验收没过时改读游戏内冷却胶囊校准 due，不记整轮失败、不喂连击自动关。
        packs_after = self._gold_find_packs(self._gold_frame())
        pill = (packs_after.get(pack) or {}).get("pill")
        if pill is not None:
            self._gold_resync(pack, pill)
            self.log("🔬 [金币] %s 档点「是」后验收未过（%s），已按游戏内冷却校准" % (pack, reason))
            return "ok"
        self.log("🔬 [金币] %s 档点「是」后验收未过（%s），且未见冷却胶囊" % (pack, reason))
        return "fail"

    def _gold_shop_visit(self):
        """进店→读两档→该买的买、该校准的校准→退出。返回 (整轮成不成败, 买到的档)。"""
        self._check_running()
        frame = self._gold_frame()
        balances = self._gold_read_balances(frame) if frame is not None else None
        if balances is None:
            return self._gold_abort("顶栏余额读不出")
        if not self._gold_enter_shop(frame):
            return self._gold_abort("进店失败")
        if not self._gold_goto_gold_tab():
            return self._gold_abort("找不到银币 tab")
        bought = []
        recognized = False
        for pack in G.PACKS:
            self._check_running()
            packs = self._gold_find_for_pack(pack)
            info = packs.get(pack) or {}
            due = (self.gold_store.data["packs"][pack]["next_due"] or 0) <= time.time()
            if info.get("btn") is None and info.get("pill") is None:
                # §0.8 价格当安全常量：这一档既没亮黄按钮也没冷却胶囊 = 认不出来。
                # 单档认不出先放过（贴边/滚动都可能），两档都认不出才算整轮失败 ——
                # 否则界面改版或促销改价时，每一轮都"成功"，连击自动关永远不触发，
                # 而过期的 due 又让排程落到 60s 下限，变成每分钟进店退店空转。
                self.log("🔬 [金币] %s 档既没亮黄按钮也没冷却胶囊，这一帧不认" % pack)
                continue
            recognized = True
            if info.get("btn") is None:
                if due:
                    self._gold_resync(pack, info["pill"])
                continue
            balances = self._gold_read_balances(self._gold_frame()) or balances
            r = self._gold_buy_pack(pack, balances)
            if r == "fail":
                return self._gold_abort("%s 档购买失败" % pack)
            if r == "bought":
                bought.append(pack)
        if not recognized:
            return self._gold_abort("两档都没认出购买按钮或冷却胶囊")
        if not self._gold_exit_shop():
            return self._gold_abort("退出后未回主界面")
        return True, bought

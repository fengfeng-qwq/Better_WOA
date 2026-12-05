# -*- coding: utf-8 -*-
"""WoaBot 的 cost_read（mixin 物理拆分，行为零变化）。

方法体自 `engine/main_adb.py` 逐字节搬来，签名、阈值、坐标、日志文案、锁归属都没动；
`self` 仍是同一个 WoaBot 实例，所以 `getattr(self, ...)`、`setattr`、线程与定时器照旧。
本文件只 import core/ 与第三方，绝不 import main_adb（否则成环）。
"""

from core.staff_decider import CONF_THRESHOLD
import time


class BotCostReadMixin:
    def _cost_ladder(self, regions, screen_image, budget):
        """在给定的一帧上跑回退阶梯，不写日志。返回 (cost, tried, text, spent, cut)。"""
        t0 = time.time()
        deadline = t0 + budget
        text = ''
        tried = 0
        for i, region in enumerate(regions):
            text = self.ocr.recognize_number(region, mode='task',
                                             screen_image=screen_image) or ''
            tried = i + 1
            cost = self.ocr.parse_cost(text)
            if cost is not None:
                return cost, tried, text, time.time() - t0, False
            if time.time() >= deadline:
                return None, tried, text, time.time() - t0, True
        return None, tried, text, time.time() - t0, False

    def _read_task_cost(self, budget=0.9, screen_image=None, retry_budget=3.0):
        """读卡片上的地勤花费数字；读不到时**日志必须分型**，且坏帧要能救回来。

        闸和 check_global_staff 同一道（0.9s）：六个回退区只在读失败时才被跑满。
        但失败这一句以前只写「读取花费失败，盲做」，把两种完全不同的病混在一起：

        - `闸内未跑完`：0.9s 到点，候选区还没试完；
        - `全部候选落空`：六个区全跑完都没读出 —— 这一帧真的读不出来。

        13 点这一小时它占停机位轮次的 35/94 = 37%，不分开就查不下去。分型上线后
        真机 15/15 全是「闸内未跑完」，而且**全停在第 2 区**、耗时 1.19~1.44s。
        （「每个区各截一屏拖慢了」的假设已**证伪**：传帧下去耗时一位小数都没变。
        「0.9s 太紧」也被当年那个截断探针否掉了：22:48 截断#8 把闸后四区跑完仍无解。
        探针本身已于 2026-11-01 退役 —— ONNX 优先上线后它一次都没再触发过。）

        真凶是帧：00:12→00:45 的 8/8 次失败都是「手上这帧和之后两帧不一样、而那两帧
        彼此只差 0~31 像素」—— 屏幕在读取这一路里一直在变。所以这里加第二遍：投票判出
        本帧离群时，**就在共识帧上再跑一遍**，预算放大到 retry_budget，读得出就真用它。
        """
        regions = self._iter_region_fallbacks(self.REGION_TASK_COST, pad_x=12, pad_y=6)
        # ONNX 优先（2026-10-25）：高置信直接过，跳过模板阶梯 —— 那条阶梯的失败路径
        # 是 2.63s 的来源（六个回退区全落空）。跳过不会丢可读帧：花费双跑至今
        # 「模板独有 0」，模板从来没有救回过 ONNX 读不出的帧。
        if (self.cost_decider_mode == "on" and screen_image is not None
                and getattr(screen_image, "shape", None) is not None
                and self.textocr.available() is not False):
            onnx_cost, onnx_conf, onnx_text = self._cost_onnx_read(screen_image)
            if onnx_cost is not None and onnx_conf >= CONF_THRESHOLD:
                self._cost_direct += 1
                if self._cost_direct == 1 or self._cost_direct % 20 == 0:
                    self.log("📊 [花费判定] ONNX 高置信直过第 %d 次（本次 %r conf%.2f）"
                             % (self._cost_direct, onnx_cost, onnx_conf))
                return onnx_cost
        cost, tried, text, spent, cut = self._cost_ladder(regions, screen_image, budget)
        frame_used = screen_image
        if cost is None:
            good, note = self._frame_vote(screen_image)
            reason = "闸内未跑完 %d/%d 区 %.2fs" % (tried, len(regions), spent) if cut \
                else "全部候选落空 %d/%d 区 %.2fs" % (tried, len(regions), spent)
            self.log("⚠️ 读取花费失败，盲做（%s 末读到%r｜%s）" % (reason, text, note))
            if good is not None and good is not screen_image:
                # 本帧被判离群：共识帧是"屏幕已经停下"的那一张，值得再跑一遍（实测取它只花
                # 0.03s）。这一遍读得出就直接用 —— 比盲做后"验证失败 + 切下一任务"便宜。
                c2, tried2, text2, spent2, cut2 = self._cost_ladder(regions, good, retry_budget)
                if c2 is not None:
                    self.log("   -> 换共识帧后读出 %r（%.2fs 第 %d/%d 区）"
                             % (c2, spent2, tried2, len(regions)))
                    self._cost_rescued = getattr(self, '_cost_rescued', 0) + 1
                    cost, frame_used = c2, good
                else:
                    self.log("   -> 换共识帧仍读不出（%.2fs 跑到第 %d/%d 区%s 末读到%r）"
                             % (spent2, tried2, len(regions), "就被掐" if cut2 else "全落空", text2))
        shadow = self._ocr_shadow("花费", frame_used, self.REGION_TASK_COST,
                                  cost, self.ocr.parse_cost)
        # 模板与共识帧都空手时，低置信 ONNX 也比盲做便宜（盲做=白点一次+验证失败切任务）
        if (cost is None and self.cost_decider_mode == "on"
                and shadow is not None and shadow[0] is not None):
            self.log("🔬 [花费判定] 模板空手，用 onnx %r（文本%r conf%.2f）"
                     % (shadow[0], shadow[2], shadow[1]))
            cost = shadow[0]
        return cost

    def _cost_onnx_read(self, frame):
        """花费胶囊的 ONNX 单读：主区 +6px，与影子同一块 crop。"""
        x, y, w, h = self.REGION_TASK_COST
        pad = 6
        crop = frame[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
        if crop is None or not getattr(crop, "size", 0):
            return None, 0.0, ""
        text, conf = self.textocr.read(crop)
        val = self.ocr.parse_cost(text) if text else None
        return val, conf, text or ""

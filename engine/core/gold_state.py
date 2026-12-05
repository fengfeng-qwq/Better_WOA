# -*- coding: utf-8 -*-
"""gold_shop.json 的唯一存储类。桥持有单例（照 AirportStore），引擎经 bot.gold_store 用同一对象。"""
import json
import os

from core.gold_shop import PACKS, PERIOD_SEC


def _empty():
    return {"packs": {p: {"last_purchase": None, "next_due": None, "source": None}
                      for p in PACKS}}


class GoldStateStore(object):
    def __init__(self, path):
        self.path = path
        self.data = _empty()
        self.error = None

    def load(self):
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            packs = raw.get("packs") if isinstance(raw, dict) else None
            if not isinstance(packs, dict):
                raise ValueError("packs 不是对象")
            for p in PACKS:
                row = packs.get(p) or {}
                for k in ("last_purchase", "next_due"):
                    v = row.get(k)
                    self.data["packs"][p][k] = float(v) if isinstance(v, (int, float)) else None
                self.data["packs"][p]["source"] = row.get("source")
        except Exception as e:
            self.error = repr(e)
            self.data = _empty()

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp-%d" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)

    def record_purchase(self, pack, now):
        row = self.data["packs"][pack]
        row["last_purchase"] = float(now)
        row["next_due"] = float(now) + PERIOD_SEC[pack]
        row["source"] = "local"
        self.save()

    def set_next_due(self, pack, now, remaining, margin):
        row = self.data["packs"][pack]
        row["next_due"] = float(now) + float(remaining) + float(margin)
        row["source"] = "game"
        self.save()

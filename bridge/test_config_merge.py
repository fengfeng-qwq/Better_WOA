# -*- coding: utf-8 -*-
"""config.save 的合并语义：只动我改过的键，不替全世界保存。

这份 config.json 是三方共用的（Tk 前端、Flutter 前端、手改文件）。整份覆盖写等于
"用我内存里的快照替全世界保存" —— 实测踩过两次：一个 03:14 起的实例揣着
scanner=False 的旧快照，03:52 有人把文件改成 True 之后它某次保存又把 False 盖了回去，
于是 `modules.scanner` 为假、scan_and_process 直接短路且一行日志都不打，界面表现是
"点了启动但完全没动作"；同一个机制还把 thinking_mode 从 int 改回了字符串。

`category_selection` 是 {key: bool} 子映射，所以合并还要下沉一层：
Dart 侧按快照递归 diff，只把真正改过的子键放进 payload。
（`modules` 也是同构的子映射，但它已随配置页「模块」分组一起退役 —— 见
`case_retired_modules_key_is_dropped_on_load`。）

跑法：python bridge/test_config_merge.py（非零退出码 = 用例失败）
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "engine"))
os.environ["WOA_DATA_DIR"] = ""          # 先占位，每个用例换成自己的沙箱
import bridge  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


class sandbox(object):
    """一个 WOA_DATA_DIR 沙箱目录，退出即删。"""

    def __enter__(self):
        self.dir = tempfile.mkdtemp(prefix="woa_cfg_merge_")
        os.environ["WOA_DATA_DIR"] = self.dir
        return self

    def __exit__(self, *a):
        os.environ["WOA_DATA_DIR"] = ""
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, data):
        with open(bridge._config_path(1), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)

    def read(self):
        with open(bridge._config_path(1), encoding="utf-8") as f:
            return json.load(f)


def case_merge_touches_only_dirty_keys():
    with sandbox() as s:
        s.write({"a": 1, "b": 2, "c": 3})
        r = bridge.m_config_save({"instance": 1, "merge": True, "data": {"b": 20}})
        got = s.read()
        check(r.get("merged") is True and r.get("wrote") == ["b"],
              "merged/wrote 如实报告 %s" % (r,))
        check(got == {"a": 1, "b": 20, "c": 3}, "只有脏键被写入，其余不动 -> %s" % (got,))


def case_stale_instance_cannot_revert_others():
    """标题级用例：旧实例带着过时快照保存，不得把别人改的键盖回去。"""
    with sandbox() as s:
        s.write({"theme": "dark", "thinking_mode": 1})
        # 另一个写入方（Tk 或手改）动了盘
        disk = s.read()
        disk["thinking_mode"] = 2
        disk["new_key_from_tk"] = True
        s.write(disk)
        # 我们的实例仍揣着启动时的快照，用户此刻只改了 theme
        stale = {"theme": "light", "thinking_mode": 1}
        bridge.m_config_save({"instance": 1, "merge": True, "data": {"theme": "light"}})
        got = s.read()
        check(got["theme"] == "light", "我改过的 theme 写进去了")
        check(got["thinking_mode"] == 2,
              "别人改的 thinking_mode 没被过时快照盖回去 -> %r" % (got["thinking_mode"],))
        check(got.get("new_key_from_tk") is True,
              "别人新增的键不会因为我这次保存消失")


def case_nested_map_merges_one_level_down():
    """category_selection 这类子映射：payload 只带改过的子键，兄弟子键必须保住。"""
    with sandbox() as s:
        s.write({"category_selection": {"cargo": False, "fleet": True, "event": False}})
        # UI 递归 diff 后只下发真正勾动的那一个
        bridge.m_config_save({"instance": 1, "merge": True,
                              "data": {"category_selection": {"cargo": True}}})
        got = s.read()["category_selection"]
        check(got == {"cargo": True, "fleet": True, "event": False},
              "只改 cargo，fleet 仍是 True -> %s" % (got,))


def case_whole_map_payload_still_wins_for_its_keys():
    """合并是后写优先：payload 里点名的子键（含过时值）会覆盖盘上的。

    这条是在钉语义而不是在夸它 —— 所以 Dart 侧绝不能整份下发快照，必须递归 diff。
    """
    with sandbox() as s:
        s.write({"category_selection": {"fleet": True}})
        bridge.m_config_save({"instance": 1, "merge": True,
                              "data": {"category_selection": {"fleet": False}}})
        check(s.read()["category_selection"]["fleet"] is False,
              "payload 点名的子键按后写优先覆盖")


def case_merge_creates_missing_file():
    with sandbox() as s:
        r = bridge.m_config_save({"instance": 1, "merge": True, "data": {"x": 1}})
        check(s.read() == {"x": 1} and r.get("merged") is True,
              "文件不存在时合并退化成按 payload 建文件")


def case_merge_never_shrinks():
    with sandbox() as s:
        s.write({("k%d" % i): i for i in range(40)})
        r = bridge.m_config_save({"instance": 1, "merge": True, "data": {"only": 1}})
        check("error" not in r and len(s.read()) == 41,
              "合并写 1 个键不会触发 SHRINK_GUARD，也不减键 -> %s" % (r,))


def case_overwrite_path_still_guarded():
    """不带 merge 的整份覆盖语义必须原样保住（漏了 config.load 就抹掉全部设置）。"""
    with sandbox() as s:
        s.write({("k%d" % i): i for i in range(20)})
        r = bridge.m_config_save({"instance": 1, "data": {"a": 1}})
        check(r.get("code") == "SHRINK_GUARD", "整份覆盖写小 → 仍被拒 -> %s" % (r,))
        check(len(s.read()) == 20, "被拒时盘上内容一字未动")
        r2 = bridge.m_config_save({"instance": 1, "data": {"a": 1}, "allow_shrink": True})
        check("error" not in r2 and s.read() == {"a": 1},
              "带 allow_shrink 时确实整份重写")


def case_corrupt_file_degrades_to_payload_only():
    with sandbox() as s:
        with open(bridge._config_path(1), "w", encoding="utf-8") as f:
            f.write("{ not json")
        bridge.m_config_save({"instance": 1, "merge": True, "data": {"a": 1}})
        check(s.read() == {"a": 1}, "盘上文件坏了就重写一份合法的，不死在这里")


def case_retired_modules_key_is_dropped_on_load():
    """退役键 modules：config.load 时清掉，别的键一个都不许动。"""
    with sandbox() as s:
        s.write({"modules": {"scanner": False}, "auto_delay_enabled": False,
                 "category_selection": {"cargo": True}, "thinking_mode": 2})
        r = bridge.m_config_load({"instance": 1})
        got = s.read()
        check("modules" not in got, "盘上的 modules 被清掉了 -> %s" % (sorted(got),))
        check(got == {"auto_delay_enabled": False,
                      "category_selection": {"cargo": True}, "thinking_mode": 2},
              "其余键一字未动（连同构的子映射 category_selection）-> %s" % (got,))
        check("modules" not in (r.get("data") or {}),
              "回给前端的 data 里也不再有 modules")
        check(not [f for f in os.listdir(s.dir) if ".tmp-" in f],
              "原子写不留 tmp 残骸")


def case_retired_modules_drop_is_idempotent():
    """第二次 load 时键已不在，是 no-op —— 不能因为"没什么可删"就把文件重写一遍。"""
    with sandbox() as s:
        s.write({"auto_delay_enabled": False})
        bridge.m_config_load({"instance": 1})
        before = open(bridge._config_path(1), "rb").read()
        r = bridge.m_config_load({"instance": 1})
        after = open(bridge._config_path(1), "rb").read()
        check(before == after, "没有退役键时盘上逐字节不变")
        check(r.get("exists") is True and not r.get("error"),
              "幂等的那一趟照常回包 -> %s" % (r,))


def case_retired_modules_drop_survives_missing_and_corrupt_file():
    """没有文件 / 文件坏了都不能因为这条迁移而炸 —— config.load 本来的兜底语义要留住。"""
    with sandbox() as s:
        r = bridge.m_config_load({"instance": 1})
        check(r.get("exists") is False and r.get("data") == {},
              "文件不存在时照旧回 exists=False -> %s" % (r,))
        with open(bridge._config_path(1), "w", encoding="utf-8") as f:
            f.write("{ not json")
        r2 = bridge.m_config_load({"instance": 1})
        check(r2.get("error") and r2.get("data") == {},
              "文件坏了照旧退化成空 dict + error，不在这里炸 -> %s" % (r2,))


def case_retired_modules_drop_needs_positive_baseline():
    """反向门：上面几条在"modules 本来就不在"时也会绿，所以这条要证明闸有牙。

    喂一个真有 modules 的文件，删不掉就必须报出来 —— 否则上面三条只是空转。
    """
    with sandbox() as s:
        s.write({"modules": {"scanner": False}})
        bridge.m_config_load({"instance": 1})
        check("modules" not in s.read(),
              "反向门：真有 modules 时必须被删掉（这条不过，上面几条就是空转）")


def main():
    for fn in (case_merge_touches_only_dirty_keys,
               case_stale_instance_cannot_revert_others,
               case_nested_map_merges_one_level_down,
               case_whole_map_payload_still_wins_for_its_keys,
               case_merge_creates_missing_file,
               case_merge_never_shrinks,
               case_overwrite_path_still_guarded,
               case_corrupt_file_degrades_to_payload_only,
               case_retired_modules_key_is_dropped_on_load,
               case_retired_modules_drop_is_idempotent,
               case_retired_modules_drop_survives_missing_and_corrupt_file,
               case_retired_modules_drop_needs_positive_baseline):
        print("--- %s" % fn.__name__)
        fn()
    print("failed=%d" % len(fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

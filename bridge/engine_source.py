# -*- coding: utf-8 -*-
"""源码闸共用的引擎代码读取器。

为什么要有这一份：`engine/main_adb.py` 在 2026-11-14 起按 mixin 拆到 `engine/mixins/`，
只读 `main_adb.py` 的守卫会「读不到 = 没违规」而假绿。这里把「引擎代码」这个口径
集中成一处，各闸按方法名定位，不再依赖代码住在哪个文件、也不依赖文件里的先后顺序。

用法（测试里）：
    import engine_source as ES
    ES.method_source("_do_main_loop")   # 该方法所在文件的 def 块原文（含装饰器与注释）
    ES.trees()                          # [(路径, ast, 源码)]，逐文件解析
    ES.woa_bot_method_names()           # WoaBot 及其全部 mixin 的方法名并集
"""
import ast
import io
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(ROOT, "engine")
MIXINS = os.path.join(ENGINE, "mixins")


def files():
    """引擎侧参与源码闸的文件：门面 main_adb.py + 全部 mixin（按名字定序）。"""
    out = [os.path.join(ENGINE, "main_adb.py")]
    if os.path.isdir(MIXINS):
        out += [os.path.join(MIXINS, f) for f in sorted(os.listdir(MIXINS))
                if f.endswith(".py") and not f.startswith("__")]
    return [f for f in out if os.path.isfile(f)]


def read(path):
    return io.open(path, encoding="utf-8").read()


def trees():
    out = []
    for p in files():
        src = read(p)
        out.append((p, ast.parse(src), src))
    return out


def _defs():
    """[(方法名, 文件, 源码, 起始行, 结束行, 所属类名)]，含类体里的 def。"""
    out = []
    for p, tree, src in trees():
        lines = src.split("\n")
        for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
            for m in cls.body:
                if isinstance(m, ast.FunctionDef):
                    st = min([d.lineno for d in m.decorator_list] or [m.lineno])
                    # 紧贴其上的注释块一起算（源码闸常认注释里的标记）
                    while st > 1 and lines[st - 2].strip().startswith("#"):
                        st -= 1
                    out.append((m.name, p, src, st, m.end_lineno, cls.name))
    return out


def locate(name):
    for nm, path, src, st, en, cls in _defs():
        if nm == name:
            return path, cls, "\n".join(src.split("\n")[st - 1:en])
    return None


def method_source(name):
    """方法原文；找不到就抛，省得源码闸拿着空串当通过。"""
    hit = locate(name)
    if hit is None:
        raise AssertionError("引擎代码里找不到方法 %s（查过 %s）" % (name, files()))
    return hit[2]


def method_file(name):
    hit = locate(name)
    if hit is None:
        raise AssertionError("引擎代码里找不到方法 %s" % name)
    return os.path.relpath(hit[0], ROOT).replace("\\", "/")


def method_ast(name):
    """(路径, ast.FunctionDef, 该文件源码)。

    用 inspect.getsource(WoaBot) 取类源码的老写法在 mixin 拆分后只能看到门面那一小段，
    按方法名扫日志字面量/调用顺序的闸会静默变空集 —— 那是假绿，所以闸要走这里。
    """
    for p, tree, src in trees():
        for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
            for m in cls.body:
                if isinstance(m, ast.FunctionDef) and m.name == name:
                    return p, m, src
    raise AssertionError("引擎代码里找不到方法 %s（查过 %s）" % (name, files()))


def woa_bot_method_names():
    """WoaBot 与它全部 mixin 基类的方法名并集（等价于拆前的类体 def 集合）。"""
    return {nm for nm, path, src, st, en, cls in _defs()}

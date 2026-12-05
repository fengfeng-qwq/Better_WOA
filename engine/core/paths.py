# -*- coding: utf-8 -*-
"""仓库外那几个"机器相关目录"的唯一入口。

公开仓库里不该出现某个人的绝对路径，但引擎确实要读模型、样本和临时目录。这里定一条
约定：**它们都放在仓库的上一级**（仓库是 `…/Better_WOA/Better_WOA` 时，旁边就是
`models/`、`woa_samples/`、`tmp/`）。换台机器照这个摆就行；摆法不同就用环境变量顶掉：

    WOA_OCR_MODEL_DIR  OCR 模型目录（优先，历史名字，别删）
    WOA_MODEL_DIR      同上，备用名
    WOA_SAMPLE_DIR     样本目录（弱标签/裁片都在这里，含账号信息，绝不进 git）
    WOA_TMP_DIR        临时目录

为什么不在每个文件里各写一段 `os.path.dirname(...)`：这些路径是本仓库里**最容易
随目录结构漂移**的东西，四处各算一遍的结果就是"改了一处、另一处还指着旧地方"。
"""
import os
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
#: git 仓库根（…/Better_WOA/Better_WOA）
REPO_ROOT = os.path.dirname(os.path.dirname(_HERE))
#: 工作区根 = 仓库的上一级（放着 models / woa_samples / tmp）
WORKSPACE_ROOT = os.path.dirname(REPO_ROOT)


def _env(*names):
    for n in names:
        v = (os.environ.get(n) or "").strip()
        if v:
            return v
    return None


def models_dir():
    """PaddleOCR ONNX 模型目录。缺失时 TextOcr 会进不可用态，调用方降级（不抛）。"""
    return _env("WOA_OCR_MODEL_DIR", "WOA_MODEL_DIR") or os.path.join(
        WORKSPACE_ROOT, "models", "ppocrv4_onnx")


def samples_dir():
    """样本根目录（manifest.jsonl + 按日期的裁片）。"""
    return _env("WOA_SAMPLE_DIR") or os.path.join(WORKSPACE_ROOT, "woa_samples")


def tmp_dir():
    """临时目录。约定的那个不存在时退回系统临时目录，好让别人的机器也能直接跑测试。"""
    v = _env("WOA_TMP_DIR")
    if v:
        return v
    p = os.path.join(WORKSPACE_ROOT, "tmp")
    return p if os.path.isdir(p) else tempfile.gettempdir()


def workspace_path(*parts):
    """工作区根下的某个东西（例如 workspace_path("tmp", "airport_probe")）。"""
    return os.path.join(WORKSPACE_ROOT, *parts)

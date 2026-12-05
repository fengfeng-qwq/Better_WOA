"""反证旧写法那段用的 git —— 不许把某一台机器上的 git 路径当成前提。

这里红过两次（run 114392335956），两个独立原因：

1. 四个用例把 `D:\\Git\\cmd\\git.exe` 抄死在参数列表里 —— 那只是这台开发机上「能推 GitHub
   的那个 git」，容器里没有，于是 `FileNotFoundError: [WinError 2]`。
2. 另外三个写了 `... if os.path.exists(...) else "git"`，兜底确实生效了，但
   `actions/checkout@v4` 默认 `fetch-depth: 1`，旧提交根本不在本地对象库里，
   `git show 24a706a:engine/main_adb.py` 直接退出码 128。

所以这条只管第 1 点（找得到 git，且报错说人话）；第 2 点在 `.github/workflows/ci.yml`
里用 `fetch-depth: 0` 治。两件事缺一个，这七个用例还是会在 CI 上红。
"""
import os
import shutil

# 这台机器上实测「能推 GitHub 的那一个」优先，其次是官方安装的默认位置
CANDIDATES = (r"D:\Git\cmd\git.exe", r"C:\Program Files\Git\bin\git.exe")


def git_exe():
    """按 `WOA_GIT` → PATH → 已知安装位置 的顺序找一个存在的 git.exe。"""
    for c in [os.environ.get("WOA_GIT", ""), shutil.which("git") or ""] + list(CANDIDATES):
        if c and os.path.exists(c):
            return c
    raise RuntimeError(
        "没找到可用的 git：装一个，或把环境变量 WOA_GIT 指到 git.exe。"
        "反证旧写法的那几段要拿它读旧提交。")

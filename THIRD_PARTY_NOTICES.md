# 第三方引用与署名清单（Third-Party Notices）

> 本文件集中记录本仓库引用、复制或仅只读参照的外部项目。
> 五节正文已填（2026-11-08）。定位拿不到的地方都写明拿不到的原因：第 2 节的二创仓库已闭源、
> 导入锚点只能定到提交区间；第 4 节的 BetterGI 仓库地址与 commit 本会话未核实。
> 第 6 节是运行时依赖（2026-12-05 新增）。
> README 的「许可」段不重复这些内容，只指向本文件。

## 1. FlClash（GPL-3.0）— 复制代码

- 上游仓库：https://github.com/chen08209/FlClash
- 参照版本 / commit：tag `v0.8.93`（commit `45015f856b44cb52cca755c04c885d73c45ae6b9`）
- 许可证：GPL-3.0-only（上游 `LICENSE`，35,149 B）
- 复制/改写的文件（本仓库路径 → 上游源文件）：
  - `app/lib/flclash_widgets.dart` → `lib/widgets/card.dart`（`Info` / `InfoHeader` /
    `CommonCard` 的 plain 分支 / `SelectIcon`）
  - `app/lib/flclash_widgets.dart` → `lib/widgets/color_scheme_box.dart`（`ColorSchemeBox`）
  - `app/lib/flclash_widgets.dart` → `lib/widgets/disabled_mask.dart`（`DisabledMask`，
    灰度矩阵数值原样）
  - `app/lib/flclash_widgets.dart` → `lib/widgets/activate_box.dart`（`ActivateBox`）
  - `app/lib/flclash_widgets.dart` → `lib/widgets/list.dart`（`ListItem.switchItem` 的单行版式，
    本仓库 `settings_theme.dart` 的 `_FlSwitchRow`）
  - `app/lib/flclash_widgets.dart` → `lib/widgets/grid.dart`（`Grid`/`GridItem` 的
    "上满下二"三格布局，本仓库用 `Column`+`Row` 的 stretch 达到同一分格）
  - `app/lib/settings_theme.dart` → `lib/views/theme.dart`（`ThemeView` 与
    `_ThemeModeItem` / `_PrimaryColorItem` / `_PrueBlackItem` / `_TextScaleFactorItem` /
    `_PaletteDialog` 的版式与交互）
  - `app/lib/settings_theme.dart` → `lib/common/constant.dart`（`minTextScale = 0.8`、
    `maxTextScale = 1.4`）
  - `app/lib/flclash_palette.dart` → `lib/widgets/palette.dart`（`Palette`、四个 painter 与
    `_Computer` 直接复制为本仓库 `FlPalette`）
- 做了哪些改动：
  - 状态与存储：上游用 riverpod + `globalState`；本仓库改成 `AppModel` 的 config 键
    （`theme_mode` / `ui_seed` / `ui_custom_seeds` / `ui_scheme_variant` /
    `ui_pure_black` / `ui_text_scale_enabled` / `ui_text_scale`），引擎不读这些键。
  - 文案：上游 `Intl.message('${name}Scheme')`；本仓库保留「名字+主题」构词，
    变体名换成中文（内容/保真/果盘/单色/中性/彩虹/色调点/鲜艳）。
  - 尺寸：上游用 `.ap`/`.mAp` 自适应缩放；本仓库固定 16/8 内边距与 56/96 的格宽。
  - `ColorSchemeBox`：上游用 `PrimaryColorBox` 现算 ColorScheme，本仓库由调用方传入；
    外框从 `CommonCard`（内部 OutlinedButton，`widthFactor: 1` 会把孩子算成 0 宽）
    改为 `ShapeDecoration` + `InkWell`，形状与描边取色规则不变。
  - 超椭圆绘制：上游用 `ClipRSuperellipse`（该控件不在我抓到的 `card.dart`/`grid.dart`/
    `color_scheme_box.dart` 里定义，来自其依赖或其他目录，本会话未定位到源文件）；
    本仓库 Flutter 3.47.6 没有同名控件，改用 `RoundedSuperellipseBorder.getOuterPath`
    与三个矩形路径求交后 `drawPath`，形状一致并避免 `ClipPath` 的小尺寸边缘台阶。
  - `Color.opacity` 在上游是他们自己的 `.opacity80` 等扩展；本仓库补两个同名扩展。
  - 取色器：上游 `Palette` 改名为 `FlPalette` 并增加 `size` 参数；纵向/横向手势合并为
    `pan` 并补 `onTapDown`，支持直接点按与任意方向拖动；色相环、饱和度/明度方块、
    手柄和坐标计算保持上游实现。
  - 开关行：上游 `ListItem.switchItem`；本仓库改成整行可点的 `InkWell` + `Switch`。
  - 弹层：上游 `OptionsDialog` / `CommonDialog` / `showMessage`；本仓库用
    `SimpleDialog` + `RadioListTile`、`AlertDialog` 达到同样交互。
- 说明：本仓库整体继续按 GPL-3.0 发布（见 `LICENSE`）。代码内每个复制块顶部都写了
  来源文件与改动，与本节条目一一对应。

## 2. WOA AutoBot 上游链（GPL-3.0）— 引擎层来源

- 来源链（本会话从只读参照仓库的 README 第 10-11 行现读，不是推测）：
  1. 原始项目：https://github.com/nj-yzf/WOA_AutoBot （鸣谢创作者）
  2. 二创项目：https://github.com/hjtr7mymht-dot/WOA_AutoBot —— 本仓库代码复制的是它
     **更改许可协议之前的 GPL v3 历史版本**。**该仓库现已闭源，那个 GPL v3 基线已不可获取**，
     因此本节无法给出对它的 commit 级定位，能核查的公开锚点只剩第 3 项。
  3. 继续维护的公开副本：https://github.com/fengfeng-qwq/WOA-AutoBot-GPL3-base
     （复制上述 GPL v3 历史版本后继续按 GPL v3 维护；本仓库 `engine/` 即由此导入）
- 许可证：GPL-3.0（参照检出内 `LICENSE` 头两行实读为
  "GNU GENERAL PUBLIC LICENSE / Version 3, 29 June 2007"；其 README 第 236 行
  记 Copyright (C) 2026 hjtr7mymht-dot（二创修改，源自其 GPL v3 历史版本））
- 导入锚点（本会话实测，附不可唯一确定的原因）：
  - 本仓库首次引入 `engine/` 的提交：`5840429`（"Flutter 前端可行性验证：引擎零源码改动 +
    stdio JSON-RPC 桥"）。
  - 该提交里 `engine/main_adb.py` 与 `engine/adb_controller.py` 的 blob
    （`bd762c49c89b793b6863180d7768c2e0e0933b21` 等）在上游历史里**命中 41 个提交**，
    时间跨度 `0f7aca8`（2026-09-30 20:29）→ `a8e0da8`（2026-10-31 20:19）；
    `engine/simple_ocr.py` 命中 119 个提交（几乎整史，无区分力）。
    **所以导入时点只能定到这个区间，不能定到单个 commit** —— 这是证据边界，不是遗漏。
- 关于桌面那份只读参照检出（重要更正）：
  本机桌面上那份 `WOA_AutoBot-<目录名>` 只读参照检出（完整路径含个人账号名，**不进本文件**）
  是 **`WOA-AutoBot-GPL3-base` 的开发检出**（`git remote -v` 现读指向该仓库；120 个提交，
  HEAD `a8e0da8`），上面已经叠了大量我方 Tk 侧修改，**它不是干净的上游基线**；
  目录名里那段短号**与参照版本无关**（用户 2026-11-08 明确），故本文件不把它当版本线索。
- 我方改动规模（自证用，本会话实跑）：
  - `git log --oneline -- engine | wc -l` = **83 个提交**动过 `engine/`；
  - `git diff --shortstat 5840429..HEAD -- engine` = **150 文件变更，+3544 / −708**。
  - 因此 README 第 11 行"`engine/` 逐字节复制、一行未改"**已与事实不符**；本文件按实测写，
    README 那句按用户指示原样保留未动。
- 另附一组比对（对象是上面那个开发检出的工作树，**只说明与 Tk 开发树差多少，不能当上游基线差异**）：
  `diff -rq` 排除 `__pycache__`/`adb_tools`/`nemu_ipc_debug`/`woa_stats.csv` 后：
  - **9 个文件内容不同**：`adb_controller.py`、`emulator_discovery.py`、`main_adb.py`、
    `nemu_ipc.py`、`simple_ocr.py`、`core/__init__.py`、`core/constants.py`、`core/debug.py`、
    `core/platform.py`；
  - **11 项只在我方存在**：`core/` 下 9 个自研模块 `airport_id.py`、`framevote.py`、`paths.py`、
    `sampler.py`、`schedule.py`、`slotfamily.py`、`stability.py`、`staff_decider.py`、`textocr.py`，
    加 `icon/assign_route.png`、`icon/change_airport_v2.png` 两枚自研图标；
    这 9 个模块在参照检出的 HEAD `a8e0da8` 里都不存在（`git cat-file -e` 逐个验过），
    即**它们是本仓库自己写的引擎侧代码** —— README 第 12 行"`bridge.py` 是唯一新增的引擎侧代码"
    同样与事实不符；
  - 29 项只在参照侧存在（`gui_launcher.py`、`README.md`、`LICENSE`、`WOA_AutoBot.spec`、`.github/` 等）。
  原始输出留在工作区 `tmp/engine_vs_base.txt`（不进 git）。
- 版权归属：上游各层作者（nj-yzf 原创、hjtr7mymht-dot 二创）；本仓库改动部分见 `LICENSE` 与 git 历史。
- 说明：本仓库整体继续按 GPL-3.0 发布，与该来源链的许可兼容。逐处改动的作者与理由都在 git 历史里。

## 3. PP-OCRv4 ONNX 模型（Apache-2.0）

- 来源：Hugging Face `webnn/PP-OCRv4-ONNX`，取用地址形如
  `https://huggingface.co/webnn/PP-OCRv4-ONNX/resolve/main/<文件名>`
  （CI 里就是这么下的，见 `.github/workflows/build-verify-package.yml` 第 89 行）
- 许可证：Apache-2.0
- 落点路径：`E:\Better_WOA\models\ppocrv4_onnx\`（工作区根，**不进 git**；
  仓库内没有 `models/` 目录，按约定另取。运行时用 `WOA_MODEL_DIR` 指过去）
- 本会话实测的文件与 sha256 前缀：
  - `ch_PP-OCRv4_rec.onnx` 10,822,323 B → `06b3e6af6c59a1ba…`
    （与 CI 表里的全值 `06b3e6af6c59a1ba5d53790ed8c2e4b2de389870b6cf5a97f349f3412cb269c0` 一致）
  - `ch_PP-OCR_keys_v1.txt` 26,249 B → `28b2362ad4ab2dc3…`
    （与 CI 全值 `28b2362ad4ab2dc38769aa72feb535e3a9ddb3fd2a7585a05920e6393b1dc7f7` 一致）
  - `ch_PP-OCRv4_det.onnx` 4,745,517 B → `30a86f5731181461…`（本地留存；
    按 CI 注释**不进验证包**，因为 `TextOcr.missing()` 只查 rec + keys）
- 说明：CI 打包时逐文件校 sha256，上游换文件就当场失败，不会静默发出一份不一样的模型。

## 4. BetterGenshinImpact（GPL-3.0）— 只读参照，未复制代码

- 上游仓库：https://github.com/babalae/better-genshin-impact
  （本会话经 GitHub 代码搜索确认：命中仓库 `babalae/better-genshin-impact`，
  仓库 id 683560668，路径与规格文档记录的一致）
- 许可证：GPL-3.0（该仓库 `LICENSE` 现读头两行为
  "GNU GENERAL PUBLIC LICENSE / Version 3, 29 June 2007"）
- 参照的具体文件与版本：`BetterGenshinImpact/Core/Recognition/OpenCv/TemplateMatchStabilityDetector.cs`
  —— 该文件在上游历史上**只有一个提交** `62481baba9caa613f27f0b0e3a2ba6f10adde2aa`
  （2026-01-25 18:58 UTC，"地图遮罩功能…(#2655)"），因此我们参照到的内容可钉到该 commit。
  注：参照发生时（2026-10 写规格）没有记录 commit 号，这条定位是本会话回查补上的。
- 参照的参数（记录在 `specs/bgi_porting_spec.md` §3 阶段 A，第 66-68 行）：
  降采样到 **320×180（Area 插值）** → 与上一帧算归一化相关 → `similarity ≥ 0.98`
  **连续 2 次比较**才算稳定；`previousFrame` 只在计数归零或达标时替换。
- 结论：仅参照语义与结构，代码按本仓库技术栈自行实现，落点
  `engine/core/stability.py`（其头注释第 4 行写明"借鉴 BetterGI 的
  TemplateMatchStabilityDetector（GPL-3，只读语义、按我们自己的栈重写）"）。
- 边界证据（本会话实跑）：
  - `git ls-files '*.cs' | wc -l` = **0** —— 仓库里没有任何 C# 源文件；
  - `git grep -Il "TemplateMatchStabilityDetector"` 只命中 2 个受版本管理的文件
    （`engine/core/stability.py`、`engine/main_adb.py`），都是我们自己的 Python 注释；
  - 因此不存在"复制了 BetterGI 代码"的可能，但**这条参照的许可定性靠的是"没抄"而不是"兼容"**。
- 说明：BetterGI 当初选择只读参照是**架构取舍**（另一套技术栈、另一套架构），不是许可限制；
  规矩本身见工作区根 `AGENTS.md` §3 与 `specs/bgi_porting_spec.md` 第 10 条。

## 5. Inno Setup 简体中文语言包（MIT）

- 上游仓库：https://github.com/kira-96/Inno-Setup-Chinese-Simplified-Translation
- 参照版本 / commit：`1ff90acc4ed4aee82b1cda43253243deee3daed4`
- 许可证：MIT（完整文本见 `packaging/ChineseSimplified.LICENSE`）
- 复制/改写的文件：
  - `packaging/ChineseSimplified.isl` → 上游 `ChineseSimplified.isl`
- 做了哪些改动：
  - 随仓库分发，避免 CI runner 未安装社区语言包时编译失败。
  - 移除上游头部及 `TranslatorNote` 中的个人联系方式；翻译正文不变。
  - 去掉注释与空行，将文件控制在 20 KB 提交闸以内。
  - 头部补充上游 commit、许可证与本仓库改动说明。
- 说明：MIT 许可允许复制和修改；保留完整许可证与版权声明。

## 6. url_launcher（BSD-3-Clause）— 运行时依赖，未复制代码

- 来源：pub.dev `url_launcher` 6.3.3（`pubspec.lock` 锁定）；Windows 侧实现是
  `url_launcher_windows` 3.1.7。仓库：https://github.com/flutter/packages
- 许可证：BSD-3-Clause（`Copyright 2013 The Flutter Authors`，本会话实读其 `LICENSE`）
- 用途：关于页的外链 —— 把仓库、Issue、第三方清单与 Releases 页面交给系统浏览器打开。
  2026-12-05 引入，是本仓库第一个 pub 运行时依赖（此前只有 `window_manager`、
  `cupertino_icons` 与已移除的 `flutter_markdown`）。
- 改动：无。本仓库不复制也不修改其代码。
- 说明：本仓库整体按 GPL-3.0 发布；BSD-3-Clause 与之兼容，且分发时保留其许可文本
  （随 pub 缓存与构建产物一并分发，本仓库不另行摘录）。


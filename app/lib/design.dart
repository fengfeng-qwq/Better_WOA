import 'package:flutter/material.dart';
import 'copy.dart';

/// 字体：按谷歌 Material Design 规范 —— 拉丁用 Roboto，简体中文配套官方推荐
/// Noto Sans SC。必须显式写出回退链：这台机器同时装了 Noto Sans JP / Yu Gothic /
/// MS Gothic，共用汉字在没有语言提示时会被 DirectWrite 挑成日文字形（直 骨 海 门
/// 关 会 这些字中日写法不同），这就是"部分字不像简体"的成因。
const uiFont = 'Roboto';
const cjkFallback = <String>['Noto Sans SC', 'Microsoft YaHei UI', 'Microsoft YaHei'];

/// 等宽族：日志、代码、配置值都用它
const monoFont = 'Consolas';
const monoFallback = <String>['Noto Sans SC', 'Microsoft YaHei UI', 'Microsoft YaHei', 'Consolas'];

/// 日志/代码用等宽，但 Consolas 没有中文字形，必须挂同一套 CJK 回退，
/// 否则一行里拉丁是 Consolas、汉字各自回退，看着就是各页面字体不一致。
/// 字号取 bodySmall 那一档（12/16），不另立尺寸。
const logStyle = TextStyle(fontFamily: monoFont, fontFamilyFallback: monoFallback,
    fontSize: 12, height: 16 / 12, letterSpacing: 0.2);

/// 设置页内部的层级切换动画：与侧栏换页同一套手感（240ms、easeOutCubic、
/// 淡入 + 2% 横向位移），只是位移方向跟着层级走 —— 进子页从右侧滑入，
/// 回上级从左侧滑入。
///
/// `depth` 是目标内容的层级（设置主页 0 / 设置子页 1 / 署名子页 2）；
/// `fromDepth` 是上一帧的层级。方向由两者深浅决定，不靠"是不是点了返回"。
///
/// 页头（返回按钮 + 标题）不包在这里：标题文字跟着晃会显得整页在抖。
Widget depthSwitcher({required int fromDepth, required int depth, required Widget child}) {
  final begin = depth >= fromDepth ? const Offset(.02, 0) : const Offset(-.02, 0);
  return AnimatedSwitcher(
    duration: const Duration(milliseconds: 240),
    switchInCurve: Curves.easeOutCubic,
    transitionBuilder: (c, a) => FadeTransition(
      opacity: a,
      child: SlideTransition(
        position: Tween<Offset>(begin: begin, end: Offset.zero)
            .animate(CurvedAnimation(parent: a, curve: Curves.easeOutCubic)),
        child: c),
    ),
    child: child,
  );
}

/// Material Design 3 官方字阶（type scale）。数值逐档对齐规范：
/// 字号/行高来自 m3.material.io/typography 的 pt/line-height 表，字距用规范值，
/// 字重只有两种 —— 400(Regular) 与 500(Medium)。规范里不存在 w600/bold，
/// 需要强调就换更高一档或 500 的那几档（titleMedium/titleSmall/label*）。
/// 这里显式写出来是为了把 fontFamily / fallback 一次性挂到每一档上。
TextStyle tx(BuildContext context, TextStyle? Function(TextTheme) pick,
        {Color? color, bool mono = false}) =>
    (pick(Theme.of(context).textTheme) ?? const TextStyle()).copyWith(
        color: color,
        fontFamily: mono ? monoFont : null,
        fontFamilyFallback: mono ? monoFallback : null);

TextTheme mdTextTheme(ColorScheme cs) {
  TextStyle s(double size, int weight, double height, double spacing) => TextStyle(
      fontSize: size,
      fontWeight: weight == 500 ? FontWeight.w500 : FontWeight.w400,
      height: height,
      letterSpacing: spacing,
      color: cs.onSurface,
      fontFamily: uiFont,
      fontFamilyFallback: cjkFallback);
  return TextTheme(
    displayLarge: s(57, 400, 64 / 57, -0.25),
    displayMedium: s(45, 400, 52 / 45, 0),
    displaySmall: s(36, 400, 44 / 36, 0),
    headlineLarge: s(32, 400, 40 / 32, 0),
    headlineMedium: s(28, 400, 36 / 28, 0),
    headlineSmall: s(24, 400, 32 / 24, 0),
    titleLarge: s(22, 400, 28 / 22, 0),
    titleMedium: s(16, 500, 24 / 16, 0.2),
    titleSmall: s(14, 500, 20 / 14, 0.1),
    bodyLarge: s(16, 400, 24 / 16, 0.5),
    bodyMedium: s(14, 400, 20 / 14, 0.2),
    bodySmall: s(12, 400, 16 / 12, 0.2),
    labelLarge: s(14, 500, 20 / 14, 0.1),
    labelMedium: s(12, 500, 16 / 12, 0.1),
    labelSmall: s(11, 500, 16 / 11, 0.5),
  );
}

/// 五套 fromSeed 配色。第一套对齐现 Tk 版 ui/theme.py 的 SEED。
const seedPalette = <String, int>{
  '靛蓝（现版基准）': 0xFF3F51B5,
  '青绿': 0xFF00897B,
  '琥珀': 0xFFFF8F00,
  '玫红': 0xFFD81B60,
  '石板灰': 0xFF546E7A,
};

/// config.json 里 `ui_seed` 存的是 '0xFF00897B' 这种字符串（与 Tk 版一致），
/// 界面上用的是名字。两边来回转只走这两个函数，别再各处手写大小写转换 ——
/// 之前 toRadixString(16).toUpperCase().replaceFirst('0X','0x') 那串散在两处。
String seedToStored(int argb) => '0x${argb.toRadixString(16).toUpperCase()}';

String? seedNameFor(Object? stored) {
  final s = '${stored ?? ''}'.trim();
  if (s.isEmpty) return null;
  for (final e in seedPalette.entries) {
    if (seedToStored(e.value).toLowerCase() == s.toLowerCase()) return e.key;
  }
  return null;
}

ThemeData buildTheme(String seedName, Brightness brightness,
    {Color? seedOverride, String variant = 'tonalSpot', bool pureBlack = false}) {
  DynamicSchemeVariant v;
  try {
    v = DynamicSchemeVariant.values.byName(variant);
  } on ArgumentError {
    v = DynamicSchemeVariant.tonalSpot;
  }
  var scheme = ColorScheme.fromSeed(
    seedColor: seedOverride ?? Color(seedPalette[seedName] ?? 0xFF3F51B5),
    brightness: brightness,
    dynamicSchemeVariant: v,
  );
  // 纯黑只作用于深色（与 FlClash 同口径：只把 surface 压黑，其余派生色不动）
  if (pureBlack && brightness == Brightness.dark) {
    scheme = scheme.copyWith(surface: Colors.black);
  }
  // 既有设计规矩：带文字的按钮留圆角矩形，只有图标钮 / 开关 / chip / 指示条用全圆。
  // M3 默认把按钮画成胶囊，这里显式改回来。
  final rect = WidgetStatePropertyAll<OutlinedBorder>(
      RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)));
  return ThemeData(
    colorScheme: scheme,
    useMaterial3: true,
    // 全局字体：所有页面共用，避免各页各自回退
    fontFamily: uiFont,
    fontFamilyFallback: cjkFallback,
    textTheme: mdTextTheme(scheme),
    filledButtonTheme: FilledButtonThemeData(style: ButtonStyle(shape: rect)),
    outlinedButtonTheme: OutlinedButtonThemeData(style: ButtonStyle(shape: rect)),
    textButtonTheme: TextButtonThemeData(style: ButtonStyle(shape: rect)),
    // 滑条走 M3 2024（year2023: false）那一套，并且**刻意不覆写任何几何**：
    // 原来这里写死 trackHeight: 5 + 半径 14 的圆形 overlay，那是 2023 版的形状语言。
    // 2024 的把手是 4dp 宽 × 44dp 高竖条、轨道 16dp、断口 6dp，
    // 圆形 overlay 罩不住竖条把手，两套混用会同时对不上两边的规范。
    sliderTheme: SliderThemeData(year2023: false),
    dividerTheme: DividerThemeData(space: 1, thickness: 1, color: scheme.outlineVariant),
    // 阴影必须跟着圆角走：M3 的 chip / card 默认 elevation 会在圆角之外投出
    // 一个矩形投影，看起来就是"阴影和选项框对不上"。全部压成 0，层次改由边框
    // 与容器色表达（这套 UI 本来就是描边风格）。
    chipTheme: ChipThemeData(
      // MD3：chip 的圆角是 small（8dp），不是胶囊也不是 9 这种中间值。
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
      side: BorderSide(color: scheme.outlineVariant),
      backgroundColor: scheme.surface,
      selectedColor: scheme.secondaryContainer,
      shadowColor: Colors.transparent,
      selectedShadowColor: Colors.transparent,
      elevation: 0,
      pressElevation: 0,
      // M3 规范里 chip 的文字取 labelLarge（14/500），不另立 12px
      labelStyle: mdTextTheme(scheme).labelLarge,
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.resolveWith((s) =>
          s.contains(WidgetState.selected) ? scheme.onPrimaryContainer : scheme.outline),
      trackColor: WidgetStateProperty.resolveWith((s) =>
          s.contains(WidgetState.selected) ? scheme.primary : scheme.surfaceContainerHighest),
      // 未选中态原本有一圈比轨道大一号的描边，看着像外面又套了个圆角框；
      // 统一成与轨道同色，两种状态的轮廓就一致了
      trackOutlineColor: WidgetStateProperty.resolveWith((s) =>
          s.contains(WidgetState.selected) ? Colors.transparent : scheme.surfaceContainerHighest),
    ),
    cardTheme: CardThemeData(
      elevation: 0,
      shadowColor: Colors.transparent,
      color: Colors.transparent,
      shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(12),
          side: BorderSide(color: scheme.outlineVariant)),
    ),
    // 浮窗此前吃的是 M3 默认 DialogTheme（28dp 圆角 + surfaceContainerHigh 填充 + 阴影），
    // 与本程序"描边风格、elevation 压 0、12dp 圆角"的卡片口径不是一套 —— 这就是
    // 机场档浮窗看着像外来元素的原因。这里统一到卡片口径，一次覆盖全部浮窗。
    // 只定形状/描边/底色：宽度由各浮窗自己的 `constraints` 决定（settingsDialogConstraints），
    // 所以不动 insetPadding 也不会影响它们已经调好的宽度。
    dialogTheme: DialogThemeData(
      elevation: 0,
      shadowColor: Colors.transparent,
      backgroundColor: scheme.surfaceContainerLow,
      shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(12),
          side: BorderSide(color: scheme.outlineVariant)),
    ),
    // MD3 导航栏：指示条是全圆（第 0 节允许全圆的那几处之一），
    // 选中/未选中的图标与标签颜色都取 on-secondaryContainer / onSurfaceVariant 这一对，
    // 不靠默认值碰运气。这里只定令牌，不去改组件几何。
    navigationRailTheme: NavigationRailThemeData(
      backgroundColor: scheme.surface,
      useIndicator: true,
      indicatorColor: scheme.secondaryContainer,
      indicatorShape: const StadiumBorder(),
      selectedIconTheme: IconThemeData(color: scheme.onSecondaryContainer),
      unselectedIconTheme: IconThemeData(color: scheme.onSurfaceVariant),
      selectedLabelTextStyle: mdTextTheme(scheme).labelMedium
          ?.copyWith(color: scheme.onSurface, fontWeight: FontWeight.w500),
      unselectedLabelTextStyle:
          mdTextTheme(scheme).labelMedium?.copyWith(color: scheme.onSurfaceVariant),
    ),
    // 抽屉是模态层：MD3 的 end drawer 只在内侧（左边）两条边收 16dp，
    // 外沿与窗口齐平。本程序只有右侧这一个抽屉，所以左边圆角就是内侧。
    drawerTheme: DrawerThemeData(
      backgroundColor: scheme.surfaceContainerLow,
      elevation: 1,
      shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.horizontal(left: Radius.circular(16))),
    ),
  );
}

/// 日志那块的配色：**只用 inverseSurface / onInverseSurface 这一对**。
///
/// 底色用 `inverseSurface`（MD3 里"与页面相反"的那个面），所以浅色主题下它仍然是深色
/// 终端 —— 这是既有设计要的效果，而 inverseSurface/onInverseSurface 正是 MD3 为这种
/// "反相面"准备的现成一对，不必自己拍一套深色。
///
/// 为什么不再用 container 角色：MD3 官方颜色角色页写得很直白 ——
/// "Container – Roles used as a fill color for foreground elements like buttons.
///  They should not be used for text or icons."；文字/图标应该用与父面配对的 `on*`。
/// 这里曾经把 tertiary/error/primary/secondaryContainer 当文字色，浅色主题下看着像
/// 在深色终端上又叠了五种淡色，深色主题下 time 的 0.62 alpha 实测只有 3.62:1。
/// 现在统一用 onInverseSurface；只有时间戳/折叠提示用同一前景色的 0.75 alpha 降级，
/// 两套亮度下都 ≥4.5:1。
Color logColor(String kind, ColorScheme cs) {
  if (kind == 'time' || kind == 'collapsed') {
    return cs.onInverseSurface.withValues(alpha: 0.75);
  }
  return cs.onInverseSurface;
}

enum Kind { bool, intv, strv, listv, rotv, cats, enumv, seedv, rangepair }

/// 跨度超过这个格数就不给滑条了 —— 1900 格的滑条拖不准，不如只给数字框。
/// 60 格以内一根滑条还分得清（约 1.7% 一格）。
const sliderMaxDivisions = 60;

/// 取自 core/constants.py:24 的 SIDEBAR_CATEGORIES，标签一字不差
const sidebarCategories = <String, String>{
  'favorites': kSidebarCategoriesFavorites,
  'fleet': kSidebarCategoriesFleet,
  'players': kSidebarCategoriesPlayers,
  'event': kSidebarCategoriesEvent,
  'passenger': kSidebarCategoriesPassenger,
  'cargo': kSidebarCategoriesCargo,
};

class CfgField {
  const CfgField(this.key, this.label, this.kind,
      {this.min = 0,
      this.max = 0,
      this.step = 1,
      this.hint = '',
      this.def,
      this.unit = '',
      this.options = const {},
      this.maxKey = '',
      this.dependsOn = '',
      this.desc = '',
      this.quick = false,
      this.asDialog = false});
  final String key;
  final String label;
  final Kind kind;
  final num min, max;

  /// 整数步长。ms 这类给 10，分钟 / 秒给 1。
  final int step;
  final String hint, unit;
  final Object? def;

  /// enumv 的候选：存 key、显示 value。取值一律照引擎里的白名单，不凭感觉编 ——
  /// 例：control_method 在 adb_controller.py:214 只认 adb / uiautomator2，
  /// 原先 hint 里写的 minitouch 根本不生效；provider 的真实取值是 wecom / dingtalk
  /// （gui_launcher.py:1657），也不是 pushplus。
  final Map<String, String> options;

  /// rangepair 的右端键名（左端就是 [key]）。成对约束用一根双端滑条表达，
  /// 从结构上不可能拖出 min>max。
  final String maxKey;

  /// 依赖某个开关：开关关着时本项灰掉，免得"看着能改其实没用"。
  final String dependsOn;

  /// 一行说明（比如"1 档 = 10 分钟"），显示在控件下方。
  final String desc;

  /// 标出来的项会出现在总览页的「快速设置」抽屉里。抽屉复用的就是配置页那套控件，
  /// 这里只是一个标记位 —— 不许因为多了个入口就另存一份配置真源。
  final bool quick;

  /// 数值项不常驻控件，整行只留一个"当前值"按钮，点开才出输入框。
  /// 给那些设一次就不碰的项 —— 常驻一根滑条反而占地方。
  final bool asDialog;
}

class CfgGroup {
  const CfgGroup(this.title, this.fields, {this.note = '', this.page = 'config'});
  final String title;
  final List<CfgField> fields;
  final String note;

  /// 这一组装在哪个页：`config`（机场运营）/ `rotation`（轮转）/ `settings`（程序级）。
  /// 定义仍只有这一份 —— 页面只是按这个标记把它们捡走，免得同一项在两处各写一遍。
  final String page;
}

/// 键 → 界面上的中文标签。找不到就用键名（提示里宁可看到键名，也不要看到空白）。
String cfgLabel(String key) {
  for (final g in configGroups) {
    for (final f in g.fields) {
      if (f.key == key || f.maxKey == key) return f.label;
    }
  }
  return key;
}

/// 只读列在「说明」页的键：运行时状态或内部兼容位，不该出现在设置里，
/// 但仍然照原样读写，只是不给人点。
///
/// 每条 value 会被界面渲染出来，所以只写"这是什么"，不写"谁在写它"。
const hiddenConfigKeys = <String, String>{
  'theme': kHiddenConfigKeysTheme,
  'ui_column_widths': kHiddenConfigKeysUiColumnWidths,
  'active_branch': kHiddenConfigKeysActiveBranch,
  'popup_shown': kHiddenConfigKeysPopupShown,
  'initial_device_paths_detected': kHiddenConfigKeysInitialDevicePathsDetected,
  'last_manual_adb_target': kHiddenConfigKeysLastManualAdbTarget,
  'auto_delay_count': kHiddenConfigKeysAutoDelayCount,
  'gold_remind_last_daily_hour': kHiddenConfigKeysGoldRemindLastDailyHour,
  'gold_remind_last_weekly_week': kHiddenConfigKeysGoldRemindLastWeeklyWeek,
};

/// 59 个 config 键里"给人设"的那部分，按语义分组，标签取 gui_launcher.py 里的中文原文。
/// 边界值一律照引擎里的钳制来（例：set_slide_duration_range 把 min 夹到 ≥100、
/// max 夹到 ≤2000，原先写 1..3000 是假的）。运行时状态与内部兼容位在
/// [hiddenConfigKeys] 里，只读列到「说明」页。
const configGroups = <CfgGroup>[
  CfgGroup(kGroupTaskRoute, [
    // 引擎侧回显是「自动领取地勤」。
    CfgField('bonus_staff', kBonusStaffLabel, Kind.bool, quick: true,
        desc: kBonusStaffDesc),
    // 引擎侧回显是「自动购买车辆」。
    CfgField('vehicle_buy', kVehicleBuyLabel, Kind.bool, quick: true,
        desc: kVehicleBuyDesc),
    // 名字与引擎回显不是一回事：这个开关在引擎里叫 set_speed_mode，回显
    // 「跳过二次校验」。少一道校验 = 快，但错了也不会再被回读发现，所以标成风险项。
    CfgField('speed_mode', kSpeedModeLabel, Kind.bool, quick: true,
        desc: kSpeedModeDesc),
    // 引擎侧回显「跳过地勤验证」。
    CfgField('skip_staff', kSkipStaffLabel, Kind.bool,
        desc: kSkipStaffDesc),
    // 引擎侧回显「延误飞机贿赂」。
    CfgField('delay_bribe', kDelayBribeLabel, Kind.bool,
        desc: kDelayBribeDesc),
    CfgField('random_task_order', kRandomTaskOrderLabel, Kind.bool, quick: true,
        desc: kRandomTaskOrderDesc),
    // 默认值是 true（gui_launcher.py:954 那三处 config.get(k, True)）——
    // 曾经被抄成 false，症状是"这功能我明明做过又失效了"，见 configDefaults 上方注释。
    CfgField('skip_unassigned', kSkipUnassignedLabel, Kind.bool, quick: true,
        desc: kSkipUnassignedDesc),
    CfgField('route_auto_pause', kRouteAutoPauseLabel, Kind.bool,
        desc: kRouteAutoPauseDesc),
    // 允许范围本来宽得多：桥里 engine_glue.py:174-175 放行 0–120 分钟。界面按实际
    // 用途收到 1–30 —— 1–30 是 29 格，一根滑条正好分得清，拖到 120 没有意义。
    CfgField('route_back_minutes', kRouteBackMinutesLabel, Kind.intv,
        min: 1, max: 30, step: 1, unit: kRouteBackMinutesUnit, def: 5,
        desc: kRouteBackMinutesDesc),
  ]),
  CfgGroup(kGroupTowerDelay, [
    // 关着不等于"什么都不做"：仍然会监控塔台状态，而塔台状态影响筛选策略。
    // 引擎原话是「自动续延未开启」那一条。
    CfgField('auto_delay_enabled', kAutoDelayEnabledLabel, Kind.bool, quick: true,
        desc: kAutoDelayEnabledDesc),
    // 档位被夹在 1–12，填更大也只按 12 算。1 档 = 10 分钟。
    CfgField('auto_delay_units', kAutoDelayUnitsLabel, Kind.intv,
        min: 1, max: 12, step: 1, def: 3, dependsOn: 'auto_delay_enabled',
        desc: kAutoDelayUnitsDesc),
  ], note: kGroupTowerDelayNote),
  CfgGroup(kGroupAirportRotation, [
    // 这两个键在引擎里由 set_airport_rotation 一次换掉整份计划：改表是热更（实测判成
    // applied），正在跑的这一段不会因为"设置页动了一下别的"而被提前切走 —— 同内容重放
    // 有等值早退。段数少于 2 时引擎不动作。
    // 不写进 configDefaults：那张表专门复刻 Tk 的默认值，而 Tk 根本没有这两个键；
    // 缺键就是"没配轮转"，界面按空表处理。
    CfgField('airport_rotation_enabled', kAirportRotationEnabledLabel, Kind.bool,
        desc: kAirportRotationEnabledDesc),
    // min/max 借给"每段几分钟"那一列做钳制：引擎只认 5..1440，写更小的一段会被丢掉。
    CfgField('airport_rotation', kAirportRotationLabel, Kind.rotv, min: 5, max: 1440,
        dependsOn: 'airport_rotation_enabled',
        desc: kAirportRotationDesc),
  ], page: 'rotation', note: kGroupAirportRotationNote),
  CfgGroup(kGroupByCategory, [
    // 引擎侧回显「类别栏处理」。
    CfgField('category_processing_enabled', kCategoryProcessingEnabledLabel, Kind.bool,
        desc: kCategoryProcessingEnabledDesc),
    // 键名是历史遗留的 2d_mode：filter_menu.py:273 用它决定把机场视角切 2D 还是 3D，
    // 和 category_processing_enabled 是两个功能（set_2d_mode / set_category_processing）。
    // 早先注释说"跟按类别处理是同一个开关位"，2026-11-14 读引擎核对后确认不成立，
    // 标签与 desc 已改回视角语义。
    CfgField('2d_mode', k2dModeLabel, Kind.bool,
        desc: k2dModeDesc),
    // 引擎侧回显「塔台全开时仅停机位待处理」。
    CfgField('tower_open_stand_only', kTowerOpenStandOnlyLabel, Kind.bool,
        desc: kTowerOpenStandOnlyDesc),
    // 引擎侧回显「塔台关闭时取消停机位筛选」。默认 true，见 configDefaults 上方注释。
    CfgField('cancel_stand_filter', kCancelStandFilterLabel, Kind.bool,
        desc: kCancelStandFilterDesc),
    // 存的是 {key: bool} 映射，键来自引擎的 SIDEBAR_CATEGORIES。
    CfgField('category_selection', kCategorySelectionLabel, Kind.cats,
        dependsOn: 'category_processing_enabled',
        desc: kCategorySelectionDesc),
  ]),
  CfgGroup(kGroupFeel, [
    // 两端各存一个键（slide_min / slide_max）。各处夹得不一样：
    // engine_glue.py:131-136 夹 slide_min 1–2000 / slide_max 1–3000；
    // bot/config.py:161-162 另夹 ≥100 / ≤2000 并把 max 抬到不低于 min。
    // 界面按实际手感收到 100–600ms —— 50 格，一根双端滑条拖得准。
    CfgField('slide_min', kSlideMinLabel, Kind.rangepair, maxKey: 'slide_max',
        min: 100, max: 600, step: 10, unit: 'ms',
        desc: kSlideMinDesc),
    // 引擎原话：模拟人手操作。
    CfgField('click_jitter', kClickJitterLabel, Kind.intv, min: 1, max: 30, step: 1, def: 6,
        desc: kClickJitterDesc),
    // 和点击抖动同一套逻辑，上限更宽。
    CfgField('swipe_jitter', kSwipeJitterLabel, Kind.intv, min: 1, max: 40, step: 1, def: 8,
        desc: kSwipeJitterDesc),
    // 档位对应 thinking_range 的四档。存的是整数 0–3：Tk 那边直接拿它做
    // `0 <= cur <= 3`（gui_launcher.py:5070），写成字符串会让它的设置页一打开就抛
    // TypeError —— 所以这里必须是 int 键。
    CfgField('thinking_mode', kThinkingModeLabel, Kind.enumv, def: '0', options: {
      '0': kThinkingModeOpt0,
      '1': kThinkingModeOpt1,
      '2': kThinkingModeOpt2,
      '3': kThinkingModeOpt3,
    }, desc: kThinkingModeDesc),
    CfgField('confirm_guard_ms', kConfirmGuardMsLabel, Kind.intv,
        min: 50, max: 1000, step: 10, def: 250, unit: 'ms',
        desc: kConfirmGuardMsDesc),
  ], note: kGroupFeelNote, page: 'settings'),
  CfgGroup(kGroupNoTakeoff, [
    // 切换与筛选策略都会跟着变。
    CfgField('no_takeoff_mode', kNoTakeoffModeLabel, Kind.bool,
        desc: kNoTakeoffModeDesc),
    // 引擎侧夹 3–300 秒（main_adb.py:657），界面按实际用途只给到 60 秒。
    // 步长取 1 不是 5：3–60 差 57，不能被 5 整除，用 5 就做不出吸附滑条。
    CfgField('no_takeoff_switch_interval', kNoTakeoffSwitchIntervalLabel, Kind.intv,
        min: 3, max: 60, step: 1, unit: kNoTakeoffSwitchIntervalUnit, def: 15,
        dependsOn: 'no_takeoff_mode',
        desc: kNoTakeoffSwitchIntervalDesc),
    // 引擎侧回显「独立小退」。
    CfgField('no_takeoff_logout_enabled', kNoTakeoffLogoutEnabledLabel, Kind.bool,
        dependsOn: 'no_takeoff_mode',
        desc: kNoTakeoffLogoutEnabledDesc),
    // 引擎侧夹 1–120 分钟（main_adb.py:670）。下限取 5 有两个理由：1–4 分钟就小退
    // 一次没有实际意义；而 5–120 能被 5 整除，滑条才吸得到整数格。
    CfgField('no_takeoff_auto_logout_interval', kNoTakeoffAutoLogoutIntervalLabel, Kind.intv,
        min: 5, max: 120, step: 5, unit: kRouteBackMinutesUnit, def: 30,
        dependsOn: 'no_takeoff_mode',
        desc: kNoTakeoffAutoLogoutIntervalDesc),
    // 和上面那条是两条独立计时：这条走 set_standalone_logout_interval，同样夹
    // 1–120 分钟。整行只留当前值、点开才填 —— 设一次就不太碰的项不该常驻滑条。
    CfgField('standalone_logout_interval', kStandaloneLogoutIntervalLabel, Kind.intv, quick: true,
        min: 1, max: 120, step: 5, unit: kRouteBackMinutesUnit, def: 30, asDialog: true,
        dependsOn: 'no_takeoff_logout_enabled',
        desc: kStandaloneLogoutIntervalDesc),
    // 不放 no_takeoff_logout_min/max：那是原程序主动 pop 掉的遗留键
    // （gui_launcher.py:5187-5188），只在迁移时读一下兜底，不是设置项。
  ]),
  CfgGroup(kGroupAntiStuck, [
    // 引擎侧回显「防卡死」。连续告警到阈值先紧急找领奖图标，救不回来才自动停机。
    CfgField('anti_stuck_enabled', kAntiStuckEnabledLabel, Kind.bool,
        desc: kAntiStuckEnabledDesc),
    // 引擎把次数夹在 3–20。
    CfgField('anti_stuck_threshold', kAntiStuckThresholdLabel, Kind.intv,
        min: 3, max: 20, step: 1, def: 6, dependsOn: 'anti_stuck_enabled',
        desc: kAntiStuckThresholdDesc),
    CfgField('leave_auto_pause', kLeaveAutoPauseLabel, Kind.bool,
        desc: kLeaveAutoPauseDesc),
    CfgField('error_restart_enabled', kErrorRestartEnabledLabel, Kind.bool,
        desc: kErrorRestartEnabledDesc),
    // 界面原来写 1–20，是假的：引擎 set_error_restart 夹的是 2–30，已按引擎改对。
    CfgField('error_restart_threshold', kErrorRestartThresholdLabel, Kind.intv,
        min: 2, max: 30, step: 1, def: 10,
        dependsOn: 'error_restart_enabled'),
    // 与上面的次数组成「N 分钟内出现 M 次」的判定，引擎夹 1–60。
    CfgField('error_restart_window_min', kErrorRestartWindowMinLabel, Kind.intv,
        min: 1, max: 60, step: 1, unit: kRouteBackMinutesUnit, def: 5,
        dependsOn: 'error_restart_enabled'),
  ], note: kGroupAntiStuckNote, page: 'settings'),
  CfgGroup(kGroupMobileNotify, [
    CfgField('windows_notify_enabled', kWindowsNotifyEnabledLabel, Kind.bool,
        desc: kWindowsNotifyEnabledDesc),
    CfgField('mobile_notify_enabled', kMobileNotifyEnabledLabel, Kind.bool,
        desc: kMobileNotifyEnabledDesc),
    // 取值只有企业微信与钉钉两家。
    CfgField('mobile_notify_provider', kMobileNotifyProviderLabel, Kind.enumv,
        def: 'wecom', dependsOn: 'mobile_notify_enabled',
        options: {'wecom': kMobileNotifyProviderOptWecom, 'dingtalk': kMobileNotifyProviderOptDingtalk},
        desc: kMobileNotifyProviderDesc),
    CfgField('mobile_notify_webhook', kMobileNotifyWebhookLabel, Kind.strv,
        hint: 'https://…', dependsOn: 'mobile_notify_enabled',
        desc: kMobileNotifyWebhookDesc),
    CfgField('mobile_notify_keyword', kMobileNotifyKeywordLabel, Kind.strv,
        dependsOn: 'mobile_notify_enabled',
        desc: kMobileNotifyKeywordDesc),
    // 下面三项本轮只保留配置、不启用周期触发，如实写明。
    CfgField('mobile_stats_report_enabled', kMobileStatsReportEnabledLabel, Kind.bool,
        desc: kMobileStatsReportEnabledDesc),
    CfgField('mobile_stats_report_hours', kMobileStatsReportHoursLabel, Kind.intv,
        min: 1, max: 24, step: 1, unit: kMobileStatsReportHoursUnit, def: 6,
        dependsOn: 'mobile_stats_report_enabled'),
    CfgField('gold_remind_enabled', kGoldRemindEnabledLabel, Kind.bool,
        desc: kGoldRemindEnabledDesc),
  ], page: 'settings', note: kGroupMobileNotifyNote),
  // 自动领取金币：账号级开关，不进机场档（按机场生效的那份真源在引擎侧
  // engine/core/airport_id.py 的 OVERRIDE_KEYS，这里加了也不会被按机场读到）。
  // 两档的冷却时间不在这份配置里 —— 那是状态，走 gold_shop.state 单独问桥。
  CfgGroup(kGroupGoldShop, [
    CfgField('gold_shop_enabled', kGoldShopEnabledLabel, Kind.bool),
  ], page: 'settings', note: kGroupGoldShopNote),
  CfgGroup(kGroupDeveloper, [
    CfgField('developer_mode_enabled', kDeveloperModeLabel, Kind.bool,
        desc: kDeveloperModeDesc),
    CfgField('developer_rpc_diagnostics_enabled', kDeveloperRpcDiagnosticsLabel,
        Kind.bool, desc: kDeveloperRpcDiagnosticsDesc),
    CfgField('developer_dry_run_enabled', kDeveloperDryRunLabel, Kind.bool,
        desc: kDeveloperDryRunDesc),
    CfgField('developer_cli_control_enabled', kDeveloperCliControlLabel,
        Kind.bool, desc: kDeveloperCliControlDesc),
    // 纯界面键：引擎不读，只决定关于页要不要多画一个外链按钮。
    // 默认关 —— 普通用户看不到任何更新入口（仓库仍私有、0 个 Release）。
    CfgField('developer_show_check_update', kDeveloperShowCheckUpdateLabel,
        Kind.bool, desc: kDeveloperShowCheckUpdateDesc),
  ], page: 'settings', note: kGroupDeveloperNote),
  CfgGroup(kGroupDevicePlan, [
    // 改了要重启脚本才生效（组 note 说给用户）：活 controller 在构造时就把路径
    // 冻结进实例，运行中的截图与指令仍走旧二进制。
    CfgField('adb_path', kAdbPathLabel, Kind.strv, hint: kAdbPathHint),
    // 同理：nemu 的 DLL 句柄已缓存，路径只在没加载过时才重新解析。
    CfgField('mumu_path', kMumuPathLabel, Kind.strv),
    // 只在启动时一次性 connect，运行中不重连。
    CfgField('public_adb_targets', kPublicAdbTargetsLabel, Kind.strv,
        hint: kPublicAdbTargetsHint),
    // 这台 MuMu12 上实测单帧：nemu_ipc 113ms、adb 395ms、uiautomator2 293ms、
    // droidcast_raw 681ms。离场扫描能撞上的次数取决于帧数，方案选慢了就漏得多。
    CfgField('screenshot_method', kScreenshotMethodLabel, Kind.enumv, def: 'adb', options: {
      'adb': 'adb',
      'nemu_ipc': kScreenshotMethodOptNemuIpc,
      'uiautomator2': 'uiautomator2',
      'droidcast_raw': 'droidcast_raw',
    }, desc: kScreenshotMethodDesc),
    // 引擎只认 adb / uiautomator2 两个（adb_controller.py:214）；
    // 原先 hint 里写的 minitouch 根本不生效，已删。
    CfgField('control_method', kControlMethodLabel, Kind.enumv, def: 'adb', options: {
      'adb': 'adb',
      'uiautomator2': 'uiautomator2',
    }, desc: kControlMethodDesc),
  ], page: 'settings', note: kGroupDevicePlanNote),
  CfgGroup(kGroupAppearance, [
    // 完全不参与挂机，纯界面设置；选「跟随系统」时读 Windows 的深浅色并随其变化。
    CfgField('theme_mode', kThemeModeLabel, Kind.enumv, def: 'dark', options: {
      'system': kThemeModeOptSystem,
      'light': kThemeModeOptLight,
      'dark': kThemeModeOptDark,
    }, desc: kThemeModeDesc),
    // 存成 0xAARRGGBB 字符串，整套色板由它经 ColorScheme.fromSeed 派生。
    CfgField('ui_seed', kUiSeedLabel, Kind.seedv, def: '靛蓝（现版基准）',
        desc: kUiSeedDesc),
  ], page: 'settings', note: kGroupAppearanceNote),
];

/// Tk 版里这些键的默认值（schema 的真相在代码不在文件，必须逐条复刻）
///
/// 抄错一条的代价不是"界面显示不对"：桥启动时按这份表把值推给引擎，于是功能直接
/// 哑掉。skip_unassigned / anti_stuck_enabled / cancel_stand_filter 在 Tk 那边是
/// `config.get(k, True)`（gui_launcher.py:954 等三处），曾经被抄成 false；而
/// config.json 是三方共用的、用户从没存过这几个键，所以没人碰它就一直错。
const configDefaults = <String, Object?>{
  'bonus_staff': false, 'vehicle_buy': false, 'speed_mode': false, 'skip_staff': false,
  'delay_bribe': false, 'random_task_order': true, 'skip_unassigned': true,
  'route_auto_pause': false, 'route_back_minutes': 5,
  'category_processing_enabled': false, '2d_mode': true,
  'tower_open_stand_only': false, 'cancel_stand_filter': true,
  'no_takeoff_mode': false, 'no_takeoff_switch_interval': 15.0,
  'no_takeoff_logout_enabled': false, 'no_takeoff_auto_logout_interval': 30.0,
  'standalone_logout_interval': 30.0,
  'anti_stuck_enabled': true, 'anti_stuck_threshold': 6,
  'leave_auto_pause': false, 'error_restart_enabled': false,
  'auto_delay_enabled': false, 'auto_delay_units': 3,
  'click_jitter': 6, 'swipe_jitter': 8, 'confirm_guard_ms': 250,
  'windows_notify_enabled': false,
  'mobile_notify_enabled': false, 'mobile_stats_report_enabled': false,
  'gold_remind_enabled': false,
  // 自动领取金币：默认必须关（这条是产品边界，不是保守起见）
  'gold_shop_enabled': false,
  // 开发者选项：默认全部关闭；只读观察必须由用户明确开启。
  'developer_mode_enabled': false,
  'developer_rpc_diagnostics_enabled': false,
  'developer_dry_run_enabled': false,
  'developer_cli_control_enabled': false,
  'developer_show_check_update': false,
  'initial_device_paths_detected': false,
  'popup_shown': false,
};

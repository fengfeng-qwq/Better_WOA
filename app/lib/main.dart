import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:window_manager/window_manager.dart';

import 'design.dart';
import 'copy.dart';
import 'version.dart';
import 'about_notices.dart';
import 'window_state.dart';
import 'protocol/engine_client.dart';
import 'settings_theme.dart';
part 'model.dart';
part 'model_airport.dart';
part 'model_nav.dart';
part 'model_theme.dart';
part 'pages/about.dart';
part 'pages/airport_manage.dart';
part 'pages/config.dart';
part 'pages/config_widgets.dart';
part 'pages/logs.dart';
part 'pages/overview.dart';
part 'pages/rotation.dart';
part 'pages/rotation_detail.dart';
part 'pages/rotation_logic.dart';
part 'pages/settings.dart';
part 'pages/settings_developer.dart';
part 'pages/settings_gold.dart';
part 'pages/settings_notify.dart';
part 'pages/settings_list.dart';
part 'widgets/int_box.dart';
part 'widgets/m3_input.dart';
part 'widgets/nav_rail.dart';
part 'widgets/number_dialog.dart';
part 'widgets/status_bar.dart';
part 'widgets/title_bar.dart';

Future<void> main(List<String> argv) async {
  WidgetsFlutterBinding.ensureInitialized();
  await windowManager.ensureInitialized();
  // 让截图/验收可脚本化：--page=1 --theme=dark --seed=青绿 --autostart=1
  final cli = <String, String>{};
  for (final a in argv) {
    final i = a.indexOf('=');
    if (i > 0) cli[a.substring(0, i).replaceFirst('--', '')] = a.substring(i + 1);
  }
  runApp(WoaApp(
    page: int.tryParse(cli['page'] ?? '') ?? 0,
    themeArg: cli['theme'],
    seedArg: cli['seed'],
    expandArg: cli['expand'],
    deviceArg: cli['device'],
    autostartArg: cli['autostart'],
  ));
}

class WoaApp extends StatefulWidget {
  const WoaApp(
      {super.key,
      this.page = 0,
      this.themeArg,
      this.seedArg,
      this.expandArg,
      this.deviceArg,
      this.autostartArg,
      this.model});
  final int page;
  final String? themeArg;
  final String? seedArg;
  final String? expandArg;  // 分组序号（CJK 名字过不了 argv 编码，用序号）
  final String? deviceArg;
  final String? autostartArg;

  /// 只给测试用：autostart 的真故障出在**这棵树**的 toast 绑定上，绕开 WoaApp
  /// 直接 new AppModel 的那条测试路径永远照不到它。
  final AppModel? model;
  @override
  State<WoaApp> createState() => _WoaAppState();
}

/// 监听用户手动拖动/缩放窗口并落盘；下次启动按保存的位置与大小还原。
class _WindowGeometryKeeper with WindowListener {
  _WindowGeometryKeeper(this.store);

  final WindowStateStore store;
  Timer? _debounce;
  bool _started = false;

  Future<void> applyInitialBounds() async {
    if (_started) return;
    _started = true;
    windowManager.addListener(this);
    final saved = await store.load();
    if (saved == null) {
      try {
        await windowManager.setSize(WindowStateStore.defaultSize);
        await windowManager.center();
      } catch (_) {}
      return;
    }
    try {
      final areas = await loadScreenAreas();
      final target = clampBoundsToVisible(saved, areas, WindowStateStore.defaultSize);
      await windowManager.setBounds(target);
    } catch (_) {
      try {
        await windowManager.center();
      } catch (_) {}
    }
  }

  void _scheduleSave() {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 600), _persistNow);
  }

  Future<void> _persistNow() async {
    try {
      final maxed = await windowManager.isMaximized();
      if (maxed) return;
      final bounds = await windowManager.getBounds();
      await store.save(bounds);
    } catch (_) {}
  }

  void dispose() {
    _debounce?.cancel();
    windowManager.removeListener(this);
  }

  @override
  void onWindowResized() => _scheduleSave();

  @override
  void onWindowMoved() => _scheduleSave();

  @override
  void onWindowClose() {
    _debounce?.cancel();
    unawaited(_persistNow());
  }
}

class _WoaAppState extends State<WoaApp> with WidgetsBindingObserver {
  late final AppModel model = widget.model ?? AppModel();
  final _winKeeper = _WindowGeometryKeeper(WindowStateStore());

  /// MaterialApp 自己那个 ScaffoldMessenger 的把手（见 initState 里的注释）
  final _messengerKey = GlobalKey<ScaffoldMessengerState>();

  static bool _systemDark() =>
      WidgetsBinding.instance.platformDispatcher.platformBrightness ==
      Brightness.dark;

  @override
  void initState() {
    super.initState();
    // theme_mode 可以是 'system'，那就得跟着系统的深浅色走
    WidgetsBinding.instance.addObserver(this);
    model.sysDark = _systemDark();
    model.page = widget.page;
    // 必须同步赋值：ConfigPage 的 _open 是 late final，首次 build 就求值，
    // 放在 boot().then 里会晚一步，读到的是 null
    model.pendingDevice = widget.deviceArg;
    model.autostart = widget.autostartArg == '1';
    final gi = int.tryParse(widget.expandArg ?? '');
    if (gi != null && gi >= 0 && gi < configGroups.length) {
      model.expandGroup = configGroups[gi].title;
    }
    // 默认紧凑尺寸（无记录时居中；有用户记录时按上次大小与位置），之后不再强制改边界
    const opts = WindowOptions(
      size: WindowStateStore.defaultSize,
      minimumSize: WindowStateStore.minimumSize,
      center: true,
      backgroundColor: Color(0xFF101418),
      title: kAppWindowTitle,
      titleBarStyle: TitleBarStyle.hidden,
    );
    unawaited(windowManager.waitUntilReadyToShow(opts, () async {
      // 每个调用单独兜住：窗口管理器任一步抛错都继续 show/focus，不把窗口卡没。
      for (final step in <Future<void> Function()>{
        () => windowManager.setHasShadow(true),
        () => windowManager.setMovable(true),
        () => _winKeeper.applyInitialBounds(),
        windowManager.show,
        windowManager.focus,
      }) {
        try {
          await step();
        } catch (e) {
          model.engine.note('窗口管理器不可用（$e）：这一步跳过了。'
              '要真正生效得把插件接进 windows 构建。');
          // continue，不是 break：setHasShadow 是 macOS 专属的，Windows 上第一个
          // 步骤必然抛，用 break 就等于把后面的 show()/focus() 一起吞掉 ——
          // 正是这段注释想修掉的那个毛病。
          continue;
        }
      }
    }));
    model.onToast = (s) {
      // 不能用 ScaffoldMessenger.of(context)：这个 context 是 WoaApp 自己的，而
      // ScaffoldMessenger 是 MaterialApp 在**它下面**建的，往上查永远查不到
      // （debug 里 assert 抛 FlutterError，release 里是 `!` 抛空检查）。真机上
      // boot() 走到 connect() 的 _toast 就是在这里炸的，于是 --autostart=1 后面
      // 的分支全部没跑，而 catchError 里又调同一个 _toast 二次炸 —— 整条链一句
      // 错误都留不下。改成拿 MaterialApp 自己的 messenger key。
      final m = _messengerKey.currentState;
      if (m == null || !mounted) {
        // 首帧之前没有 messenger：宁可进日志面板，也不能把这句话吞掉
        model.engine.note(s);
        return;
      }
      m
        ..hideCurrentSnackBar()
        ..showSnackBar(SnackBar(
            content: Text(s),
            duration: const Duration(milliseconds: 2400),
            behavior: SnackBarBehavior.floating,
            margin: const EdgeInsets.all(12)));
    };
    model.boot().catchError((Object e) {
      final msg = '启动流程异常：$e';
      model.engine.note(msg);
      model.onToast?.call(msg);
    }).then((_) {
      // 命令行覆盖配置，便于逐页逐主题截图
      if (widget.themeArg == 'dark') model.dark = true;
      if (widget.themeArg == 'light') model.dark = false;
      if (widget.seedArg != null && seedPalette.containsKey(widget.seedArg)) {
        model.seedName = widget.seedArg!;
      }
      model.poke();
    });
  }

  @override
  void didChangePlatformBrightness() {
    model.sysDark = _systemDark();
    model.poke();
  }

  @override
  void dispose() {
    _winKeeper.dispose();
    WidgetsBinding.instance.removeObserver(this);
    model.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) =>
      WoaRoot(model: model, messengerKey: _messengerKey);
}

/// 主题与包壳的唯一出处。抽出来是为了测试能驱动**生产同一条路径**，
/// 而不是在测试里复制一份 MaterialApp —— 复制的那份会和真实结构漂移。
class WoaRoot extends StatelessWidget {
  const WoaRoot(
      {super.key, required this.model, this.messengerKey});
  final AppModel model;

  /// 传进来时，SnackBar 由外面那份持有（toast 绑在 WoaApp 上，它拿不到
  /// 自己子树里的 messenger，只能靠这把 key）。
  final GlobalKey<ScaffoldMessengerState>? messengerKey;

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: model,
      builder: (context, _) => MaterialApp(
        debugShowCheckedModeBanner: false,
        scaffoldMessengerKey: messengerKey,
        theme: buildTheme(model.seedName, model.dark ? Brightness.dark : Brightness.light,
            seedOverride: model.seedColor, variant: model.schemeVariant,
            pureBlack: model.pureBlack),
        builder: (context, child) => MediaQuery(
            data: MediaQuery.of(context)
                .copyWith(textScaler: TextScaler.linear(model.textScale)),
            child: child!),
        home: Shell(model: model),
      ),
    );
  }
}

/// 侧栏条目与页面**同一份真源**。以前 items 和 pages 各写一遍，加一页要改两处，
/// 少改一处就是「点了一片空白」或「下标越界」。
typedef NavEntry = ({
  IconData icon,
  IconData selected,
  String label,
  Widget Function(AppModel model) page,
});

/// 按标签取页号。测试与调用方都该用它，而不是写死下标 ——
/// 页顺序已经改过一次（轮转插进来），写死的 `setPage(2)` 会静默指到别的页上。
int navIndexOf(String label) {
  final i = navEntries.indexWhere((e) => e.label == label);
  return i < 0 ? 0 : i;
}

final List<NavEntry> navEntries = [
  (
    icon: Icons.dashboard_outlined,
    selected: Icons.dashboard,
    label: kTermOverview,
    page: (m) => Overview(model: m)
  ),
  (
    icon: Icons.tune_outlined,
    selected: Icons.tune,
    label: kTermConfig,
    page: (m) => ConfigPage(model: m, expand: m.expandGroup)
  ),
  (
    // 轮转单独一页：它回答的是"接下来会去哪"，和"这一页在改哪个机场"是两件事。
    icon: Icons.swap_horiz_outlined,
    selected: Icons.swap_horiz,
    label: kTermRotation,
    page: (m) => RotationPage(model: m)
  ),
  (
    icon: Icons.terminal_outlined,
    selected: Icons.terminal,
    label: kTermLogs,
    page: (m) => LogsPage(model: m)
  ),
  (
    // 程序级的那一页：外观 / 通知 / 设备。和"在哪个机场怎么跑"无关。
    icon: Icons.settings_outlined,
    selected: Icons.settings,
    label: kTermSettings,
    page: (m) => SettingsPage(model: m)
  ),
];

class Shell extends StatelessWidget {
  const Shell({super.key, required this.model});
  final AppModel model;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final pages = [for (final e in navEntries) e.page(model)];
    // 越界保护放在读这一侧：page 可能来自藏页之前的状态
    final shown = pages[model.page.clamp(0, pages.length - 1)];
    return Scaffold(
      body: Column(children: [
        _TitleBar(model: model),
        Expanded(
          child: Row(children: [
            _NavRail(model: model),
            VerticalDivider(width: 1, color: cs.outlineVariant),
            Expanded(
              // 抽屉挂在页面这一层的 Scaffold，不挂最外层：外层会把自绘标题栏和
              // 底部状态栏一起盖掉，而抽屉里改的东西正是要在状态栏上看到反馈。
              child: Scaffold(
                backgroundColor: Colors.transparent,
                endDrawer: Drawer(
                    width: 380, child: QuickConfigPanel(model: model)),
                body: AnimatedSwitcher(
                  duration: const Duration(milliseconds: 240),
                  switchInCurve: Curves.easeOutCubic,
                  transitionBuilder: (c, a) => FadeTransition(
                    opacity: a,
                    child: SlideTransition(
                      position:
                          Tween<Offset>(begin: const Offset(.02, 0), end: Offset.zero)
                              .animate(CurvedAnimation(parent: a, curve: Curves.easeOutCubic)),
                      child: c),
                  ),
                  child: KeyedSubtree(key: ValueKey(model.page), child: shown),
                ),
              ),
            ),
          ]),
        ),
        _StatusBar(model: model),
      ]),
    );
  }
}


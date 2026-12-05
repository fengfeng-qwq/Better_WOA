/// 应用状态：引擎连接、配置快照、机场档作用地与主题派生
part of 'main.dart';

/// 应用状态。刻意先用 ChangeNotifier 而不是 riverpod：这一版要验的是"UI 好不好看 +
/// 功能齐不齐"，状态框架是迁移期才要定的东西，现在引入只会把两个变量混在一起测。
class AppModel extends ChangeNotifier {
  // fakeEngine 只给测试用：运行中改配置要走 config.apply，那条路的正确性必须能
  // 在没有真引擎、没有真设备的情况下证（真机那半由 tools/verify_config_apply_rpc.py 证）。
  AppModel({EngineClient? fakeEngine}) : engine = fakeEngine ?? EngineClient() {
    engine.logs.listen((_) => _markLog());
    engine.states.listen(_onEngineState);
  }

  final EngineClient engine;
  Map<String, Object?> config = {};
  List<String> devices = const [];
  String? selectedDevice;
  String seedName = seedPalette.keys.first;

  /// 'light' | 'dark' | 'system'。config.json 里 theme_mode 是这个三选一枚举，
  /// 老键 theme 存"实际生效档"（Tk 版还在读它），所以不能只存一个 bool。
  String themeMode = 'dark';
  bool _explicitDark = true;

  /// 由 WoaRoot 每次 build 写入。刻意不用 notifyListeners：MediaQuery 变了
  /// 本身就触发重建，重建时重新读 [dark] 即可。
  bool sysDark = true;
  bool get dark => themeMode == 'system' ? sysDark : _explicitDark;
  set dark(bool v) {
    themeMode = v ? 'dark' : 'light';
    _explicitDark = v;
  }
  int page = 0;
  String? expandGroup;
  /// 配置页分组的展开状态。存模型而不是页面 State：页面 State 会随切页重建，
  /// 展开状态一丢，按"哪组展开着"算出来的真点击坐标就全部错位。
  final Map<String, bool> openGroups = {};
  String? pendingDevice;
  bool busy = false;
  Timer? _coalesce;
  Timer? _stats;
  Timer? _saveDebounce;
  bool _logDirty = false;
  Map<String, Object?> stats = {};

  /// 金币两档的冷却状态（桥的 `gold_shop.state`）。这是**状态**不是配置，
  /// 所以不并进 config：它存在独立的 gold_shop.json，Tk 整份写 config.json 也碰不到它。
  Map<String, Object?>? goldState;
  void Function(String)? onToast;

  /// 底栏消息的出口：状态栏直接读 statusMsg，这只耳朵留给测试与日志断言
  void Function(String)? onStatus;

  /// 底栏短消息：成功/信息类走这里，3 秒自动收；错误仍走 onToast 弹 SnackBar，
  /// 免得失败也变得不显眼（2026-11-15 定的分流口径，见 DESIGN.md）。
  String? statusMsg;
  String? statusFull;
  Timer? _statusTimer;

  void _status(String short, {String? full}) {
    statusMsg = short;
    statusFull = full ?? short;
    onStatus?.call(short);
    _statusTimer?.cancel();
    _statusTimer = Timer(const Duration(seconds: 3), () {
      statusMsg = null;
      statusFull = null;
      notifyListeners();
    });
    notifyListeners();
  }

  void _startStatsPolling() {
    _stats ??= Timer.periodic(const Duration(seconds: 1), (_) async {
      if (!engine.state.alive) return;
      final r = await engine.request('runtime.stats');
      if (r != null) {
        stats = r;
        notifyListeners();
      }
      // 轮转状态只在**轮转页停在眼前**时才问：它只为那一栏的倒计时而存在。
      // 每 2 秒多打一次 RPC 看着不多，但这条通道是 stdio 单管道，机器人跑起来时
      // 日志本来就占着它 —— 实测 2026-10-24 01:40 那次就是被额外的请求压到
      // `runtime.stats 超时 25s` 刷屏、暂停键都点不动。轮询只问看得见的东西。
      if (page == navIndexOf(kTermRotation) &&
          DateTime.now().millisecondsSinceEpoch ~/ 1000 % 2 == 0) {
        final s = await engine.request('runtime.status');
        if (s != null) {
          rotation = (s['rotation'] as Map?)?.cast<String, Object?>();
          notifyListeners();
        }
      }
    });
  }

  /// 日志高频到达时不逐行 notifyListeners，攒到 ~120ms 一次
  void _markLog() {
    _logDirty = true;
    _coalesce ??= Timer.periodic(const Duration(milliseconds: 120), (_) {
      if (_logDirty) {
        _logDirty = false;
        notifyListeners();
      }
    });
  }

  void poke() => notifyListeners();

  /// 导航必须走这个方法：直接 model.page = i 不会通知重建，
  /// 点侧栏没反应就是这么来的
  void setPage(int i) {
    // 藏掉一页（说明）之后，传进来的旧页码可能已经没有对应条目，先夹再比
    final v = i.clamp(0, navEntries.length - 1);
    if (page == v) return;
    page = v;
    // 离开设置页就丢掉子页状态：原先那一份存在 SettingsPage 的 State 里，
    // 而 Shell 用 KeyedSubtree(key: ValueKey(model.page)) 换页会重建 State，
    // 所以旧行为就是"切走再回来回到设置主页"。搬到模型里要自己守住这条。
    settingsSub = null;
    settingsNested = false;
    notifyListeners();
  }

  /// 设置页当前停在哪个子页（null = 入口行主页）。
  ///
  /// 存在模型里而不是 SettingsPage 的 State：侧栏点「设置」要能把子页弹回主页，
  /// 而导航层看不到页面 State。方法在 `model_nav.dart`（extension 不能声明字段）。
  String? settingsSub;

  /// 设置子页内部又开了一级（关于 → 第三方署名）。
  /// 设置页据此把页头换成子页那一级，任何时刻只留一个返回按钮。
  bool settingsNested = false;

  /// 挂机自测用：`--autostart=1` 时，设备一扫到就走和「开始」按钮**完全同一条**
  /// 代码路径（`start()` → `bot.start`）。不用合成点击去戳窗口 —— 桌面上挂着游戏时
  /// 像素点击要么打不进要么打到游戏，那是假故障源。
  bool autostart = false;

  Future<void> boot() async {
    await engine.start();
    _startStatsPolling();
    await reloadConfig();
    await loadAirports();
    await scan();
    if (!autostart) return;
    if (selectedDevice == null) {
      engine.note('自启动放弃：没扫到设备，不猜序列号');
      return;
    }
    engine.note('自启动：设备 $selectedDevice 就绪，按「开始」同一条路径启动');
    await start();
  }

  Future<void> reloadConfig() async {
    final r = await engine.request('config.load', {'instance': 1});
    config = ((r?['data']) as Map?)?.cast<String, Object?>() ?? {};
    _loaded = _snapshot(config);
    engine.setDeveloperMode(config['developer_mode_enabled'] == true);
    final s = seedNameFor(config['ui_seed']);
    if (s != null) seedName = s;
    final tm = config['theme_mode'];
    if (tm == 'light' || tm == 'dark' || tm == 'system') {
      themeMode = '$tm';
      if (tm != 'system') _explicitDark = tm == 'dark';
    } else {
      // 老配置只有 theme：按它落一档，别一上来就把用户的深浅色翻掉
      themeMode = config['theme'] == 'light' ? 'light' : 'dark';
      _explicitDark = themeMode == 'dark';
    }
    notifyListeners();
  }

  /// 取金币两档的冷却状态。坏文件也要落进 goldState：界面要能说「状态文件读不出」，
  /// 而不是拿着上一次的空 schema 一直讲「从未购买」——那是把故障说成没发生过。
  Future<void> refreshGoldState() async {
    final r = await engine.request('gold_shop.state');
    if (r != null) {
      goldState = r;
      notifyListeners();
    }
  }

  /// 已经处理过几次引擎切档事件。和 `state.airportSwitches` 比，就知道这条通知
  /// 是不是新的一次切档（通知会被别的字段重复投递，不能只判"有没有机场字段"）。
  int _seenSwitches = 0;

  void _onEngineState(EngineState s) {
    if (s.airportSwitches != _seenSwitches) {
      _seenSwitches = s.airportSwitches;
      unawaited(_syncAfterAirportSwitch(s.airport));
    }
    notifyListeners();
  }


  /// 轮转的只读快照（`runtime.status.rotation`）。桥没跑起来时是 null，
  /// 界面就照实说"还没数据"，不补 0 也不补 N/A —— 那会变成另一种假数。
  Map<String, Object?>? rotation;

  /// 机场档：`airports.json` 里每档的备注与覆盖键，和可覆盖键的白名单。
  ///
  /// 真源在桥（它才拿得住那个文件的路径），这里只是面板要显示的那一份快照 ——
  /// 所以只有 `loadAirports()` 和 `airports.put` 之后会更新，不自己算。
  Map<String, Object?> airportProfiles = {};

  /// 机场档的显示顺序，真源是 airports.json 的 `order`（桥侧给）。
  /// 建档追加末尾、手动重排、删档移除都写回它；引擎的轮转判定不看这一列。
  List<String> airportOrder = [];
  List<String> airportOverrideKeys = [];
  String? airportFileError;




  static String _effectiveWords(Map<String, Object?> r) {
    if (r['effective'] == 'live') return '已存，并已打到正在跑的引擎上';
    return '已存，下次切到该机场时生效';
  }




  /// 配置页当前在编辑哪一档机场。null = 「我的默认」。
  ///
  /// 只影响配置页控件的读写路由（scopeGet / scopeSetField）：设置页、轮转页与
  /// 快速抽屉永远走默认，不会因为有档被选中就改错层。
  String? profileScope;



  final Map<String, Object?> _scopeDirty = {};





  static String _codeLabel(String code) {
    final c = code.trim().toUpperCase();
    return '机场 $c';
  }

  /// 上一次从盘上读到的内容 —— saveConfig 用它算"到底哪些键是我改的"。
  ///
  /// 必须有这份基线：config.json 是 Tk 前端、这个前端、手改文件三方共用的，
  /// 而整份覆盖写等于"用我内存里的快照替全世界保存"。实测踩过两次：一个长跑实例
  /// 揣着 scanner=False 的旧快照，别人把文件改成 True 之后它某次保存又把 False 盖了
  /// 回去，于是 scan_and_process 直接短路、界面看起来"点了启动但完全没动作"；
  /// 同一个机制还把 thinking_mode 从 int 改回了字符串。
  Map<String, Object?> _loaded = {};

  /// 递归一层的快照：modules / category_selection 是 {key: bool} 子映射，
  /// 不复制出来就会和 config 指向同一个 Map，diff 永远相等。
  static Map<String, Object?> _snapshot(Map<String, Object?> src) {
    final out = <String, Object?>{};
    for (final e in src.entries) {
      final v = e.value;
      out[e.key] = v is Map
          ? Map<String, Object?>.from(v.cast<String, Object?>())
          : v;
    }
    return out;
  }

  /// 只挑出真正被改过的键。子映射再往下比一层，所以勾一个模块开关不会把
  /// 兄弟开关按旧值一起下发（桥那边是对称地按一层合并）。
  /// 只做新增/改值，不表达删除：合并路径删不掉键，而这两张子的键是固定枚举。
  Map<String, Object?> _dirtyPayload() {
    final out = <String, Object?>{};
    for (final e in config.entries) {
      final before = _loaded[e.key];
      final now = e.value;
      if (now is Map && before is Map) {
        final cur = now.cast<String, Object?>();
        final sub = <String, Object?>{};
        for (final s in cur.entries) {
          if (before[s.key] != s.value) sub[s.key] = s.value;
        }
        if (sub.isNotEmpty) out[e.key] = sub;
      } else if (before != now) {
        out[e.key] = now;
      }
    }
    return out;
  }

  Future<void> saveConfig() async {
    config['theme_mode'] = themeMode;
    config['theme'] = dark ? 'dark' : 'light'; // 老键：实际生效档
    final dirty = _dirtyPayload();
    if (dirty.isEmpty) {
      _status('没有改动需要保存');
      return;
    }
    busy = true;
    notifyListeners();
    final r = await engine.request('config.save', {
      'instance': 1,
      'data': dirty,
      'merge': true,
    });
    busy = false;
    notifyListeners();
    if (r?['error'] == null) {
      // 写成功才推进基线；失败时改动仍然脏着，下次保存还会带上
      _loaded = _snapshot(config);
      _status('已写入 ${dirty.length} 项',
          full: '已写入 ${dirty.length} 项 → ${r?['path']}');
    } else {
      _toast('保存失败：${r?['error']}');
    }
  }

  Future<void> scan() async {
    busy = true;
    notifyListeners();
    final r = await engine.request('device.scan');
    // 引擎侧 AdbController.scan_devices() 返回的就是序列号字符串数组，
    // 不是对象数组 —— UI 之前按 {'serial': ...} 解析，于是下拉框永远空着。
    devices = ((r?['devices']) as List?)?.map((e) => '$e').toList() ?? const [];
    busy = false;
    notifyListeners();
    if (devices.isEmpty) {
      _status('没扫到设备（MuMu 未启动时这是预期的）');
    } else if (pendingDevice != null) {
      // --device=<serial>：让真点击脚本能预选设备，不靠人肉点下拉框
      if (devices.contains(pendingDevice)) await connect(pendingDevice);
      pendingDevice = null;
    }
  }

  Future<void> connect(String? serial) async {
    selectedDevice = serial;
    notifyListeners();
    if (serial == null) return;
    final r = await engine.request('device.connect', {'serial': serial});
    if (r?['error'] == null) {
      _status('已指向 $serial');
    } else {
      _toast('连接失败：${r?['error']}');
    }
  }

  Future<void> start() async {
    busy = true;
    notifyListeners();
    final r = await engine.request('bot.start');
    busy = false;
    notifyListeners();
    if (r?['error'] != null || r?['message'] != null) {
      _toast('启动失败：${r?['message'] ?? r?['error']}');
    } else {
      _status('引擎已开始运行');
    }
  }

  Future<void> stop() async {
    await engine.request('bot.stop');
    notifyListeners();
    _status('已请求停止');
  }

  /// 关窗收尾：先让引擎自己停，再杀桥。
  ///
  /// 顺序不能反：`bot.stop()` 里会落当日 `woa_stats.csv` 并释放文件锁
  /// （Tk 就是靠这条，`gui_launcher.py:1244-1250` 的注释写的正是"原来这里只置
  /// running=False 而不调 stop()：当天统计不写 CSV，挂机七八小时直接关窗就全丢了"）。
  /// 直接 kill 桥进程等于跳过那一步。给 5 秒上限：桥卡住也不能拦住关窗。
  Future<void> shutdownForClose() async {
    if (engine.state.running) {
      try {
        await engine
            .request('bot.stop')
            .timeout(const Duration(seconds: 5), onTimeout: () => null);
      } catch (_) {}
    }
    await engine.stop();
  }

  Future<void> togglePause() async {
    await engine.request('bot.pause');
    notifyListeners();
  }

  void setField(String key, Object? v) {
    config[key] = v;
    _dirty.add(key);
    if (key == 'developer_mode_enabled') {
      engine.setDeveloperMode(v == true);
    }
    // 配置页改了主题/配色要立刻反映到界面，而不是等重启：这两个键同时也是
    // 标题栏那套控件的状态，必须双向对齐（否则两边各存一份、互相覆盖）
    if (key == 'theme_mode' && (v == 'light' || v == 'dark' || v == 'system')) {
      themeMode = v as String;
      if (v != 'system') _explicitDark = v == 'dark';
    }
    if (key == 'ui_seed') {
      final n = seedNameFor(v);
      if (n != null) seedName = n;
    }
    notifyListeners();
    // 改了就存（Tk 版在约 17 个事件上自动 save，不靠用户点按钮）。
    // 滑条已经改成"松手才 setField"，所以这里不再是为了吞掉拖动中的连续值，
    // 而是把一次操作里改到的多个键并成一批下发（400ms 够一次成对滑条的两端都落定）。
    _saveDebounce?.cancel();
    _saveDebounce = Timer(const Duration(milliseconds: 400), _flushConfig);
  }

  /// 这一批改过的键。落盘和"打到活引擎"要一起防抖：拖一次滑块会连着改十几个值，
  /// 每个都发一次 config.apply 既浪费也会在引擎日志里刷出一串重复行。
  final Set<String> _dirty = {};

  /// 先写盘，再把这批改动应用给**正在运行**的引擎。
  ///
  /// 只有 saveConfig 的话，运行中的引擎完全不知道配置变了 —— 就是"塔台自动续延
  /// 关不掉"的成因。反过来也不许假装：needs_restart / 引擎不读的键必须说出来。
  Future<void> _flushConfig() async {
    final keys = _dirty.toList();
    _dirty.clear();
    await saveConfig();
    if (keys.isEmpty) return;
    if (!engine.state.running) {
      // 以前这里是裸 return：界面既不弹条也不记一行，于是"改了没反应"无从分辨
      // 是防抖没跑、引擎没起、还是请求发出去被拒。
      engine.note('配置已写入（${keys.length} 项）；引擎未在运行，'
          '这些改动要下次启动才生效');
      return;
    }
    final r = await engine.request('config.apply', {
      'changes': {for (final k in keys) k: config[k]}
    });
    if (r == null) {
      engine.note('config.apply 没有回包（超时或通道断）：这 ${keys.length} 项改动'
          '只写进了配置，没送到引擎');
      return;
    }
    if (r['error'] != null) {
      engine.note('config.apply 被拒：${r['error']}');
      _toast('改动没送到引擎：${r['error']}');
      return;
    }
    if (r['deferred'] != null) {
      // 桥说它那边其实没在跑 —— 和界面显示的"引擎运行中"矛盾时，这条就是线索。
      engine.note('桥判定引擎未运行，改动 deferred：'
          '${(r['deferred'] as List).join('、')}');
      return;
    }
    final ap = ((r['applied'] as List?) ?? const []).map((e) => '$e').toList();
    final nr = (r['needs_restart'] as Map?)?.cast<String, Object?>() ?? {};
    final uk = ((r['unknown_key'] as List?) ?? const []).map((e) => '$e').toList();
    final er = (r['errors'] as Map?)?.cast<String, Object?>() ?? {};
    if (ap.isNotEmpty) {
      engine.note('已打到运行中的引擎：${ap.map(cfgLabel).join('、')}');
    }
    if (nr.isNotEmpty) {
      _status('${nr.keys.map(cfgLabel).join('、')}：要下次启动引擎才生效');
    }
    if (uk.isNotEmpty) {
      _status('${uk.map(cfgLabel).join('、')}：引擎不读这些，只写进配置');
    }
    if (er.isNotEmpty) {
      engine.note('应用失败：${er.entries.map((e) => '${cfgLabel(e.key)} ${e.value}').join('；')}');
      _toast('应用失败：${er.keys.map(cfgLabel).join('、')}');
    }
    // applied 不弹提示：引擎自己会打「>>> [配置] …」，而 saveConfig 已经发过
    // "已写入 N 项"，再来一条就是刷屏。但上面那一行 note 必须有，
    // 否则这条路径在界面上是隐形的。
  }

  Object? get(String key) => config.containsKey(key) ? config[key] : configDefaults[key];

  void _toast(String s) => onToast?.call(s);

  @override
  void dispose() {
    _coalesce?.cancel();
    _stats?.cancel();
    _saveDebounce?.cancel();
    _statusTimer?.cancel();
    engine.dispose();
    super.dispose();
  }
}

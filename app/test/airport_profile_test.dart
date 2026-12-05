import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

/// T9 后半：机场档面板。
///
/// 要钉住的四件事：
///   · 面板写的是**档**（airports.put），一条 config.save / config.apply 都不许多发 ——
///     配置真源只能有一份
///   · 措辞跟着桥的 `effective` 走：改当前档且引擎在跑 → live（已打到引擎上）；
///     改别的档 / 没在跑 → next_switch。两边都不许说错
///   · 可覆盖的键**由桥给**：桥多回一个界面上还没定义的键，那一行要露出来而不是静默消失
///   · 没覆盖的键显示"跟全局 + 全局那个值"，不是硬编一个 false
/// 桥侧 `OVERRIDE_KEYS` 的那 17 个键（配置档 beta 步 1 定的）。假桥拍快照时按这份来，
/// 和"面板这一轮渲染几行"分开 —— 两者混用会让假桥比真桥少拍 15 个键。
const _allOverrideKeys = [
  'bonus_staff', 'vehicle_buy', 'skip_staff', 'delay_bribe', 'random_task_order',
  'skip_unassigned', 'route_back_minutes', 'auto_delay_enabled', 'auto_delay_units',
  'category_processing_enabled', 'tower_open_stand_only', 'cancel_stand_filter',
  'no_takeoff_mode', 'no_takeoff_switch_interval', 'no_takeoff_logout_enabled',
  'no_takeoff_auto_logout_interval', 'standalone_logout_interval',
];

class _Fake extends EngineClient {
  _Fake();

  final calls = <MapEntry<String, Map<String, Object?>?>>[];
  final toasts = <String>[];
  Map<String, Object?> configData = {
    'auto_delay_enabled': false,
    'auto_delay_units': 3,
    'ui_seed': 0,
    'theme_mode': 'dark',
  };
  Map<String, Object?> profiles = {
    'ZRH': {
      'note': '苏黎世',
      'overrides': {'auto_delay_units': 4}  // enabled 故意不写：留给"跟全局"那一条断言
    },
    'HKG': {
      'note': '',
      'overrides': {'auto_delay_enabled': true}
    },
  };
  List<String> overrideKeys = const ['auto_delay_enabled', 'auto_delay_units'];

  /// 显示顺序的真源（airports.json 的 order）。默认给一个**不是字母序、也不是
  /// 当前档在前**的排列，这样"界面有没有偷偷 sort"一眼就能测出来。
  List<String> order = ['HKG', 'ZRH'];
  String? getFileError;
  Map<String, Object?>? lastPut;
  Map<String, Object?>? lastCreate;
  Map<String, Object?>? lastAlign;
  Map<String, Object?>? lastDelete;
  List<String>? lastReorder;
  List<String> lastRefused = const [];

  /// 桥的 `effective` 有两种：改当前档且引擎在跑 = live，否则 next_switch。
  /// 面板的措辞必须跟着它走，所以这里做成可设的，两个方向都要测。
  String putEffective = 'next_switch';
  int createKeys = 17;

  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    calls.add(MapEntry(method, params));
    if (method == 'config.load') {
      return {'path': 'fake/config.json', 'exists': true, 'data': configData};
    }
    if (method == 'config.save') {
      return {'path': 'fake/config.json', 'merged': true};
    }
    if (method == 'config.apply') {
      final ch = (params?['changes'] as Map?)?.keys.toList() ?? const [];
      return {'applied': ch, 'needs_restart': {}, 'unknown_key': [], 'errors': {}};
    }
    if (method == 'airports.get') {
      return {
        'current': state.airport,
        'order': order.where(profiles.containsKey).toList(),
        'override_keys': overrideKeys,
        'profiles': profiles,
        if (getFileError != null) 'error': getFileError,
      };
    }
    if (method == 'airports.delete') {
      // 真桥的口径：profiles 与 order 一起少掉它，current 不动；没建档就报 NO_PROFILE
      lastDelete = params;
      final code = '${params?['code']}'.toUpperCase();
      if (!profiles.containsKey(code)) {
        return {'error': '$code 还没有档，没东西可删', 'code': 'NO_PROFILE'};
      }
      final wasCurrent = state.airport == code;
      profiles = {
        for (final e in profiles.entries)
          if (e.key != code) e.key: e.value
      };
      order = order.where((c) => c != code).toList();
      return {
        'deleted': code,
        'was_current': wasCurrent,
        'order': order,
        'effective': wasCurrent ? 'reverted_to_default' : 'unchanged',
      };
    }
    if (method == 'airports.reorder') {
      // 必须是现有档的一个排列，否则整笔拒绝且 order 不变（真桥同款）
      final got = ((params?['order'] as List?) ?? const []).map((e) => '$e').toList();
      lastReorder = got;
      // 注意：Dart 的 Set == 是同一性比较，不是内容比较，所以这里逐项数。
      final uniq = got.toSet();
      final keys = profiles.keys.toSet();
      if (uniq.length != got.length ||
          uniq.length != keys.length ||
          !got.every(keys.contains)) {
        return {'error': 'order 必须是现有档的排列', 'code': 'BAD_ORDER'};
      }
      order = got;
      return {'order': order};
    }
    if (method == 'airports.put') {
      lastPut = params;
      final code = '${params?['code']}';
      final ov = (params?['overrides'] as Map?)?.cast<String, Object?>() ?? {};
      final prof = (profiles[code] as Map?)?.cast<String, Object?>() ?? {};
      prof['overrides'] = {...(prof['overrides'] as Map? ?? const {}), ...ov};
      if (params?['note'] != null) prof['note'] = params!['note'];
      profiles = {...profiles, code: prof};
      return {
        'saved': code,
        'overrides': prof['overrides'],
        'refused': lastRefused,
        'applied_now': putEffective == 'live',
        'effective': putEffective,
      };
    }
    if (method == 'airports.create') {
      // 建档取哪些值是桥侧的事（airports.create 只收 code）—— 这里断言的就是
      // "前端没把 overrides 自己拼一份塞过来"
      lastCreate = params;
      final code = '${params?['code']}';
      // 快照恒为整套白名单，和"面板这一轮渲染几行"无关：真桥那侧是 OVERRIDE_KEYS 17 个
      // 键全拍。用 overrideKeys 拼会拍成 2 个，那是假桥在骗人。
      final snap = <String, Object?>{
        for (final k in _allOverrideKeys.take(createKeys)) k: false,
      };
      profiles = {...profiles, code: {'note': '', 'overrides': snap}};
      return {
        'created': code,
        'replaced': false,
        'overrides': snap,
        'keys': snap.length,
        'applied_now': false,
        'effective': code == state.airport ? 'live' : 'next_switch',
      };
    }
    if (method == 'airports.align_default') {
      // 对齐 = 把这一档整套刷成"我的默认"的现值（重新快照），并回被刷掉的差异键
      lastAlign = params;
      final code = '${params?['code']}';
      final prof = (profiles[code] as Map?)?.cast<String, Object?>();
      if (prof == null) {
        return {'error': '$code 还没有档，没什么可对齐', 'code': 'NO_PROFILE'};
      }
      final old = (prof['overrides'] as Map?)?.cast<String, Object?>() ?? {};
      final changed = <String>[
        for (final k in overrideKeys)
          if (old.containsKey(k) && old[k] != configData[k]) k
      ];
      prof['overrides'] = {
        for (final k in overrideKeys) k: configData[k]
      };
      profiles = {...profiles, code: prof};
      return {
        'aligned': code,
        'overrides': prof['overrides'],
        'changed': changed,
        'applied_now': false,
        'effective': 'next_switch',
      };
    }
    return {'ok': true};
  }

  int count(String method) => calls.where((c) => c.key == method).length;
}

Future<(_Fake, AppModel)> boot(WidgetTester tester,
    {String? airport, List<String>? overrideKeys}) async {
  await tester.binding.setSurfaceSize(const Size(1180, 2600));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final e = _Fake();
  e.state.running = true;
  e.state.airport = airport;
  if (overrideKeys != null) e.overrideKeys = overrideKeys;
  final m = AppModel(fakeEngine: e);
  m.onToast = (s) => e.toasts.add(s);
  m.onStatus = (s) => e.toasts.add(s);
  m.expandGroup = '机场与轮转';
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pump();
  await m.reloadConfig();
  await m.loadAirports();
  m.setPage(1);
  await tester.pumpAndSettle();
  return (e, m);
}

/// 档内编辑改走页头选项卡（DEFER #2）：选中该档 + 展开「塔台与延迟」，
/// 之后配置页那枚开关就是档里的值。等防抖落盘用 settle。
Future<void> openScope(WidgetTester tester, AppModel m, String code) async {
  m.openGroups['塔台与延迟'] = true;
  final label = m.engine.state.airport == code ? '$code · 当前' : code;
  await tester.tap(find.text(label));
  await tester.pumpAndSettle();
}

/// testWidgets 在 FakeAsync 区里：防抖 Timer 只能靠 pump(duration) 拨假钟。
Future<void> flushScope(WidgetTester tester) async {
  await tester.pump(const Duration(milliseconds: 600));
  await tester.pump();
  await tester.pump();
}

void main() {
  testWidgets('顶栏选项卡按 airports.json 的 order 排，不偷偷 sort、也不把当前档顶到最前',
      (tester) async {
    final (_, m) = await boot(tester, airport: 'ZRH');
    // 假桥给的 order 是 ['HKG','ZRH']：字母序会是 HKG,ZRH 巧合一致，所以先看"当前档在前"这条
    // ——当前是 ZRH，若界面还在用旧的"当前档排最前"，顺序会变成 ZRH,HKG。
    expect(find.text('当前生效：ZRH 档（1 项和默认不同）'), findsOneWidget,
        reason: '状态行留在选项卡下面那一行，面板换成浮窗后不能丢');
    final chips = tester
        .widgetList<ChoiceChip>(find.byType(ChoiceChip))
        .map((c) => (c.label as Text).data ?? '')
        .toList();
    expect(chips.first, '默认', reason: '「默认」永远在第一位，它不是档（实得 $chips）');
    expect(chips.sublist(1), containsAllInOrder(['HKG', 'ZRH · 当前']),
        reason: '顺序必须照 order 走，当前档只加标记不换位置（实得 $chips）');
    expect(find.byKey(const ValueKey('airport-manage')), findsOneWidget,
        reason: '排序/删除收进铅笔浮窗');
    expect(find.byKey(const ValueKey('airport-create')), findsOneWidget,
        reason: '建档按钮常显（当前机场已建档也要能点）');
    expect(find.text('机场档'), findsNothing,
        reason: '正文底部那整块面板已按定稿删掉');
    m.dispose();
  });

  testWidgets('顶栏两枚图标钮成对：都是无边框图标钮、图标同尺寸、都没有文字',
      (tester) async {
    final (_, m) = await boot(tester, airport: 'ZRH');
    final manage = tester.widget<IconButton>(
        find.byKey(const ValueKey('airport-manage')));
    final create = tester.widget<IconButton>(
        find.byKey(const ValueKey('airport-create')));
    // 三个属性必须全拉平才算"风格统一"：类型、图标尺寸、有无文字
    expect(manage, isA<IconButton>(), reason: '管理钮已是无边框图标钮');
    expect(create, isA<IconButton>(),
        reason: '建档钮原来是有描边的 OutlinedButton.icon，与铅笔不是一套');
    expect((create.icon as Icon).size, (manage.icon as Icon).size,
        reason: '图标尺寸原来差 2px（18 vs 16），并排看得出');
    expect((create.icon as Icon).icon, Icons.add,
        reason: '加号=新建，与铅笔=编辑已有形成语义成对');
    expect(find.text('建档'), findsNothing,
        reason: '按定稿建档不再带文字，tooltip 是唯一说明来源');
    // 去文字后 tooltip 必须还在，否则两枚纯图标并排分不清哪个是哪个
    expect(create.tooltip, isNotNull);
    expect(create.tooltip, isNotEmpty);
    expect(manage.tooltip, isNotNull);
    m.dispose();
  });

  testWidgets('浮窗高度跟着行数走：2 行不该占满半屏', (tester) async {
    final (_, m) = await boot(tester, airport: 'ZRH');
    await tester.tap(find.byKey(const ValueKey('airport-manage')));
    await tester.pumpAndSettle();
    final rows = find.descendant(
        of: find.byType(Dialog), matching: find.byType(ListTile));
    expect(rows, findsNWidgets(2), reason: '假桥只给了两档');
    // Dialog 自己的 RenderBox 是铺满全屏的 Align，量它只会得到视口高。
    // 要量内容真正占的那一块：标题到「关闭」之间。
    final top = tester.getTopLeft(find.text('管理机场档')).dy;
    final bottom = tester.getBottomLeft(find.text('关闭')).dy;
    final contentHeight = bottom - top;
    // 原来套 Expanded + 固定 maxHeight 520，两行也占满半屏；现在必须明显矮于 520
    expect(contentHeight, lessThan(300),
        reason: '两行数据不该撑到 520 高（实得 ${contentHeight.toStringAsFixed(0)}）');
    // 「当前生效」那行已按定稿从浮窗里删掉（顶栏已有同一句）
    expect(
        find.descendant(
            of: find.byType(Dialog),
            matching: find.textContaining('当前生效：')),
        findsNothing,
        reason: '浮窗里不再重复顶栏那句话');
    m.dispose();
  });

  testWidgets('拨一档的覆盖开关：只发 airports.put，一条配置写盘都不许多发',
      (tester) async {
    final (e, m) = await boot(tester, airport: 'HKG');
    await openScope(tester, m, 'HKG');
    final saves = e.count('config.save'), applies = e.count('config.apply');
    final sw = find.byKey(const ValueKey('switch:auto_delay_enabled'));
    expect(sw, findsOneWidget, reason: '找不到这枚开关，后面的断言全是假的');
    expect(tester.widget<SwitchListTile>(sw).value, isTrue,
        reason: '作用域下开关要显档里的值（HKG 档存的是 true）');
    await tester.tap(sw);
    await flushScope(tester);

    expect(e.lastPut?['code'], 'HKG');
    // HKG 档里存的是 true，所以拨一下交出去的是 false —— 断言值本身而不是"变了吗"，
    // 才拦得住"把全局值当档里的值发出去"这种写法
    expect((e.lastPut?['overrides'] as Map?)?['auto_delay_enabled'], isFalse,
        reason: 'HKG 档原本写的是 true，拨一下要发 false（实得 ${e.lastPut}）');
    expect(e.count('config.save'), saves,
        reason: '机场档是另一份文件，走 config.save 就是开了第二套配置真源');
    expect(e.count('config.apply'), applies,
        reason: '这一档的覆盖键不该在此刻打到引擎上');
    m.dispose();
  });

  testWidgets('措辞跟着桥走（一）：桥说 next_switch，界面就不许说已生效', (tester) async {
    final (e, m) = await boot(tester, airport: 'HKG');
    e.putEffective = 'next_switch';
    await openScope(tester, m, 'HKG');
    await tester.tap(find.byKey(const ValueKey('switch:auto_delay_enabled')));
    await flushScope(tester);
    expect(e.toasts.any((t) => t.contains('机场 HKG') && t.contains('下次切到该机场时生效')),
        isTrue,
        reason: '要照实说下一次才生效（toast：${e.toasts.join(" | ")}）');
    expect(e.toasts.any((t) => t.contains('已打到正在跑的引擎上')), isFalse,
        reason: '桥没打到活对象时这么说就是假话');
    m.dispose();
  });

  testWidgets('措辞跟着桥走（二）：改的是当前档、桥回 live，界面要说已生效', (tester) async {
    final (e, m) = await boot(tester, airport: 'HKG');
    e.putEffective = 'live';
    await openScope(tester, m, 'HKG');
    await tester.tap(find.byKey(const ValueKey('switch:auto_delay_enabled')));
    await flushScope(tester);
    expect(e.toasts.any((t) => t.contains('已打到正在跑的引擎上')), isTrue,
        reason: '步 3 之后改当前档是当场生效的，还写"下次切进来"就是把话说小了'
            '（${e.toasts.join(" | ")}）');
    expect(e.toasts.any((t) => t.contains('下次切到该机场时生效')), isFalse);
    m.dispose();
  });

  testWidgets('桥说存不进去的键，界面要把它点名出来（用配置页同一个标签）',
      (tester) async {
    final (e, m) = await boot(tester, airport: 'HKG');
    e.lastRefused = const ['auto_delay_units'];
    await openScope(tester, m, 'HKG');
    await tester.tap(find.byKey(const ValueKey('switch:auto_delay_enabled')));
    await flushScope(tester);
    expect(e.toasts.any((t) => t.contains('机场档不管') && t.contains('续延档位')), isTrue,
        reason: 'refused 要说清是哪一项（标签取 cfgLabel），否则用户只看到一个没反应的开关'
            '（${e.toasts.join(" | ")}）');
    m.dispose();
  });

  testWidgets('可覆盖的键由桥给：桥多回一个界面不认识的键，那一行要露出来而不是消失',
      (tester) async {
    final (_, m) = await boot(tester, airport: 'HKG',
        overrideKeys: const ['auto_delay_enabled', 'no_such_key_on_purpose']);
    expect(find.textContaining('no_such_key_on_purpose'), findsOneWidget,
        reason: '桥说有这一项而配置页没有定义时，宁可点名说出来 —— 静默少一项等于'
            '"桥说能存、界面看不见"（面板换成浮窗后这行留在顶栏下方）');
    m.dispose();
  });

  testWidgets('这一档里编辑不了的项（勾选项那类）要说不，而不是硬塞一个数字框',
      (tester) async {
    // category_selection 在配置页是有定义的（Kind.cats 那张勾选项表），但面板没有
    // 那种控件的形态：给它一个整数框就会存出引擎不认的值。
    final (e, m) = await boot(tester,
        airport: 'HKG', overrideKeys: const ['category_selection']);
    expect(find.textContaining('还编辑不了这种项'), findsNothing,
        reason: '整页作用域后所有种类都能在配置页编辑，这句旧话不许再出现');
    await openScope(tester, m, 'HKG');
    m.openGroups['按类别处理'] = true;
    m.notifyListeners();   // 直接改 openGroups 不会通知，组不会展开
    // 三个组同时展开会超出 boot 的 2600 视口，ListView 懒构建拿不到勾选项
    await tester.binding.setSurfaceSize(const Size(1180, 6000));
    await tester.pumpAndSettle();
    expect(e.count('airports.put'), 0, reason: '没编辑之前一个字都不该写进档');
    expect(
        tester.widget<FilterChip>(find.byType(FilterChip).first).onSelected,
        isNotNull,
        reason: '勾选项在作用域下要真能改（旧面板只能说编辑不了）');
    m.dispose();
  });

  testWidgets('顶部只说一次来源：「当前生效：X 档（N 项和默认不同）」', (tester) async {
    final (_, m) = await boot(tester, airport: 'ZRH');
    // ZRH 档写了 auto_delay_units=4 而全局是 3 → 差 1 项；auto_delay_enabled 档里没有，
    // 按回落全局处理，不算差异
    expect(find.text('当前生效：ZRH 档（1 项和默认不同）'), findsOneWidget);
    m.dispose();
  });

  testWidgets('认到机场但没建档 → 说"当前生效：默认"，不是空白', (tester) async {
    final (_, m) = await boot(tester, airport: 'BRI');
    expect(find.textContaining('当前生效：默认（BRI 没建档）'), findsOneWidget);
    m.dispose();
  });

  testWidgets('反向：逐项的「跟全局 / 这一档」标签不做（规格 §2.2）', (tester) async {
    final (_, m) = await boot(tester, airport: 'ZRH');
    expect(find.text('跟全局'), findsNothing,
        reason: '档是整套快照，"这一项是谁的值"没有行为后果；标出来反而暗示这里能取消覆盖');
    expect(find.text('这一档'), findsNothing);
    // 来源信息只在顶部那一行说一次
    expect(find.textContaining('当前生效：'), findsOneWidget);
    m.dispose();
  });

  testWidgets('浮窗里删一档：第一次点只上膛不发 RPC，第二次点才发 airports.delete',
      (tester) async {
    final (e, m) = await boot(tester, airport: 'ZRH');
    await tester.tap(find.byKey(const ValueKey('airport-manage')));
    await tester.pumpAndSettle();
    expect(find.text('管理机场档'), findsOneWidget);
    expect(find.byKey(const ValueKey('airport-row-HKG')), findsOneWidget);
    expect(find.byKey(const ValueKey('airport-del-HKG')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('airport-del-HKG')));
    await tester.pumpAndSettle();
    // 上膛状态：浮窗底部要说清后果，但一个字节都不许写盘
    expect(find.textContaining('再点一次删除'), findsOneWidget,
        reason: '第一次点必须在浮窗里说清后果（弹框已按定稿去掉）');
    // HKG 不是当前档，所以那句"回退默认"不该出现 —— 只有删的正是当前档才要说
    expect(find.textContaining('这个机场正是当前生效的那一档'), findsNothing,
        reason: '删别的档不该吓唬用户说会回退默认');
    expect(e.count('airports.delete'), 0, reason: '第一次点不许已经写盘');
    await tester.tap(find.byKey(const ValueKey('airport-del-HKG')));
    await tester.pumpAndSettle();
    expect(e.count('airports.delete'), 1, reason: '第二次点才发 RPC');
    expect(e.lastDelete?['code'], 'HKG');
    expect(find.byKey(const ValueKey('airport-row-HKG')), findsNothing,
        reason: '删完这一行要当场不见（浮窗读的是重读后的表）');
    expect(find.text('HKG'), findsNothing,
        reason: '顶栏选项卡也要跟着少掉 HKG');
    m.dispose();
  });

  testWidgets('上膛后点别的删除钮：待确认项换人，一次只有一个红钮', (tester) async {
    final (e, m) = await boot(tester, airport: 'ZRH');
    await tester.tap(find.byKey(const ValueKey('airport-manage')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('airport-del-HKG')));
    await tester.pumpAndSettle();
    expect(find.textContaining('再点一次删除'), findsOneWidget);
    // 改主意去点 ZRH 的：HKG 的红色必须撤掉，否则两个红钮同时亮着分不清会删哪个
    await tester.tap(find.byKey(const ValueKey('airport-del-ZRH')));
    await tester.pumpAndSettle();
    expect(find.textContaining('这个机场正是当前生效的那一档'), findsOneWidget,
        reason: '现在待确认的是 ZRH（当前档），说明要跟着换成它那一句');
    expect(find.textContaining('档里那些值不再单独生效'), findsNothing,
        reason: 'HKG 的说明必须撤掉，只留一个待确认项');
    expect(e.count('airports.delete'), 0, reason: '换人时也不许写盘');
    m.dispose();
  });

  testWidgets('删除钮平时不是红色：整屏唯一的彩色元素不该是 5 个红点', (tester) async {
    final (e, m) = await boot(tester, airport: 'ZRH');
    await tester.tap(find.byKey(const ValueKey('airport-manage')));
    await tester.pumpAndSettle();
    final cs = Theme.of(tester.element(find.text('管理机场档'))).colorScheme;
    final before = tester.widget<IconButton>(
        find.byKey(const ValueKey('airport-del-HKG'))).icon as Icon;
    expect(before.color, cs.onSurfaceVariant,
        reason: '平时必须中性色，红色留给真正要按的那一刻');
    await tester.tap(find.byKey(const ValueKey('airport-del-HKG')));
    await tester.pumpAndSettle();
    final armed = tester.widget<IconButton>(
        find.byKey(const ValueKey('airport-del-HKG'))).icon as Icon;
    expect(armed.color, cs.error, reason: '上膛后必须变红');
    m.dispose();
  });

  testWidgets('删的正是当前生效那档：浮窗里要把「回退默认」说到', (tester) async {
    final (e, m) = await boot(tester, airport: 'ZRH');
    await tester.tap(find.byKey(const ValueKey('airport-manage')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('airport-del-ZRH')));
    await tester.pumpAndSettle();
    expect(find.textContaining('这个机场正是当前生效的那一档'), findsOneWidget,
        reason: '删当前档的后果是"这个机场改走我的默认"，不写出来用户以为机场被切走了');
    expect(find.textContaining('识别到的机场不变'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('airport-del-ZRH')));
    await tester.pumpAndSettle();
    expect(e.toasts.any((t) => t.contains('ZRH 档已删除') && t.contains('走「我的默认」')),
        isTrue, reason: '删完的 toast 要重申一次回退（实得 ${e.toasts.join(" | ")}）');
    await tester.tap(find.text('关闭'));
    await tester.pumpAndSettle();
    expect(find.textContaining('当前生效：默认（ZRH 没建档）'), findsOneWidget,
        reason: '顶栏状态行要立刻改口，不能还说 ZRH 档');
    m.dispose();
  });

  testWidgets('排序写回 order：顶栏顺序跟着变，且只发 airports.reorder',
      (tester) async {
    final (e, m) = await boot(tester, airport: 'ZRH');
    expect(m.airportOrder, ['HKG', 'ZRH'], reason: '假桥的 order 刻意不是字母序');
    await m.reorderAirports(['ZRH', 'HKG']);
    await tester.pumpAndSettle();
    expect(e.lastReorder, ['ZRH', 'HKG']);
    expect(m.airportOrder, ['ZRH', 'HKG']);
    final chips = tester
        .widgetList<ChoiceChip>(find.byType(ChoiceChip))
        .map((c) => (c.label as Text).data ?? '')
        .toList();
    expect(chips.sublist(1), containsAllInOrder(['ZRH · 当前', 'HKG']),
        reason: '顶栏照新 order 渲染（实得 $chips）');
    expect(e.count('airports.put'), 0, reason: '排序不是改档内容，不该发 put');
    expect(e.count('config.save'), 0, reason: '更不该碰 config.save');
    m.dispose();
  });

  testWidgets('排错了要能退回：桥拒非法排列时界面不能停在"拖好了"的假象上',
      (tester) async {
    final (e, m) = await boot(tester, airport: 'ZRH');
    e.order = ['HKG', 'ZRH'];
    await m.loadAirports();
    await m.reorderAirports(['ZRH', 'NOPE']);   // 不是现有档的排列
    await tester.pumpAndSettle();
    expect(e.toasts.any((t) => t.contains('排序没存住')), isTrue,
        reason: '要说话（实得 ${e.toasts.join(" | ")}）');
    expect(m.airportOrder, ['HKG', 'ZRH'], reason: '被拒之后要退回桥那一份真值');
    m.dispose();
  });

  testWidgets('建档：入口常显、只发 code、建完直接进这一档编辑', (tester) async {
    final (e, m) = await boot(tester, airport: 'BRI');
    final btn = find.byKey(const ValueKey('airport-create'));
    expect(btn, findsOneWidget, reason: '建档按钮常显，不挑"当前机场有没有档"');
    await tester.tap(btn);
    await tester.pumpAndSettle();
    expect(find.text('新建一档'), findsOneWidget);
    // 当前机场 BRI 还没建档 → 预填 BRI（定稿的预填规则）
    final field = find.byKey(const ValueKey('airport-code-field'));
    expect(tester.widget<TextField>(field).controller!.text, 'BRI',
        reason: '没建档时预填当前码，省一次手打');
    // 码不合法时确认键必须按不动，别把 'BR' 发给桥
    await tester.enterText(field, 'BR');
    await tester.pump();
    expect(tester.widget<FilledButton>(
        find.byKey(const ValueKey('airport-create-confirm'))).onPressed, isNull,
        reason: '两字母不该能提交');
    await tester.enterText(field, 'pvg');
    await tester.pump();
    expect(tester.widget<FilledButton>(
        find.byKey(const ValueKey('airport-create-confirm'))).onPressed, isNotNull,
        reason: '小写要吃得下（提交时 upper）');
    await tester.tap(find.byKey(const ValueKey('airport-create-confirm')));
    await tester.pumpAndSettle();
    expect(e.lastCreate?['code'], 'PVG',
        reason: '小写填进去要按大写交出去，档名只有一份口径（实得 ${e.lastCreate}）');
    expect(e.lastCreate?.containsKey('overrides'), isFalse,
        reason: '前端不许自己拼一份 overrides 塞过去 —— 取哪些值、按什么口径算是桥侧的事实，'
            '抄一份就会和 OVERRIDE_KEYS 分家');
    expect(e.count('airports.put'), 0, reason: '建档走 create，不是拿 put 凑');
    expect(m.profileScope, 'PVG', reason: '建完直接进这一档编辑，不用再点一次选项卡');
    expect(find.textContaining('正在编辑 PVG 档'), findsOneWidget);
    expect(e.toasts.any((t) => t.contains('复制了 17 项') && t.contains('以后你改默认，不会影响这一份')),
        isTrue,
        reason: '建完的 toast 要把"独立演化"再说一遍（${e.toasts.join(" | ")}）');
    m.dispose();
  });

  testWidgets('建档：当前机场已经有档时不留预填，免得看起来只能给当前机场建',
      (tester) async {
    final (e, m) = await boot(tester, airport: 'ZRH');
    await tester.tap(find.byKey(const ValueKey('airport-create')));
    await tester.pumpAndSettle();
    final field = find.byKey(const ValueKey('airport-code-field'));
    expect(tester.widget<TextField>(field).controller!.text, isEmpty,
        reason: 'ZRH 已建档，就该留空让用户填别的码');
    expect(tester.widget<FilledButton>(
        find.byKey(const ValueKey('airport-create-confirm'))).onPressed, isNull,
        reason: '空码不能提交');
    m.dispose();
  });

  testWidgets('切档事件之后档位表要重读：否则面板停在旧档上', (tester) async {
    final (e, m) = await boot(tester, airport: 'ZRH');
    final before = e.count('airports.get');
    e.state.airport = 'HKG';
    e.state.airportSwitches++;
    e.emitState();
    await tester.pump(const Duration(milliseconds: 600));
    await tester.pumpAndSettle();
    expect(e.count('airports.get'), greaterThan(before),
        reason: '切档要把 airports.json 重读一次，不然面板显示的还是上一档的覆盖键');
    expect(find.text('当前生效：HKG 档（1 项和默认不同）'), findsOneWidget);
    m.dispose();
  });

  testWidgets('档文件读不动时要在面板上说出来，而不是显示一张空表', (tester) async {
    final e0 = _Fake();
    await tester.binding.setSurfaceSize(const Size(1180, 2600));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    e0.state.running = true;
    e0.state.airport = 'ZRH';
    e0.getFileError = 'JSONDecodeError: Expecting property name';
    final m = AppModel(fakeEngine: e0);
    m.onToast = (s) => e0.toasts.add(s);
    m.onStatus = (s) => e0.toasts.add(s);
    m.expandGroup = '机场与轮转';
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pump();
    await m.reloadConfig();
    await m.loadAirports();
    m.setPage(1);
    await tester.pumpAndSettle();
    expect(find.textContaining('档文件读不太动'), findsOneWidget,
        reason: '坏文件必须看得见原因 —— 报"没配过档"会把人引到完全错误的方向');
    m.dispose();
  });
}

// DEFER #2：配置页右上机场选项卡决定整页作用域（不碰设备、不写盘）。
//
// 证五件事：
// 1) 作用域取值：档里优先它那份快照，键缺失回落默认；非覆盖键永远读默认；
// 2) 作用域写入：覆盖键合批发 airports.put（合并既有覆盖），**不发** config.save；
// 3) 非覆盖键在作用域下回落默认路径（设置页/轮转页复用 setter 靠这条兜底）；
// 4) 切选项卡时在途改动落回**原**档，不串档；
// 5) 界面：选项卡选中后覆盖键显示档里的值、通用项开关置禁用态（点了不改值）。
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';

class _FakeEngine extends EngineClient {
  _FakeEngine();

  final calls = <MapEntry<String, Map<String, Object?>?>>[];

  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    calls.add(MapEntry(method, params));
    if (method == 'config.save') return {'path': 'fake/config.json'};
    if (method == 'config.apply') return {'applied': []};
    if (method == 'airports.put') return {'effective': 'next_switch'};
    return {'ok': true};
  }

  List<Map<String, Object?>?> puts(String code) => [
        for (final c in calls)
          if (c.key == 'airports.put' && c.value?['code'] == code) c.value
      ];
}

Future<void> settle() async {
  await Future<void>.delayed(const Duration(milliseconds: 1100));
  await Future<void>.delayed(const Duration(milliseconds: 200));
}

/// testWidgets 跑在 FakeAsync 区里：真挂钟的 Future.delayed 永远等不到，
/// 防抖 Timer 只能靠 pump(duration) 拨假钟推进，再 pump 两次flush 微任务。
Future<void> flushScope(WidgetTester tester) async {
  await tester.pump(const Duration(milliseconds: 600));
  await tester.pump();
  await tester.pump();
}

void main() {
  late _FakeEngine fake;
  late AppModel m;

  setUp(() {
    fake = _FakeEngine();
    m = AppModel(fakeEngine: fake);
    m.onToast = (_) {};
    m.config = {
      'bonus_staff': false,
      'anti_stuck_enabled': true,
      'anti_stuck_threshold': 6,
    };
    m.airportOverrideKeys = ['bonus_staff', 'no_takeoff_mode'];
    m.airportProfiles = {
      'ZRH': {
        'note': '',
        'overrides': {'bonus_staff': true}
      },
      'INN': {'note': '', 'overrides': <String, Object?>{}},
    };
  });
  tearDown(() => m.dispose());

  test('作用域取值：档优先、缺键回落、非覆盖键读默认', () {
    expect(m.scopeGet('bonus_staff'), false, reason: '没选档时就是默认');
    m.profileScope = 'ZRH';
    expect(m.scopeGet('bonus_staff'), true, reason: '档里的快照值要赢');
    expect(m.scopeGet('anti_stuck_enabled'), true,
        reason: '通用项不许被档"读"走');
    m.profileScope = 'INN';
    expect(m.scopeGet('bonus_staff'), false,
        reason: '档里没这个键（老档/新键）要回落默认，不补假值');
  });

  test('作用域写入：合批发 airports.put，且不碰 config.save', () async {
    m.profileScope = 'ZRH';
    m.scopeSetField('bonus_staff', false);
    await settle();
    final puts = fake.puts('ZRH');
    expect(puts.length, 1, reason: '一次改动只该发一次 put');
    expect(puts.first?['overrides'], {'bonus_staff': false},
        reason: '合并既有覆盖后整份交回，桥侧按快照存');
    expect(fake.calls.map((c) => c.key), isNot(contains('config.save')),
        reason: '档内改动写进 config.json 就是改错层');
  });

  test('非覆盖键在作用域下回落默认路径', () async {
    m.profileScope = 'ZRH';
    m.scopeSetField('anti_stuck_threshold', 9);
    await settle();
    expect(fake.puts('ZRH'), isEmpty, reason: '通用项不许进档');
    expect(fake.calls.map((c) => c.key), contains('config.save'));
    expect(m.config['anti_stuck_threshold'], 9);
  });

  test('切选项卡：在途改动落回原档，不串档', () async {
    m.profileScope = 'ZRH';
    m.scopeSetField('bonus_staff', false);   // 还在 400ms 防抖里
    await m.setProfileScope('INN');
    await settle();
    expect(fake.puts('ZRH').length, 1, reason: '在途那笔要落回 ZRH');
    expect(fake.puts('INN'), isEmpty, reason: '不许串到新档');
    expect(m.profileScope, 'INN');
  });

  testWidgets('选项卡选中后：覆盖键显档里的值、通用项禁用', (tester) async {
    await tester.binding.setSurfaceSize(const Size(1180, 2600));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    m.openGroups['任务与航线'] = true;
    m.openGroups['按类别处理'] = true;
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pump();
    m.setPage(navIndexOf('配置'));
    await tester.pumpAndSettle();

    expect(find.text('默认'), findsWidgets);
    expect(find.text('ZRH'), findsWidgets, reason: '已建的档要出现在选项卡里');
    // 默认作用域：开关跟 config 走
    expect(
        tester
            .widget<SwitchListTile>(
                find.byKey(const ValueKey('switch:bonus_staff')))
            .value,
        false);

    await tester.tap(find.text('ZRH').first);
    await tester.pumpAndSettle();
    expect(m.profileScope, 'ZRH');
    expect(
        tester
            .widget<SwitchListTile>(
                find.byKey(const ValueKey('switch:bonus_staff')))
            .value,
        true,
        reason: '整页作用域：开关要显档里的值');
    // 通用项禁用要在配置页验：2d_mode 不在机场覆盖白名单里
    final locked = tester
        .widget<SwitchListTile>(
            find.byKey(const ValueKey('switch:2d_mode')))
        .onChanged;
    expect(locked, isNull, reason: '通用项在档作用域下必须禁用');

    // 点禁用开关：值不许变
    await tester.tap(find.byKey(const ValueKey('switch:2d_mode')));
    await tester.pump();
    expect(m.config['2d_mode'], isNot(false));

    // 关掉档里的覆盖键：put 去 ZRH，config 不动
    await tester.tap(find.byKey(const ValueKey('switch:bonus_staff')));
    await flushScope(tester);
    expect(fake.puts('ZRH').length, 1);
    expect(fake.puts('ZRH').first?['overrides'], {'bonus_staff': false});
    expect(m.config['bonus_staff'], false, reason: '默认层不许被档内操作改到');
    // 档内保存会发一条 3s 底栏消息，泵掉它，别让测试带着未决计时器收摊
    await tester.pump(const Duration(seconds: 3));
  });

  // 回归：dependsOn 门必须跟被依赖项走同一作用域。
  // 症状（用户报的 bug）：HKG 档把「塔台自动续延」开着，下面「续延档位」却灰着拖不动。
  // 根因：_gated 用 m.get(dependsOn) 读默认档的 false，而开关读的是 HKG 档的 true。
  testWidgets('dependsOn 跟档作用域：档里开关开着，依赖项就不该被灰', (tester) async {
    await tester.binding.setSurfaceSize(const Size(1180, 2600));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    // 默认层：续延关；HKG 档：续延开。两个键都是可覆盖键。
    m.config['auto_delay_enabled'] = false;
    m.config['auto_delay_units'] = 3;
    m.airportOverrideKeys = ['auto_delay_enabled', 'auto_delay_units'];
    m.airportProfiles = {
      'HKG': {
        'note': '',
        'overrides': {'auto_delay_enabled': true}
      },
    };
    m.openGroups['塔台与延迟'] = true;
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pump();
    m.setPage(navIndexOf('配置'));
    await tester.pumpAndSettle();

    const gate = '需先开启「塔台自动续延」';
    // 反向基线：默认档 auto_delay_enabled=false → 档位该被 dependsOn 门灰掉。
    expect(find.byTooltip(gate), findsWidgets,
        reason: '默认档续延关着，档位就该灰（这条若挂说明门整个失效）');

    // 切到 HKG 档：档里续延=true，同一依赖项必须解除灰态。
    await tester.tap(find.text('HKG').first);
    await tester.pumpAndSettle();
    expect(m.profileScope, 'HKG');
    expect(
        tester
            .widget<SwitchListTile>(
                find.byKey(const ValueKey('switch:auto_delay_enabled')))
            .value,
        true,
        reason: '开关要显 HKG 档的值（开着）');
    expect(find.byTooltip(gate), findsNothing,
        reason: '修前会 FAIL：dependsOn 读默认档 false，把 HKG 里该亮的档位灰了');
  });
}

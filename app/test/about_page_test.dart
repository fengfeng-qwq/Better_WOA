import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:woa_better/about_notices.dart';
import 'package:woa_better/copy.dart';
import 'package:woa_better/main.dart';
import 'package:woa_better/protocol/engine_client.dart';
import 'package:woa_better/version.dart';

/// 关于页的验收：内容块、开发者门控，以及外链真的走 url_launcher。
///
/// 「检查更新」那一项最容易假绿：只断言"关着时看不见"，那把条件恒写成 false 也能过。
/// 所以这里对三个状态各打一遍（普通 / 仅开发者 / 开发者+开关），外链则拦下
/// method channel 看真发了什么 URL —— 断成"点了不抛"是查不出没接上的。

class _Quiet extends EngineClient {
  @override
  Future<Map<String, Object?>?> request(String method,
      [Map<String, Object?>? params]) async {
    if (method == 'config.load') return {'data': {}};
    if (method == 'runtime.stats') return {'ok': true};
    if (method == 'runtime.status') return {'rotation': null};
    return {'ok': true};
  }
}

Future<AppModel> openAbout(WidgetTester tester, Map<String, Object?> config) async {
  await tester.binding.setSurfaceSize(const Size(1180, 1400));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final m = AppModel(fakeEngine: _Quiet());
  m.config = config;
  await tester.pumpWidget(WoaRoot(model: m));
  await tester.pump();
  m.setPage(navIndexOf('设置'));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const ValueKey('settings-row:关于')));
  await tester.pumpAndSettle();
  return m;
}

void main() {
  testWidgets('入口行在设置主页，点进去是专用子页而不是配置组', (tester) async {
    final m = await openAbout(tester, {});
    expect(find.text(kAboutSub), findsNothing,
        reason: '副标题只属于入口行，子页里再念一遍就是重复');
    expect(find.byKey(const ValueKey('settings-group-card')), findsNothing,
        reason: '关于页不该复用配置组的卡片容器');
    expect(find.text(kAboutTitle), findsOneWidget, reason: '子页页头缺标题');
    m.dispose();
  });

  testWidgets('版本、许可与三条外链在本体；署名明细搬进了子页', (tester) async {
    final m = await openAbout(tester, {});

    expect(find.text(versionLine(appVersion, appGitSha)), findsOneWidget);
    expect(find.text(kAboutLicenseBadge), findsOneWidget);
    expect(find.text(kAboutOwnLicense), findsOneWidget);

    expect(find.byKey(ValueKey('about-link:$kRepoUrl')), findsOneWidget);
    expect(find.byKey(ValueKey('about-link:$kIssuesUrl')), findsOneWidget);
    // 清单外链跟着署名走：本体再留一条就是两个入口指同一件事
    expect(find.byKey(ValueKey('about-link:$kNoticesUrl')), findsNothing,
        reason: '「第三方清单」外链该在署名子页里');
    // 仓库将来会公开：界面上不许出现群号那类私人渠道
    expect(find.textContaining('QQ'), findsNothing);

    // 明细必须只在子页里：本体重出一次就是"没搬干净"
    expect(find.byKey(const ValueKey('about-row:notices')), findsOneWidget);
    for (final n in aboutNotices) {
      expect(find.text(n.line), findsNothing, reason: '摘要还留在关于页本体：${n.name}');
    }
    for (final f in aboutCopiedFiles) {
      expect(find.text(f), findsNothing, reason: '复制文件名还留在关于页本体：$f');
    }
    m.dispose();
  });

  testWidgets('入口行点进署名子页，返回回本体', (tester) async {
    final m = await openAbout(tester, {});

    await tester.tap(find.byKey(const ValueKey('about-row:notices')));
    await tester.pumpAndSettle();
    expect(find.byType(ThirdPartyNoticesPage), findsOneWidget);
    expect(find.byKey(const ValueKey('about-back')), findsOneWidget);
    // 标题常量在入口行与页头各用一次（死文案闸要求 ≥2 次引用）
    expect(find.text(kAboutNoticesTitle), findsOneWidget,
        reason: '子页页头只该有一个标题');

    // 摘要条数从数据表实算，不手抄 —— 手抄的那份会在加来源时悄悄失效
    expect(aboutNotices.length, 5, reason: 'THIRD_PARTY_NOTICES.md 是五节');
    for (final n in aboutNotices) {
      expect(find.text(n.line), findsOneWidget, reason: '缺来源摘要：${n.name}');
    }
    expect(aboutCopiedFiles.length, 3, reason: 'GPL 复制代码是三个文件');
    for (final f in aboutCopiedFiles) {
      expect(find.text(f), findsOneWidget, reason: '缺复制文件署名：$f');
    }
    expect(find.text(kAboutNoticesFull), findsOneWidget);
    expect(find.byKey(ValueKey('about-link:$kNoticesUrl')), findsOneWidget,
        reason: '清单外链必须真的在子页里');
    // 仓库与反馈那两条是本体的事
    expect(find.byKey(ValueKey('about-link:$kRepoUrl')), findsNothing);

    await tester.tap(find.byKey(const ValueKey('about-back')));
    await tester.pumpAndSettle();
    expect(find.byType(ThirdPartyNoticesPage), findsNothing);
    expect(find.byKey(const ValueKey('about-row:notices')), findsOneWidget);
    m.dispose();
  });

  testWidgets('「检查更新」三态：普通用户看不见，开发者默认也没有，开了才有', (tester) async {
    final plain = await openAbout(tester, {});
    expect(find.byKey(const ValueKey('about-check-update')), findsNothing,
        reason: '普通用户不该看到任何更新入口');
    plain.dispose();
    await tester.pumpWidget(const SizedBox());

    final dev = await openAbout(tester, {'developer_mode_enabled': true});
    expect(find.byKey(const ValueKey('about-check-update')), findsNothing,
        reason: '开发者模式本身不足以显示，单独的开关默认是关的');
    dev.dispose();
    await tester.pumpWidget(const SizedBox());

    final on = await openAbout(tester, {
      'developer_mode_enabled': true,
      'developer_show_check_update': true,
    });
    expect(find.byKey(const ValueKey('about-check-update')), findsOneWidget);
    expect(find.text(kAboutCheckUpdate), findsOneWidget);
    on.dispose();
  });

  testWidgets('外链与「检查更新」都真把 URL 交给 url_launcher，不联网', (tester) async {
    final calls = <Map<Object?, Object?>>[];
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        const MethodChannel('plugins.flutter.io/url_launcher'), (call) async {
      calls.add(call.arguments as Map<Object?, Object?>);
      return true;
    });
    addTearDown(() => tester.binding.defaultBinaryMessenger
        .setMockMethodCallHandler(
            const MethodChannel('plugins.flutter.io/url_launcher'), null));

    final m = await openAbout(tester, {
      'developer_mode_enabled': true,
      'developer_show_check_update': true,
    });

    await tester.tap(find.byKey(ValueKey('about-link:$kIssuesUrl')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('about-check-update')));
    await tester.pumpAndSettle();
    // 清单外链搬进子页后也必须真的能发出去，不能只是画了一行
    await tester.tap(find.byKey(const ValueKey('about-row:notices')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(ValueKey('about-link:$kNoticesUrl')));
    await tester.pumpAndSettle();

    expect(calls.length, 3, reason: '三次点击必须各发一次 launch，实际 $calls');
    expect(calls.map((c) => c['url']), [kIssuesUrl, kReleasesUrl, kNoticesUrl]);
    // 整个关于页只走外链：不许出现拉清单的请求
    expect(calls.map((c) => c['url']).join(' '), isNot(contains('api.github')));
    m.dispose();
  });

  testWidgets('开发者选项里那枚开关写的是同一个键', (tester) async {
    await tester.binding.setSurfaceSize(const Size(1280, 2400));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final m = AppModel(fakeEngine: _Quiet());
    await tester.pumpWidget(WoaRoot(model: m));
    await tester.pump();
    m.setPage(navIndexOf('设置'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('settings-row:开发者选项')),
        warnIfMissed: false);
    await tester.pumpAndSettle();

    final sw = find.byKey(const ValueKey('switch:developer_show_check_update'));
    expect(sw, findsOneWidget, reason: '开发者选项里缺那枚显示开关');
    await tester.tap(sw);
    await tester.pump();
    expect(m.config['developer_show_check_update'], isTrue);
    m.dispose();
  });

  testWidgets('署名子页里只留一个返回按钮，点它回到关于本体', (tester) async {
    final m = await openAbout(tester, {});

    // 本体上只有设置页那层页头
    expect(find.byKey(const ValueKey('settings-back')), findsOneWidget);
    expect(find.byKey(const ValueKey('about-back')), findsNothing);

    await tester.tap(find.byKey(const ValueKey('about-row:notices')));
    await tester.pumpAndSettle();
    // 两套页头叠在一起是用户报的那个 bug：设置页那层必须让位。
    // 按返回箭头数，不按 IconButton 数 —— 标题栏本来就有三枚图标按钮。
    expect(find.byKey(const ValueKey('about-back')), findsOneWidget);
    expect(find.byKey(const ValueKey('settings-back')), findsNothing,
        reason: '设置页页头没让位，两个返回按钮叠在一起了');
    expect(find.byIcon(Icons.arrow_back), findsOneWidget,
        reason: '屏幕上只该有一枚返回箭头');

    await tester.tap(find.byKey(const ValueKey('about-back')));
    await tester.pumpAndSettle();
    expect(find.byType(ThirdPartyNoticesPage), findsNothing);
    expect(find.byKey(const ValueKey('settings-back')), findsOneWidget,
        reason: '退回关于本体后设置页页头要回来');
    expect(find.byKey(const ValueKey('about-back')), findsNothing);
    m.dispose();
  });

  testWidgets('在关于页点侧栏「设置」弹回设置主页，而不是毫无反应', (tester) async {
    final m = await openAbout(tester, {});
    expect(m.settingsSub, kAboutTitle, reason: '前置：确实停在关于子页');

    await tester.tap(find.text(kTermSettings).last);
    await tester.pumpAndSettle();

    expect(m.settingsSub, isNull, reason: '侧栏点设置没把子页弹回主页');
    expect(find.byKey(const ValueKey('settings-row:关于')), findsOneWidget,
        reason: '屏幕上必须真的回到入口行列表');
    expect(find.byKey(const ValueKey('about-row:notices')), findsNothing);
    m.dispose();
  });

  testWidgets('嵌套子页里点侧栏「设置」也直接回设置主页', (tester) async {
    final m = await openAbout(tester, {});
    await tester.tap(find.byKey(const ValueKey('about-row:notices')));
    await tester.pumpAndSettle();
    expect(m.settingsNested, isTrue, reason: '前置：确实在署名子页');

    await tester.tap(find.text(kTermSettings).last);
    await tester.pumpAndSettle();

    expect(m.settingsSub, isNull);
    expect(m.settingsNested, isFalse,
        reason: '嵌套标记没清，再进设置子页会缺页头');
    expect(find.byKey(const ValueKey('settings-row:关于')), findsOneWidget);
    m.dispose();
  });

  testWidgets('切到别的页再回设置，停在设置主页而不是旧子页', (tester) async {
    final m = await openAbout(tester, {});
    expect(m.settingsSub, kAboutTitle);

    await tester.tap(find.byIcon(Icons.terminal_outlined));
    await tester.pumpAndSettle();
    expect(m.page, navIndexOf(kTermLogs));

    await tester.tap(find.byIcon(Icons.settings_outlined));
    await tester.pumpAndSettle();
    expect(m.settingsSub, isNull, reason: '切走再回来不该回到旧子页');
    expect(find.byKey(const ValueKey('settings-row:关于')), findsOneWidget);
    m.dispose();
  });

  testWidgets('子页跳转有淡入动画，进子页从右滑入、返回从左滑入', (tester) async {
    final m = await openAbout(tester, {});

    // 先回到设置主页，从主页这一跳开始量
    await tester.tap(find.byKey(const ValueKey('settings-back')));
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const ValueKey('settings-row:关于')));
    await tester.pump();
    // 整棵树里有十几个 Fade/SlideTransition（Shell、TabBar、ListTile 都有），
    // 只认包住内容 key 的那一层，取最外层（ancestor 的第一个就是最外层）。
    final fade = tester.widget<FadeTransition>(find
        .ancestor(
            of: find.byKey(const ValueKey('settings-sub:关于:false')),
            matching: find.byType(FadeTransition))
        .first);
    expect(fade.opacity.value, lessThan(1.0),
        reason: '跳子页没有淡入过程 —— 内容是一帧硬切的');
    final slide = tester.widget<SlideTransition>(find
        .ancestor(
            of: find.byKey(const ValueKey('settings-sub:关于:false')),
            matching: find.byType(SlideTransition))
        .first);
    expect(slide.position.value.dx, greaterThan(0),
        reason: '进子页该从右侧滑入（dx>0），实际 ${slide.position.value.dx}');
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('about-row:notices')), findsOneWidget);

    // 返回：位移方向必须反过来
    await tester.tap(find.byKey(const ValueKey('settings-back')));
    await tester.pump();
    final backSlide = tester.widget<SlideTransition>(find
        .ancestor(
            of: find.byKey(const ValueKey('settings-home')),
            matching: find.byType(SlideTransition))
        .first);
    expect(backSlide.position.value.dx, lessThan(0),
        reason: '返回上级该从左侧滑入（dx<0），实际 ${backSlide.position.value.dx}');
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('settings-row:关于')), findsOneWidget);
    m.dispose();
  });

  testWidgets('署名子页这一级也有动画，且进/出方向相反', (tester) async {
    final m = await openAbout(tester, {});

    await tester.tap(find.byKey(const ValueKey('about-row:notices')));
    await tester.pump();
    final inSlide = tester.widget<SlideTransition>(find
        .ancestor(
            of: find.byKey(const ValueKey('about-notices')),
            matching: find.byType(SlideTransition))
        .first);
    expect(inSlide.position.value.dx, greaterThan(0),
        reason: '进署名子页该从右侧滑入，实际 ${inSlide.position.value.dx}');
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const ValueKey('about-back')));
    await tester.pump();
    final outSlide = tester.widget<SlideTransition>(find
        .ancestor(
            of: find.byKey(const ValueKey('about-body')),
            matching: find.byType(SlideTransition))
        .first);
    expect(outSlide.position.value.dx, lessThan(0),
        reason: '退回关于本体该从左侧滑入，实际 ${outSlide.position.value.dx}');
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('about-row:notices')), findsOneWidget);
    m.dispose();
  });
}

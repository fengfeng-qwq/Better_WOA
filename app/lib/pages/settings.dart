/// 设置页：入口行清单与子页路由
part of '../main.dart';

/// 设置主页 = 全宽入口行（图标+标题+副标题，分隔线隔开），点行进入子页。
/// 子页左上角返回按钮回主页；侧栏选中态保持在「设置」。
class SettingsPage extends StatefulWidget {
  const SettingsPage({super.key, required this.model});
  final AppModel model;
  @override
  State<SettingsPage> createState() => _SettingsPageState();
}

class _SettingsPageState extends State<SettingsPage> {
  /// 上一帧内容区的层级：0 = 入口行主页，1 = 子页，2 = 子页里又开的一级
  /// （关于 → 第三方署名）。只用来算位移方向，不参与渲染。
  int _lastDepth = 0;

  static const _allRows = <({String key, IconData icon, String title, String sub})>[
    (key: kGroupAppearance, icon: Icons.palette_outlined, title: kSettingsAppearanceTitle,
        sub: kSettingsAppearanceSub),
    (key: kGroupFeel, icon: Icons.touch_app_outlined, title: kGroupFeel,
        sub: kSettingsFeelSub),
    (key: kGroupAntiStuck, icon: Icons.health_and_safety_outlined, title: kGroupAntiStuck,
        sub: kSettingsAntiStuckSub),
    (key: kGroupDevicePlan, icon: Icons.devices_outlined, title: kGroupDevicePlan,
        sub: kSettingsDeviceSub),
    (key: kGroupMobileNotify, icon: Icons.notifications_outlined, title: kGroupMobileNotify,
        sub: kSettingsNotifySub),
    (key: kGroupGoldShop, icon: Icons.monetization_on_outlined, title: kGroupGoldShop,
        sub: kSettingsGoldShopSub),
    (key: kGroupDeveloper, icon: Icons.developer_mode_outlined, title: kGroupDeveloper,
        sub: kSettingsDeveloperSub),
    (key: kAboutTitle, icon: Icons.info_outline, title: kAboutTitle, sub: kAboutSub),
  ];

  static List<({String key, IconData icon, String title, String sub})>
      _visibleRows(bool developerMode) => [
        for (final row in _allRows)
          if (developerMode || row.key != kGroupGoldShop)
            row,
      ];

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final m = widget.model;
    final rows = _visibleRows(m.config['developer_mode_enabled'] == true);
    final sub = m.settingsSub;
    // 三级都由这一层统一做动画：关于页内部那一级也在这里换 key，
    // 不让子页自己再包一层 —— 两层各播一次会叠成"抖两下"。
    final depth = sub == null ? 0 : (m.settingsNested ? 2 : 1);
    final fromDepth = _lastDepth;
    _lastDepth = depth;
    if (sub != null) {
      final row = _allRows.firstWhere((r) => r.key == sub);
      // 子页内部又开了一级（关于 → 第三方署名）时，页头让给那一级：
      // 两套返回同时出现会叠在一起，而层级深的那层才该提供返回。
      final showHeader = !m.settingsNested;
      return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (showHeader)
          Padding(
              padding: const EdgeInsets.fromLTRB(12, 10, 20, 6),
              child: Row(children: [
                IconButton(
                    key: const ValueKey('settings-back'),
                    onPressed: m.popSettings,
                    icon: const Icon(Icons.arrow_back)),
                const SizedBox(width: 4),
                Text(row.title, style: Theme.of(context).textTheme.titleMedium),
              ])),
        Expanded(
            child: depthSwitcher(
                fromDepth: fromDepth,
                depth: depth,
                // key 必须带上嵌套那一级：只写 settings-sub 的话，进出署名子页时
                // key 不变、AnimatedSwitcher 认不出换了内容，这一级就没有动画。
                child: KeyedSubtree(
                    key: ValueKey('settings-sub:$sub:${m.settingsNested}'),
                    child: row.key == kGroupAppearance
                        ? ThemeSettingsPage(model: m)
                        : row.key == kGroupGoldShop
                            ? GoldShopPage(model: m)
                            : row.key == kGroupMobileNotify
                                ? NotifySettingsPage(model: m)
                                : row.key == kGroupDeveloper
                                ? DeveloperSettingsPage(model: m)
                                : row.key == kAboutTitle
                                    ? AboutPage(model: m)
                                    : ConfigPage(model: m, only: 'settings', onlyGroup: row.key)))),
      ]);
    }
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Padding(
          padding: const EdgeInsets.fromLTRB(20, 16, 20, 0),
          child: Row(children: [
            Text(kTermSettings, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(width: 10),
            // 版本与提交号不放在这儿：报障要的那一行已经搬进「关于」页
            Flexible(
                child: Text(kSettingsPageHint,
                    style: tx(context, (t) => t.labelSmall,
                        color: cs.onSurfaceVariant))),
          ])),
      Expanded(
          child: depthSwitcher(
              fromDepth: fromDepth,
              depth: depth,
              child: KeyedSubtree(
                  key: const ValueKey('settings-home'),
                  child: ListView(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      children: [
                        for (var i = 0; i < rows.length; i++) ...[
                          if (i > 0) const Divider(height: 1),
                          ListTile(
                              key: ValueKey('settings-row:${rows[i].key}'),
                              leading: Icon(rows[i].icon, color: cs.onSurfaceVariant),
                              title: Text(rows[i].title),
                              subtitle: Text(rows[i].sub,
                                  style: tx(context, (t) => t.bodySmall,
                                      color: cs.onSurfaceVariant)),
                              onTap: () => m.openSettingsSub(rows[i].key)),
                        ],
                      ])))),
    ]);
  }
}

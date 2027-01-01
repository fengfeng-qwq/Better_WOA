/// 配置页：分组折叠、字段渲染与机场档作用域
part of '../main.dart';

class ConfigPage extends StatefulWidget {
  const ConfigPage(
      {super.key, required this.model, this.expand, this.quickOnly = false,
      this.only = 'config', this.onlyGroup});
  final AppModel model;
  final String? expand;

  /// 抽屉模式：只列标了 quick 的项，没有分组折叠、没有页头那两个按钮。
  /// 控件走的是同一套 _field，所以不存在"抽屉里那份设置和配置页不一样"的可能。
  final bool quickOnly;

  /// 只显示 `CfgGroup.page` 等于它的组（config / rotation / settings）。
  /// 轮转页与设置页就是这么复用这一套控件的 —— 字段定义仍然只有 configGroups 一份。
  final String only;

  /// 设置子页：只渲染标题等于它的那一组（忽略 page 标记），并默认展开。
  /// 入口行点进来就是单组视图，不再套一层折叠卡片列表。
  final String? onlyGroup;
  @override
  State<ConfigPage> createState() => _ConfigPageState();
}

/// 总览页「快速设置」抽屉的内容。就是配置页的抽屉模式，包一层名字表明用途。
class QuickConfigPanel extends StatelessWidget {
  const QuickConfigPanel({super.key, required this.model});
  final AppModel model;
  @override
  Widget build(BuildContext context) => ConfigPage(model: model, quickOnly: true);
}

/// 配置页的本地状态：展开表（真身在模型里）与滑条拖动中的临时值。
/// 字段集中在状态 mixin，字段行的那些 mixin 才摸得到同一份。
mixin _ConfigPageCore on State<ConfigPage> {
  /// 展开状态存在模型里，不存这里：切到总览再切回来这个 State 会重建，
  /// 存本地的话分组会全部收起。本会话被这个坑过两次 —— 真点击的坐标是按
  /// "哪一组展开着"算的，页面一重建坐标就全错位。
  late final Map<String, bool> _open = widget.model.openGroups;

  /// 滑条拖动中的临时值：拖动过程只改这里，松手（onChangeEnd）才写进 config。
  /// 以前 onChanged 直接 setField，于是拖到一半停一下，中间值就被存盘并下发给引擎。
  final Map<String, int> _drag = {};
  final Map<String, RangeValues> _dragRange = {};
  static String _labelOf(String key) => cfgLabel(key);

  /// 作用域下的取值/写回：抽屉模式永远走默认层；配置页跟顶部选项卡选中的档走
  /// （见 AppModel.profileScope）。设置页/轮转页复用这套控件时 scope 为 null，
  /// scopeSetField 自己回落默认路径。
  /// 桥加了白名单键而配置页还没有对应定义：宁可点名说出来，也不要静默少一项
  /// （"桥说能存、界面看不见"比报错更难查）。原来在机场档面板里，面板换成浮窗后归这儿。
  List<String> _unknownKeys(AppModel m) =>
      [for (final k in m.airportOverrideKeys) if (_fieldOf(k) == null) k];

  Object? _val(CfgField f, AppModel m) =>
      widget.quickOnly ? m.get(f.key) : m.scopeGet(f.key);

  Object? _valKey(AppModel m, String key) =>
      widget.quickOnly ? m.get(key) : m.scopeGet(key);

  void _set(AppModel m, String key, Object? v) =>
      widget.quickOnly ? m.setField(key, v) : m.scopeSetField(key, v);

  /// 机场档下「所有机场通用」的项不许当成档里的值改：控件自身置禁用态
  /// （不用整块 Opacity 灰掉），页头那行作用域说明解释为什么。
  bool _scopeLocked(AppModel m, CfgField f) =>
      !widget.quickOnly &&
      widget.only == 'config' &&
      m.profileScope != null &&
      !m.airportOverrideKeys.contains(f.key);

  static int _asInt(Object? v, CfgField f) {
    final lo = f.min.round(), hi = f.max.round();
    if (v is num) return v.round().clamp(lo, hi);
    final p = int.tryParse('${v ?? ''}');
    if (p != null) return p.clamp(lo, hi);
    final d = f.def;
    return (d is num ? d.round() : lo).clamp(lo, hi);
  }

  /// 单位固定占一列，所有数值行的右端才对得齐；否则"ms"那行会比别的行短一截。
  static const _unitCol = 40.0;

  /// 分组折叠的展开/收起时长。与 depthSwitcher 同一套手感（240ms + easeOutCubic），
  /// 换页与折叠才不显得是两种东西。
  static const _foldDuration = Duration(milliseconds: 240);

  String _short(Object? v) {
    if (v == null) return kConfigEngineDefaultNote;
    final s = '$v';
    return s.length > 220 ? '${s.substring(0, 220)}…' : s;
  }

  Widget _field(CfgField f, AppModel m, ColorScheme cs,
      {required bool locked});

}

class _ConfigPageState extends State<ConfigPage>
    with _ConfigPageCore, _ConfigPageFieldRows, _ConfigPageSettingsRows {
  @override
  void initState() {
    super.initState();
    if (widget.onlyGroup != null) _open[widget.onlyGroup!] = true;
    if (_open.isEmpty) {
      _open[widget.expand ?? kGroupTaskRoute] = true;
    }
  }

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final m = widget.model;
    if (widget.quickOnly) {
      // 抽屉模式：平铺 quick 项，不分组、不放"重新读取/保存"（改完自动保存就是全部语义）
      final quick = [
        for (final g in configGroups)
          for (final f in g.fields)
            if (f.quick) f
      ];
      return ListView(
          padding: const EdgeInsets.fromLTRB(18, 18, 18, 24),
          children: [
            Text(kTermQuickSettings, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 2),
            Text(kConfigQuickHint,
                style: tx(context, (t) => t.labelSmall,
                    color: cs.onSurfaceVariant)),
            const SizedBox(height: 12),
            for (final f in quick) _gated(f, m, cs),
          ]);
    }
    final groups = widget.onlyGroup != null
        ? [for (final g in configGroups) if (g.title == widget.onlyGroup) g]
        : [for (final g in configGroups) if (g.page == widget.only) g];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      if (widget.only == 'config')
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 16, 20, 8),
          child: Row(children: [
            Text(kTermConfig, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(width: 10),
            // 这句是会渲染到屏幕上的，所以只说"对你有什么用"。
            // 实现事实留在这儿：这份 config.json 与桌面 Tk 版共用同一个文件，
            // 两边读写的是同一份设置。
            Flexible(
                child: Text(kConfigAutoSaveHint,
                    style: tx(context, (t) => t.labelSmall,
                        color: cs.onSurfaceVariant))),
            const Spacer(),
            OutlinedButton(onPressed: m.reloadConfig, child: const Text(kConfigReload)),
            const SizedBox(width: 8),
            FilledButton(onPressed: m.busy ? null : m.saveConfig, child: const Text(kTermSave)),
          ])),
      if (widget.only == 'config')
        Padding(
            padding: const EdgeInsets.fromLTRB(20, 0, 20, 10),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              // 选项卡决定"这一整页在编辑哪个机场"：默认 + 每个已建的档，
              // 顺序照 airports.json 的 order（用户拖出来的），当前档不再自动顶到最前。
              Wrap(spacing: 8, runSpacing: 6, children: [
                ChoiceChip(
                    label: const Text(kConfigProfileDefault),
                    selected: m.profileScope == null,
                    onSelected: (_) => m.setProfileScope(null)),
                for (final code in m.orderedProfiles())
                  ChoiceChip(
                      label: Text(code == m.engine.state.airport
                          ? '$code · 当前'
                          : code),
                      selected: m.profileScope == code,
                      onSelected: (_) => m.setProfileScope(code)),
                // 两枚图标钮成对：铅笔管已有档（排序/删除），加号管新建。
                // 建档常显，已经建过当前机场的档也照样能点（进去再改码或换机场用）。
                // 去文字后 tooltip 是唯一说明来源，所以两句都得写清楚。
                IconButton(
                    key: const ValueKey('airport-manage'),
                    icon: const Icon(Icons.edit_outlined, size: 18),
                    tooltip: kAirportManageTooltip,
                    onPressed: () => _openManageDialog(context, m)),
                IconButton(
                    key: const ValueKey('airport-create'),
                    icon: const Icon(Icons.add, size: 18),
                    tooltip: kAirportCreateLabel,
                    onPressed: () => _openCreateDialog(context, m)),
              ]),
              const SizedBox(height: 6),
              Text(m.effectiveLine(m.engine.state.airport),
                  style: tx(context, (t) => t.labelSmall,
                      color: cs.onSurfaceVariant)),
              const SizedBox(height: 6),
              Text(
                  m.profileScope == null
                      ? kConfigEditingDefaultProfile
                      : '正在编辑 ${m.profileScope} 档：存下只对这个机场生效；通用项已锁',
                  style: tx(context, (t) => t.labelSmall,
                      color: cs.onSurfaceVariant)),
              // 两行警告留在正文：面板换成浮窗后它们没跟着走，而这两件事
              // 越是"看不见"越难查（桥说能存而界面没有控件 / 档文件根本读不动）。
              if (m.airportFileError != null)
                Padding(
                    padding: const EdgeInsets.only(top: 4),
                    child: Text('档文件读不太动：${m.airportFileError}',
                        style: tx(context, (t) => t.bodySmall, color: cs.error))),
              if (_unknownKeys(m).isNotEmpty)
                Padding(
                    padding: const EdgeInsets.only(top: 4),
                    child: Text(
                        '桥的白名单里这几项在配置页还没有对应控件，暂不能按机场编辑：'
                        '${_unknownKeys(m).join('、')}',
                        style: tx(context, (t) => t.bodySmall, color: cs.error))),
            ])),
      Expanded(
          child: ListView(padding: const EdgeInsets.symmetric(horizontal: 20), children: [
        for (final g in groups) _section(g, cs),
        const SizedBox(height: 24),
      ])),
    ]);
  }

  Widget _section(CfgGroup g, ColorScheme cs) {
    final m = widget.model;
    final open = _open[g.title] ?? false;
    // 设置子页：整组列表收进 12dp 圆角描边容器；外观页仍走 ThemeSettingsPage。
    if (widget.onlyGroup != null) {
      return Card(
          key: const ValueKey('settings-group-card'),
          margin: const EdgeInsets.only(bottom: 10),
          clipBehavior: Clip.antiAlias,
          color: cs.surfaceContainerLow,
          shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(12),
              side: BorderSide(color: cs.outlineVariant)),
          child: ClipRRect(
              borderRadius: BorderRadius.circular(12),
              clipBehavior: Clip.antiAlias,
              child: Material(
                  type: MaterialType.transparency,
                  // 最后一行下面不留白：那段 8dp 原来塞在卡片里，把最后一行的
                  // hover 高亮和圆角描边隔开了 9px，看着就是"圆角底部没吃上高亮"。
                  // 留白改由卡片自己的 margin 承担（下面那个 bottom: 10），
                  // 这一行就能一路铺到圆角。
                  child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                    for (var i = 0; i < g.fields.length; i++) ...[
                      _gated(g.fields[i], m, cs, settingsList: true),
                      if (i != g.fields.length - 1)
                        const Divider(height: 1, indent: 0, endIndent: 0),
                    ],
                  ]))));
    }
    // Card.outlined 会显式传 shape 盖掉 cardTheme 的圆角，而填充仍按默认直角画：
    // 展开态实测填充比描边弧线早 8px（x=140 vs 148），看着就是"直角阴影配圆角描边"。
    // 显式给同一份形状 + clipBehavior 让两者同源；color 保持透明（cardTheme 的口径），
    // 不给填充色 —— 否则收起态的卡也会染上一层底色。
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      clipBehavior: Clip.antiAlias,
      color: Colors.transparent,
      shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(12),
          side: BorderSide(color: cs.outlineVariant)),
      child: Column(children: [
        ListTile(
          dense: true,
          // 同一个图标转半圈，不是换图标：换图标在动画里就是硬切。
          leading: TweenAnimationBuilder<double>(
              tween: Tween<double>(begin: 0, end: open ? 1 : 0),
              duration: _ConfigPageCore._foldDuration,
              curve: Curves.easeOutCubic,
              builder: (_, t, child) => Transform.rotate(
                  angle: t * math.pi, child: child),
              child: const Icon(Icons.expand_more)),
          title: Text(g.title, style: tx(context, (t) => t.titleMedium)),
          subtitle:
              g.note.isEmpty ? null : Text(g.note, style: tx(context, (t) => t.bodySmall)),
          trailing: Text('${g.fields.length} 项',
              style: tx(context, (t) => t.labelSmall, color: cs.onSurfaceVariant)),
          onTap: () => setState(() => _open[g.title] = !open),
        ),
        // 动画期间内容留在树里、被 SizeTransition 边裁边缩；完全收起（t=0）那一刻才
        // 真正移出树 —— 不用 AnimatedSize 是因为它收起时 child 立刻换成空盒子，
        // 观感变成"内容瞬间消失、卡片慢慢合上"。
        // 收起的组不能留着控件：test/geom_probe_test.dart 按 find.byType(Switch) 认
        // "只展开了一组"，全部留在树里时它会找到 15 个。
        TweenAnimationBuilder<double>(
            tween: Tween<double>(begin: 0, end: open ? 1 : 0),
            duration: _ConfigPageCore._foldDuration,
            curve: Curves.easeOutCubic,
            builder: (_, t, child) => t <= 0
                ? const SizedBox.shrink()
                : SizeTransition(
                    sizeFactor: AlwaysStoppedAnimation<double>(t),
                    alignment: Alignment.topCenter,
                    child: child),
            child: Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: Column(children: [
                  // 开关行不套外层水平内边距：它的 contentPadding 自带 16，
                  // 让 ListTile 的 hover 底色铺满卡片左右，文字与开关位置不变。
                  for (final f in g.fields)
                    if (f.kind == Kind.bool)
                      _gated(f, m, cs)
                    else
                      Padding(
                          padding:
                              const EdgeInsets.symmetric(horizontal: 16),
                          child: _gated(f, m, cs)),
                ]))),
      ]),
    );
  }

  /// 依赖开关的项：开关没打开时整项灰掉且不可交互。
  /// 原来所有项一律可点，于是"改了没反应"要等到跑起来才发现 —— 灰掉才是实话。
  Widget _gated(CfgField f, AppModel m, ColorScheme cs,
      {bool settingsList = false}) {
    final w = settingsList
        ? _settingsField(f, m, cs, locked: _scopeLocked(m, f))
        : _field(f, m, cs, locked: _scopeLocked(m, f));
    // 依赖判定必须跟被依赖项走同一作用域：编辑 HKG 档时开关读的是 HKG 的
    // auto_delay_enabled(true)，这里若用 m.get 会读到默认档的 false，于是"开关开着
    // 档位却灰着拖不动"。_valKey 已按 quickOnly 分流（抽屉走全局、配置页走当前档）。
    if (f.dependsOn.isEmpty || _valKey(m, f.dependsOn) == true) return w;
    return Opacity(
        opacity: 0.38,
        // Tooltip 必须在 IgnorePointer 外面：IgnorePointer 会把鼠标事件整棵子树丢掉，
        // 套在里面那句"需先开启「…」"就永远弹不出来（实测：裸 Tooltip hover=1 个气泡，
        // IgnorePointer>Tooltip=0 个，换成本来这个顺序=1 个）。
        child: Tooltip(
            message: '需先开启「${_ConfigPageCore._labelOf(f.dependsOn)}」',
            child: IgnorePointer(ignoring: true, child: w)));
  }






  @override
  Widget _field(CfgField f, AppModel m, ColorScheme cs, {bool locked = false}) {
    final v = _val(f, m);
    switch (f.kind) {
      case Kind.bool:
        return SwitchListTile(
            // 有 key 才测得到"抽屉里那一项和配置页那一项是同一个开关"；
            // 枚举行早就有 enum: 键，开关行一直缺，之前只能靠文案定位。
            key: ValueKey('switch:${f.key}'),
            dense: true,
            contentPadding: const EdgeInsets.symmetric(horizontal: 16),
            title: Text(f.label, style: tx(context, (t) => t.bodyMedium)),
            subtitle: f.desc.isEmpty
                ? null
                : Text(f.desc, style: tx(context, (t) => t.bodySmall)),
            value: v == true,
            onChanged: locked ? null : (x) => _set(m, f.key, x));
      case Kind.intv:
        return _intRow(
            f, _ConfigPageCore._asInt(v, f), locked ? null : (nv) => _set(m, f.key, nv), cs);
      case Kind.rangepair:
        return _rangeRow(f, v, m, cs, locked: locked);
      case Kind.enumv:
        return _enumRow(f, v, m, cs, locked: locked);
      case Kind.seedv:
        return _seedRow(f, m, cs, locked: locked);
      case Kind.strv:
        return _labeledColumn(f, cs, [
          TextFormField(
            key: ValueKey('${f.key}:${v ?? ''}'),
            initialValue: '${v ?? ''}',
            style: tx(context, (t) => t.bodySmall, mono: true),
            decoration: m3SettingsInput(cs, hintText: f.hint),
            enabled: !locked,
            onChanged: (x) => _set(m, f.key, x),
          ),
        ], descriptionInControl: true);
      case Kind.cats:
        return _mapPicker(f, m, cs, sidebarCategories, locked: locked);
      case Kind.listv:
        return _labeledColumn(f, cs, [
          Container(
              padding: const EdgeInsets.all(8),
              decoration: BoxDecoration(
                  color: cs.surfaceContainerHighest,
                  borderRadius: BorderRadius.circular(8)),
              child: Text(_short(v),
                  style: tx(context, (t) => t.bodySmall, mono: true)))
        ]);
      case Kind.rotv:
        // 段表的编辑器搬去「轮转」页了（左列表 / 右详情）。这里只留一行摘要：
        // 万一哪天这个分组又被渲染到别的页上，也不至于白屏或编译不过。
        final n = (v is List) ? v.length : 0;
        return _labeledColumn(f, cs, [
          Text('$n 段；在「轮转」页编辑',
              style: tx(context, (t) => t.bodySmall, color: cs.onSurfaceVariant)),
        ]);
    }
  }









}

CfgField? _fieldOf(String key) {
  for (final g in configGroups) {
    for (final f in g.fields) {
      if (f.key == key) return f;
    }
  }
  return null;
}

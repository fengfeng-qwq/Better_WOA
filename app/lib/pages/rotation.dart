/// 轮转页：段表编辑、时间轴与当前段状态
part of '../main.dart';

/// 轮转页：照 BetterGI 那种「左列表 / 右详情」的骨架。
///
/// 左边是**计划**（每段一张可选中的卡片），右边是**选中那一段的详情** + 轮转总开关。
/// 原来的样子是把一整张表塞进配置页的一个分组里，一眼看不出"现在会去哪、下一段多久"。
///
/// 三件事定死了这个结构：
/// * 实时状态只取桥的只读快照（`runtime.status.rotation`），本地一个数都不算 ——
///   本地倒计时和引擎真正在等的时刻一旦错开，界面说的就是另一个故事。
/// * 段表仍然是 config 里的 `airport_rotation` 一个键，增删改都整份替换后交回
///   `setField`，走同一条脏键合并写。这里不另存一份。
/// * 暂停中不显示钟点：那个时刻会一直往后跑，写死就是骗人。
class RotationPage extends StatefulWidget {
  const RotationPage({super.key, required this.model});
  final AppModel model;

  @override
  State<RotationPage> createState() => _RotationPageState();
}

/// 轮转页的状态本体：行、选中项、同步标记与两个取值入口。
/// 单独成 mixin 是让 detail / planView 两个 mixin 能 `on` 到这些私有字段，
/// 同时 setState 仍然算 State 子类的正当调用（放 extension 里会被判成类外访问）。
mixin _RotationPageCore on State<RotationPage> {
  final List<_RotRow> _rows = [];
  int _sel = 0;

  /// 最后一次"从模型同步进来"的那个 List 对象（身份比较，理由见 _absorb）。
  Object? _synced;

  bool get _editing => _rows.any((r) => r.codeF.hasFocus || r.noteF.hasFocus);
  AppModel get m => widget.model;
  /// 用对象身份判断"外部换了一张表"：自己提交完会把同一个对象记在 _synced 里，
  /// 于是不会把自己写的那张表再吸收一遍（吸收会丢掉还没填码的那一行）。
  void _absorb(Object? raw) {
    _synced = raw;
    for (final r in _rows) {
      r.dispose();
    }
    _rows.clear();
    if (raw is! List) return;
    for (final e in raw) {
      if (e is! Map) continue;
      final rawMin = e['minutes'];
      final n = rawMin is num ? rawMin.round() : (int.tryParse('$rawMin') ?? 30);
      _rows.add(_RotRow(n.clamp(5, 1440), '${e['airport'] ?? ''}'.trim().toUpperCase(),
          '${e['note'] ?? ''}'));
    }
    _sel = _rows.isEmpty ? 0 : _sel.clamp(0, _rows.length - 1);
  }

  String _codeOf(_RotRow r) => r.codeC.text.trim().toUpperCase();

  static bool _ok(String s) => RegExp(r'^[A-Z]{3}$').hasMatch(s);

  void _push() {
    final out = <Map<String, Object?>>[];
    for (final r in _rows) {
      final code = _codeOf(r);
      if (code.isEmpty) continue; // 还没填码的行不算一段
      out.add({
        'airport': code,
        'minutes': r.minutes,
        if (r.noteC.text.trim().isNotEmpty) 'note': r.noteC.text.trim(),
      });
    }
    m.setField('airport_rotation', out);
    _synced = out;
  }

  (int, int) _totals() {
    var k = 0, t = 0;
    for (final r in _rows) {
      if (_ok(_codeOf(r))) {
        k += 1;
        t += r.minutes;
      }
    }
    return (k, t);
  }

  void _addRow() {
    setState(() {
      _rows.add(_RotRow(30, '', ''));
      _sel = _rows.length - 1;
    });
    _push();
  }

  void _deleteRow(int i) {
    setState(() {
      _rows.removeAt(i).dispose();
      if (_sel >= _rows.length) _sel = _rows.isEmpty ? 0 : _rows.length - 1;
    });
    _push();
  }

  void _move(int from, int to) {
    if (to < 0 || to >= _rows.length) return;
    setState(() {
      final r = _rows.removeAt(from);
      _rows.insert(to, r);
      _sel = to;
    });
    _push();
  }

  /// 轮转开关：标签与说明取配置页对同一个键的定义，写回走同一个 setField。
  Widget _switchRow(BuildContext context, ColorScheme cs) {
    final on = m.get('airport_rotation_enabled') == true;
    // 顶栏已经写了「轮转 已开启」，这里再摆一遍字段名和那句长说明就是重复。
    // 常量与 configGroups 里那条定义都没删：那张表是字段口径的存档，
    // 但要说清现状 —— 目前没有任何页面用 only:'rotation' 去渲染这一组，
    // 所以这两句文案在界面上暂时不可见（2026-11-14 核对）。
    return Align(
        alignment: Alignment.centerRight,
        child: Switch(
            key: const ValueKey('switch:airport_rotation_enabled'),
            value: on,
            onChanged: (v) => m.setField('airport_rotation_enabled', v)));
  }

  /// 新版回调已经把"拿走后再插入"的下标折算好了，这里不再减一。
  void _reorderItem(int from, int to) {
    if (to == from) return;
    setState(() {
      final r = _rows.removeAt(from);
      _rows.insert(to, r);
      _sel = to;
    });
    _push();
  }

  /// 顶部一行实时状态。拿不到快照就说"正在取"，别说成"引擎没在跑"。
  Widget _statusLine(BuildContext context, ColorScheme cs,
      Map<String, Object?>? st, bool paused) {
    final cur = (st?['current'] as String?) ?? m.engine.state.airport ?? '';
    final idx = st?['index'] as int?;
    final running = m.engine.state.running;
    String next;
    if (st == null) {
      next = running ? kRotationFetching : kRotationEngineIdle;
    } else if (!running || st['frozen'] == 'stopped') {
      // 脚本没跑起来时引擎根本不会去问到点没有，这段时间不该流逝
      next = kRotationNotStarted;
    } else if (paused) {
      next = kRotationPausedHint;
    } else if (st['next_at'] == null) {
      next = st['fired'] == true ? kRotationSwitching : kRotationNoBaseline;
    } else {
      final at = DateTime.fromMillisecondsSinceEpoch(
          ((st['next_at'] as num) * 1000).round());
      final left = ((st['seconds_left'] as num? ?? 0) / 60).ceil();
      next = '下次 ${at.hour.toString().padLeft(2, '0')}:'
          '${at.minute.toString().padLeft(2, '0')}（${left} 分钟后）';
    }
    final ran = st?['elapsed_min'];
    final parts = <String>[
      if (cur.isNotEmpty) cur,
      // 没有快照时连"第几段"都不知道：不写"不在表上"，那会把"没取到"说成"表里没有"。
      if (idx != null)
        '第 ${idx + 1} 段'
      else if (st != null)
        kRotationNotInTable,
      if (ran is num && running) '已跑 ${ran.toStringAsFixed(1)} 分钟',
      next,
    ];
    return Row(children: [
      Icon(Icons.flight_takeoff, size: 16, color: cs.onSurfaceVariant),
      const SizedBox(width: 6),
      Expanded(
          child: Text(parts.join(' · '),
              style: tx(context, (t) => t.bodySmall, color: cs.onSurfaceVariant))),
    ]);
  }

}

class _RotationPageState extends State<RotationPage>
    with _RotationPageCore, _RotationPageDetail, _RotationPagePlanView {
  @override
  void initState() {
    super.initState();
    _absorb(m.get('airport_rotation'));
  }

  @override
  void dispose() {
    for (final r in _rows) {
      r.dispose();
    }
    super.dispose();
  }









  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final cur = m.get('airport_rotation');
    if (!identical(cur, _synced) && !_editing) _absorb(cur);
    final on = m.get('airport_rotation_enabled') == true;
    final (usable, total) = _totals();
    final st = m.rotation;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Padding(
          padding: const EdgeInsets.fromLTRB(20, 16, 20, 10),
          child: Row(children: [
            Text(kTermRotation, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(width: 8),
            Text(on ? kStateOn : kStateOff,
                style: tx(context, (t) => t.labelSmall,
                    color: on ? cs.primary : cs.onSurfaceVariant)),
            const SizedBox(width: 12),
            Expanded(child: _switchRow(context, cs)),
          ])),
      Divider(height: 1, color: cs.outlineVariant.withValues(alpha: 0.6)),
      Expanded(
          child: IgnorePointer(
        // 关着的时候整页不可编辑，但仍然看得见（照 T4 定的从属项做法）。
        ignoring: !on,
        child: Opacity(
          opacity: on ? 1 : 0.55,
          child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Expanded(
                flex: 4,
                child: _planList(context, cs, usable, total, st)),
            VerticalDivider(
                width: 1, color: cs.outlineVariant.withValues(alpha: 0.5)),
            Expanded(
                flex: 6,
                child: _detail(context, cs, usable, total)),
          ]),
        ),
      )),
    ]);
  }









}

/// 一段的编辑态：两个控制器 + 一个数字。只能活在这个页面的 state 里，
/// 每次重建都新建控制器，打两个字就掉焦点。
class _RotRow {
  _RotRow(this.minutes, String code, String note)
      : codeC = TextEditingController(text: code),
        noteC = TextEditingController(text: note);
  final TextEditingController codeC, noteC;
  final FocusNode codeF = FocusNode(), noteF = FocusNode();
  int minutes;

  void dispose() {
    codeC.dispose();
    noteC.dispose();
    codeF.dispose();
    noteF.dispose();
  }
}

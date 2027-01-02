/// 「通知」子页：三张渠道折叠卡（照配置页的折叠卡与箭头动画），每卡独立测试
part of '../main.dart';

/// 卡片开关走配置真源（setField 自动落盘并 apply）；展开体里的字段行复用
/// 设置页的编辑弹窗。测试按钮调 notify.test 并带 channel，结果只走 SnackBar。
class NotifySettingsPage extends StatefulWidget {
  const NotifySettingsPage({super.key, required this.model});
  final AppModel model;
  @override
  State<NotifySettingsPage> createState() => _NotifySettingsPageState();
}

class _NotifySettingsPageState extends State<NotifySettingsPage> {
  static const _foldDuration = Duration(milliseconds: 240);
  final Set<String> _open = {};
  String? _busyChannel;

  void _toggle(String title) =>
      setState(() => _open.contains(title)
          ? _open.remove(title)
          : _open.add(title));

  Object? _val(String key) =>
      widget.model.config.containsKey(key)
          ? widget.model.config[key]
          : configDefaults[key];

  void _set(String key, Object? v) => widget.model.setField(key, v);

  Future<void> _runTest(String channel) async {
    setState(() => _busyChannel = channel);
    final r = await widget.model.engine.request('notify.test', {'channel': channel});
    if (!mounted) return;
    setState(() => _busyChannel = null);
    if (r == null) {
      widget.model.onToast?.call(kNotifyNoReply);
      return;
    }
    if (r['error'] != null) {
      widget.model.onToast?.call('${r['error']}');
      return;
    }
    final ok = channel == 'mobile' ? r['mobile'] : r['windows'];
    widget.model.onToast?.call('$ok（$channel）');
  }

  Widget _fieldRow(CfgField f) {
    final cs = Theme.of(context).colorScheme;
    switch (f.kind) {
      case Kind.bool:
        return SwitchListTile(
            key: ValueKey('switch:${f.key}'),
            contentPadding: const EdgeInsets.symmetric(horizontal: 16),
            title: Text(f.label, style: tx(context, (t) => t.bodyMedium)),
            subtitle: f.desc.isEmpty
                ? null
                : Text(f.desc,
                    style: tx(context, (t) => t.bodySmall,
                        color: cs.onSurfaceVariant)),
            value: _val(f.key) == true,
            onChanged: (x) => _set(f.key, x));
      case Kind.enumv:
        return ListTile(
            key: ValueKey('settings-field:${f.key}'),
            contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
            title: Text(f.label, style: tx(context, (t) => t.bodyMedium)),
            subtitle: f.desc.isEmpty
                ? null
                : Text(f.desc,
                    style: tx(context, (t) => t.bodySmall,
                        color: cs.onSurfaceVariant)),
            trailing: Row(mainAxisSize: MainAxisSize.min, children: [
          Text(f.options['${_val(f.key) ?? f.def}'] ?? '${_val(f.key) ?? f.def}',
              style: tx(context, (t) => t.bodyMedium,
                  color: cs.onSurfaceVariant)),
          Icon(Icons.arrow_drop_down, color: cs.onSurfaceVariant),
        ]),
        onTap: () => _chooseEnum(f));
      case Kind.intv:
        return ListTile(
            key: ValueKey('settings-field:${f.key}'),
            contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
            title: Text(f.label, style: tx(context, (t) => t.bodyMedium)),
            subtitle: f.desc.isEmpty
                ? null
                : Text(f.desc,
                    style: tx(context, (t) => t.bodySmall,
                        color: cs.onSurfaceVariant)),
            trailing: Text('${_ConfigPageCore._asInt(_val(f.key), f)} ${f.unit}',
                style: tx(context, (t) => t.bodyMedium,
                    color: cs.onSurfaceVariant)),
            onTap: () => _chooseInt(f));
      default:
        return _textRow(f);
    }
  }

  Widget _textRow(CfgField f) {
    final cs = Theme.of(context).colorScheme;
    final raw = '${_val(f.key) ?? ''}';
    final shown = raw.isEmpty ? (f.hint.isEmpty ? '未设置' : f.hint) : raw;
    return ListTile(
        key: ValueKey('settings-field:${f.key}'),
        contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
        title: Text(f.label, style: tx(context, (t) => t.bodyMedium)),
        subtitle: Text(shown,
            style: tx(context, (t) => t.bodySmall,
                mono: raw.isNotEmpty, color: cs.onSurfaceVariant)),
        trailing: Icon(Icons.edit_outlined, size: 20, color: cs.primary),
        onTap: () async {
          final value = await showDialog<String>(
              context: context,
              builder: (_) => _TextSettingDialog(
                    title: f.label,
                    initialValue: raw,
                    hint: f.hint,
                  ));
          if (value != null && mounted) _set(f.key, value);
        });
  }

  Future<void> _chooseEnum(CfgField f) async {
    final raw = '${_val(f.key) ?? f.def}';
    final known = f.options.containsKey(raw);
    final selected = await showDialog<String>(
        context: context,
        builder: (ctx) {
          String? group = known ? raw : '${f.def}';
          return StatefulBuilder(
              builder: (ctx, setState) => AlertDialog(
                    constraints: settingsDialogConstraints(ctx,
                        preferred: 420, minWidth: 320),
                    title: Text(f.label),
                    content: SingleChildScrollView(
                        child: RadioGroup<String>(
                            groupValue: group,
                            onChanged: (v) => setState(() => group = v),
                            child: Column(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  for (final e in f.options.entries)
                                    RadioListTile<String>(
                                        value: e.key,
                                        title: Text(e.value)),
                                ]))),
                    actions: [
                      TextButton(
                          onPressed: () => Navigator.of(ctx).pop(),
                          child: const Text(kTermCancel)),
                      FilledButton(
                          onPressed: () => Navigator.of(ctx).pop(group),
                          child: const Text(kTermSave)),
                    ],
                  ));
        });
    if (selected != null && mounted) _set(f.key, selected);
  }

  Future<void> _chooseInt(CfgField f) async {
    final nv = await showDialog<int>(
        context: context,
        builder: (_) => _NumberDialog(
            title: f.label,
            value: _ConfigPageCore._asInt(_val(f.key), f),
            min: f.min.round(),
            max: f.max.round(),
            unit: f.unit));
    if (nv != null && mounted) _set(f.key, nv);
  }

  Widget _testRow(String channel) {
    final cs = Theme.of(context).colorScheme;
    final busy = _busyChannel != null;
    return ListTile(
        key: ValueKey('notify-test:$channel'),
        contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
        title: Text(kNotifyTestRow, style: tx(context, (t) => t.bodyMedium)),
        subtitle: Text(kNotifyTestRowSub,
            style: tx(context, (t) => t.bodySmall, color: cs.onSurfaceVariant)),
        trailing: FilledButton.tonal(
            key: ValueKey('notify-send:$channel'),
            onPressed: busy ? null : () => _runTest(channel),
            child: _busyChannel == channel
                ? const SizedBox(
                    width: 16, height: 16,
                    child: CircularProgressIndicator(strokeWidth: 2))
                : Text(kNotifyTestSend)));
  }

  Widget _card({
    required String title,
    required String sub,
    required IconData icon,
    required String switchKey,
    required List<Widget> children,
  }) {
    final cs = Theme.of(context).colorScheme;
    final open = _open.contains(title);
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
              onTap: () => _toggle(title),
              leading: TweenAnimationBuilder<double>(
                  tween: Tween<double>(begin: 0, end: open ? 1 : 0),
                  duration: _foldDuration,
                  curve: Curves.easeOutCubic,
                  builder: (_, t, child) => Transform.rotate(
                      angle: t * math.pi, child: child),
                  child: const Icon(Icons.expand_more)),
              title: Text(title, style: tx(context, (t) => t.titleMedium)),
              subtitle: Text(sub,
                  style: tx(context, (t) => t.bodySmall)),
              trailing: Switch(
                  key: ValueKey('switch:$switchKey'),
                  value: _val(switchKey) == true,
                  onChanged: (x) => _set(switchKey, x)),
          ),
          TweenAnimationBuilder<double>(
              tween: Tween<double>(begin: 0, end: open ? 1 : 0),
              duration: _foldDuration,
              curve: Curves.easeOutCubic,
              builder: (_, t, child) => t <= 0
                  ? const SizedBox.shrink()
                  : SizeTransition(
                      sizeFactor: AlwaysStoppedAnimation<double>(t),
                      alignment: Alignment.topCenter,
                      child: child),
              child: Column(children: [
                for (var i = 0; i < children.length; i++) ...[
                  if (i > 0) const Divider(height: 1, indent: 16, endIndent: 16),
                  children[i],
                ],
                const SizedBox(height: 8),
              ])),
        ]));
  }

  @override
  Widget build(BuildContext context) {
    return ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 24), children: [
      Text(kSettingsNotifyHint,
          style: tx(context, (t) => t.labelSmall,
              color: Theme.of(context).colorScheme.onSurfaceVariant)),
      const SizedBox(height: 10),
      _card(
          title: kNotifyCardWindows,
          sub: kNotifyCardWindowsSub,
          icon: Icons.desktop_windows_outlined,
          switchKey: 'windows_notify_enabled',
          children: [_testRow('windows')]),
      _card(
          title: kNotifyCardMobile,
          sub: kNotifyCardMobileSub,
          icon: Icons.phone_android_outlined,
          switchKey: 'mobile_notify_enabled',
          children: [
            for (final key in ['mobile_notify_provider', 'mobile_notify_webhook',
                               'mobile_notify_keyword'])
              _fieldRow(_fieldOf(key)!),
            _testRow('mobile'),
          ]),
      _card(
          title: kNotifyCardSchedule,
          sub: kNotifyCardScheduleSub,
          icon: Icons.schedule_outlined,
          switchKey: 'mobile_stats_report_enabled',
          children: [
            _fieldRow(_fieldOf('mobile_stats_report_enabled')!),
            _fieldRow(_fieldOf('mobile_stats_report_hours')!),
            _fieldRow(_fieldOf('gold_remind_enabled')!),
          ]),
    ]);
  }
}

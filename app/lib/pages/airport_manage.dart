/// 机场档管理浮窗：拖排 + 逐行删除 + 建档
part of '../main.dart';

/// 顶栏那枚铅笔点开的面板：`ReorderableListView` 拖顺序，每行一个删除。
///
/// 为什么收进浮窗而不是留在页面底部一整块：顺序与删除都是"偶尔做一次"的动作，
/// 占着一屏高度不值；而 17 项编辑本来就在选项卡选中的那一页里，不需要第二份入口。
Future<void> _openManageDialog(BuildContext context, AppModel m) => showDialog<void>(
      context: context,
      builder: (ctx) => _AirportManageDialog(m: m),
    );

class _AirportManageDialog extends StatefulWidget {
  const _AirportManageDialog({required this.m});
  final AppModel m;

  @override
  State<_AirportManageDialog> createState() => _AirportManageDialogState();
}

class _AirportManageDialogState extends State<_AirportManageDialog> {
  /// 已经点过一次删除、等着第二次确认的那一档；null = 没有待确认项。
  /// 一次只留一个：两个红钮同时亮着时，用户分不清第二次点击会删掉哪个。
  String? _armed;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final m = widget.m;
    final codes = m.orderedProfiles();
    final cur = m.engine.state.airport;
    return Dialog(
        child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 480, maxHeight: 520),
            child: Padding(
                padding: const EdgeInsets.fromLTRB(20, 16, 20, 12),
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(kAirportManageTitle,
                          style: tx(context, (t) => t.titleMedium)),
                      const SizedBox(height: 10),
                      // 高度跟着行数走：原来套 Expanded + 固定 520，5 行也占满半屏。
                      // shrinkWrap 让它贴合内容，Flexible 只在真超限时才压缩。
                      Flexible(
                          child: codes.isEmpty
                              ? Align(
                                  alignment: Alignment.centerLeft,
                                  child: Text(kAirportManageEmpty,
                                      style: tx(context, (t) => t.bodyMedium,
                                          color: cs.onSurfaceVariant)))
                              : ReorderableListView.builder(
                                  shrinkWrap: true,
                                  itemCount: codes.length,
                                  // 不给 proxyDecorator 的话拖起来是 Flutter 默认的
                                  // 直角 Material 代理，行在静止态是圆角、拖起来变直角。
                                  // 与轮转页同一套代理口径：代理只给阴影，底色与圆角
                                  // 交给行自己那层，避免两层填充不同心多出直角。
                                  proxyDecorator: (child, _i, _a) => Material(
                                      color: Colors.transparent,
                                      elevation: 4,
                                      borderRadius: BorderRadius.circular(8),
                                      child: child),
                                  // 拖完就写盘：这一列的真源是 airports.json 的 order，
                                  // 只改内存的话换个页面回来顺序就没了。
                                  // onReorderItem 给的 to 已经是"移除之后"的下标（轮转页同一套）。
                                  onReorderItem: (from, to) {
                                    if (to == from) return;
                                    final next = codes.toList();
                                    next.insert(to, next.removeAt(from));
                                    setState(() => _armed = null);
                                    m.reorderAirports(next);
                                  },
                                  itemBuilder: (context, i) {
                                    final code = codes[i];
                                    final armed = _armed == code;
                                    return ListTile(
                                        key: ValueKey('airport-row-$code'),
                                        leading: ReorderableDragStartListener(
                                            index: i,
                                            child: Tooltip(
                                                message: kRotationDragToSort,
                                                child: Icon(Icons.drag_handle,
                                                    color: cs.onSurfaceVariant))),
                                        title: Text(code == cur
                                            ? '$code · 当前'
                                            : code),
                                        subtitle: m.noteOf(code).isEmpty
                                            ? null
                                            : Text(m.noteOf(code),
                                                style: tx(context,
                                                    (t) => t.bodySmall,
                                                    color: cs.onSurfaceVariant)),
                                        trailing: IconButton(
                                            key: ValueKey('airport-del-$code'),
                                            // 平时中性色：5 个红点是这一屏里唯一的
                                            // 彩色元素，权重压过了三字码本身。
                                            // 点过一次才变红，把"危险"的信号留给
                                            // 真正要按的那一刻。
                                            icon: Icon(Icons.delete_outline,
                                                color: armed
                                                    ? cs.error
                                                    : cs.onSurfaceVariant),
                                            tooltip: armed
                                                ? kAirportDeleteArmedTooltip
                                                : kAirportDeleteLabel,
                                            onPressed: () => armed
                                                ? _delete(m, code)
                                                : setState(() => _armed = code)));
                                  })),
                      if (_armed != null)
                        Padding(
                            padding: const EdgeInsets.only(top: 8),
                            child: Text(
                                _armed == cur
                                    ? kAirportDeleteCurrentBody
                                    : kAirportDeleteBody,
                                style: tx(context, (t) => t.bodySmall,
                                    color: cs.error))),
                      const SizedBox(height: 8),
                      Align(
                          alignment: Alignment.centerRight,
                          child: TextButton(
                              onPressed: () => Navigator.of(context).pop(),
                              child: const Text(kAirportManageClose))),
                    ]))));
  }

  /// 就地二次确认：第一次点只是"上膛"（变红 + 浮窗底部说清后果），第二次才真删。
  /// 删的是当前生效那档时后果不一样（回退「我的默认」、识别到的机场不变），
  /// 所以那句说明要按是不是当前档分开写。
  Future<void> _delete(AppModel m, String code) async {
    setState(() => _armed = null);
    await m.deleteAirportProfile(code);
    if (mounted) setState(() {});
  }
}

/// 建档对话框：三字码可以填任意合法码，不绑当前机场。
///
/// 预填规则（用户定稿）：当前机场**还没建档**才预填它的码；已经建过就留空，
/// 免得看起来像"这个框只能给当前机场建档"。
Future<void> _openCreateDialog(BuildContext context, AppModel m) async {
  final cur = m.engine.state.airport;
  final prefill = (cur != null && !m.airportProfiles.containsKey(cur)) ? cur : '';
  final code = await showDialog<String>(
      context: context,
      builder: (ctx) => _AirportCreateDialog(initial: prefill));
  if (code == null) return;
  await m.createAirportProfile(code);
  // 建完直接进这一档编辑：用户的下一步就是改它的值，不用再点一次选项卡。
  await m.setProfileScope(code);
}

class _AirportCreateDialog extends StatefulWidget {
  const _AirportCreateDialog({required this.initial});
  final String initial;

  @override
  State<_AirportCreateDialog> createState() => _AirportCreateDialogState();
}

class _AirportCreateDialogState extends State<_AirportCreateDialog> {
  static final RegExp _code = RegExp(r'^[A-Z]{3}$');
  late final TextEditingController _c = TextEditingController(text: widget.initial);
  bool _ok = false;

  /// 输入允许小写（键盘没锁大写），判据统一按大写算 —— 与提交时的 upper 同一条口径。
  bool get _valid => _code.hasMatch(_c.text.trim().toUpperCase());

  @override
  void initState() {
    super.initState();
    _ok = _valid;
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
        title: const Text(kAirportCreateTitle),
        content: SizedBox(
            width: 360,
            child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(kAirportCreateHint,
                      style: tx(context, (t) => t.bodySmall,
                          color: Theme.of(context).colorScheme.onSurfaceVariant)),
                  const SizedBox(height: 10),
                  TextField(
                      key: const ValueKey('airport-code-field'),
                      controller: _c,
                      autofocus: true,
                      maxLength: 3,
                      textCapitalization: TextCapitalization.characters,
                      inputFormatters:
                          [FilteringTextInputFormatter.allow(RegExp(r'[A-Za-z]'))],
                      decoration: m3OutlinedInput(Theme.of(context).colorScheme,
                          errorText: _c.text.trim().isNotEmpty && !_ok ? kRotationCodeError : null)
                          .copyWith(
                              labelText: kRotationCodeField,
                              hintText: kRotationCodeExample,
                              counterText: ''),
                      onChanged: (v) => setState(() => _ok = _valid)),
                ])),
        actions: [
          TextButton(
              onPressed: () => Navigator.of(context).pop(),
              child: const Text(kTermCancel)),
          FilledButton(
              key: const ValueKey('airport-create-confirm'),
              onPressed: _ok
                  ? () => Navigator.of(context).pop(_c.text.trim().toUpperCase())
                  : null,
              child: const Text(kTermConfirm)),
        ]);
  }
}

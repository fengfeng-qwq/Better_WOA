/// 日志页：环形缓冲的虚拟化视图与复制/跟随底部
part of '../main.dart';

class LogsPage extends StatelessWidget {
  const LogsPage({super.key, required this.model});
  final AppModel model;
  @override
  Widget build(BuildContext context) =>
      Padding(padding: const EdgeInsets.all(16), child: LogView(model: model));
}

class LogView extends StatefulWidget {
  const LogView({super.key, required this.model, this.compact = false});
  final AppModel model;
  final bool compact;
  @override
  State<LogView> createState() => _LogViewState();
}

class _LogViewState extends State<LogView> {
  final _sc = ScrollController();
  bool _pinned = true;

  /// 上一次跟着走时看到的累计行号，用来算「落下了多少行新日志」。
  int _seenSeq = 0;

  /// 用户正在滚动（滚轮/触控板/拖动）期间冻结自动回底，否则每 ~120ms 一行日志
  /// 会把缓慢上滚的人反复拽回底部，永远滚不出死区。
  bool _userScrolling = false;
  Timer? _scrollIdle;

  /// 自己 jumpTo 引起的位置变化，不算用户滚动。
  bool _selfJump = false;
  double? _lastPixels;

  double get _itemH => widget.compact ? 16.0 : 18.0;

  /// 离开底部超过 4 行（约 72px）才算脱钩：触控板轻蹭一行不掉线。
  double get _detachSlop => _itemH * 4;

  /// 滚回距底 ≤1 行内恢复跟随。
  double get _bottomSlop => _itemH * 1;

  @override
  void initState() {
    super.initState();
    _sc.addListener(_trackPin);
  }

  void _trackPin() {
    if (!mounted || !_sc.hasClients || _selfJump) return;
    final p = _sc.position;
    if (p.pixels == _lastPixels) return; // 只是 maxScrollExtent 变了，不是用户在滚
    _lastPixels = p.pixels;
    final gap = p.maxScrollExtent - p.pixels;
    _markUserScrolling();
    if (gap <= _bottomSlop) {
      if (!_pinned) setState(() => _pinned = true);
    } else if (gap > _detachSlop) {
      if (_pinned) setState(() => _pinned = false);
    }
  }

  void _markUserScrolling() {
    _userScrolling = true;
    _scrollIdle?.cancel();
    _scrollIdle = Timer(const Duration(milliseconds: 150), () {
      if (!mounted) return;
      setState(() => _userScrolling = false);
    });
  }

  void _jumpToBottom() {
    if (!_sc.hasClients) return;
    final target = _sc.position.maxScrollExtent;
    _selfJump = true;
    _sc.jumpTo(target);
    _selfJump = false;
    _lastPixels = target;
  }

  /// 回到底部并恢复跟随。jumpTo 只能等一帧：ListView 带 itemExtent，
  /// maxScrollExtent 要等这一帧布局完才是新值。
  void _follow() {
    _scrollIdle?.cancel();
    setState(() {
      _pinned = true;
      _userScrolling = false;
    });
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      _jumpToBottom();
      setState(() => _seenSeq = widget.model.engine.ring.seq);
    });
  }

  @override
  void dispose() {
    _scrollIdle?.cancel();
    _sc.removeListener(_trackPin);
    _sc.dispose();
    super.dispose();
  }

  /// 行首时间戳。显示和"复制全部"共用这一个格式，否则粘出来的和看到的不是一套。
  static String stamp(DateTime t) {
    String two(int n) => n.toString().padLeft(2, '0');
    return '[${two(t.hour)}:${two(t.minute)}:${two(t.second)}.'
        '${(t.millisecond ~/ 10).toString().padLeft(2, '0')}] ';
  }

  /// 整份环形缓冲导成纯文本。拖选只能选到已经渲染进缓存的那几行，
  /// 要拿完整日志得靠这个。
  String _dumpAll() {
    final ring = widget.model.engine.ring;
    final b = StringBuffer();
    for (var i = 0; i < ring.length; i++) {
      final l = ring[i];
      b.write(stamp(l.at));
      b.write(l.text);
      b.write('\n');
    }
    return b.toString();
  }

  Future<void> _copyAll() async {
    final ring = widget.model.engine.ring;
    final s = _dumpAll();
    await Clipboard.setData(ClipboardData(text: s));
    if (!mounted) return;
    widget.model.engine
        .note('已复制 ${ring.length} 行日志到剪贴板（${s.length} 字符）');
  }

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final ring = widget.model.engine.ring;
    // 字号只取 M3 的 bodySmall 那一档（12/16），不再分 11 / 12.5 两套；
    // 行间距是布局不是排版，用 itemExtent 表达
    final itemH = _itemH;

    final following = _pinned && !_userScrolling;
    if (following) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted) return;
        _jumpToBottom();
        // 跟上了就把账清掉，否则「落下 N 行」会一直累加
        if (_seenSeq != ring.seq) setState(() => _seenSeq = ring.seq);
      });
    }
    final behind = ring.seq - _seenSeq;

    return Container(
      decoration: BoxDecoration(
          // MD3：日志是「与页面相反的面」，用 inverseSurface / onInverseSurface 这一对；
          // 浅色主题下它仍然是深色终端（既有设计），但颜色来自令牌而不是写死。
          color: cs.inverseSurface, borderRadius: BorderRadius.circular(8)),
      clipBehavior: Clip.antiAlias,
      child: Column(children: [
        if (!widget.compact)
          Padding(
              padding: const EdgeInsets.fromLTRB(10, 6, 4, 2),
              child: Row(children: [
                Text('${ring.length} 行（缓冲上限 ${ring.cap}）· 累计 ${ring.seq}',
                    style: tx(context, (t) => t.labelSmall,
                        color: cs.onInverseSurface.withValues(alpha: 0.8))),
                const Spacer(),
                IconButton(
                    key: const ValueKey('log-copy-all'),
                    iconSize: 16,
                    color: cs.onInverseSurface,
                    tooltip: kLogsCopyAllTooltip,
                    icon: const Icon(Icons.copy_all_outlined),
                    onPressed: () => _copyAll()),
                const SizedBox(width: 4),
                IconButton(
                    key: const ValueKey('log-follow'),
                    iconSize: 16,
                    color: cs.onInverseSurface,
                    tooltip: kLogsFollowBottomTooltip,
                    isSelected: following,
                    icon: const Icon(Icons.vertical_align_bottom),
                    onPressed: _follow),
                const SizedBox(width: 4),
              ])),
        Expanded(
            child: Stack(children: [
          // 拖选复制要 SelectionArea：日志行是 ListView 懒建的，选中态由
          // SelectionContainer 统一管，逐行 SelectableText 反而选不过行界。
          // 选中色走 DefaultSelectionStyle，logStyle 是全局 const，塞不进主题色。
          DefaultSelectionStyle(
                selectionColor: cs.primary.withValues(alpha: .34),
                child: SelectionArea(
                    child: ListView.builder(
              controller: _sc,
              itemExtent: itemH,
              padding: const EdgeInsets.fromLTRB(10, 8, 10, 8),
              itemCount: ring.length,
              itemBuilder: (context, i) {
                final l = ring[i];
                final base = logStyle;
                final t = l.at;
                return Text.rich(
                    TextSpan(style: base, children: [
                      TextSpan(
                          text: stamp(t),
                          style: TextStyle(color: logColor('time', cs))),
                      TextSpan(
                          text: l.text,
                          style: TextStyle(color: logColor(l.kind, cs))),
                    ]),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis);
              },
            ))),
          // 没在跟随时给一条回去的路：紧凑模式下上面那排按钮整排都不显示，
          // 这枚 chip 是唯一的入口。
          if (!following && behind > 0)
            Align(
                alignment: Alignment.bottomRight,
                child: Padding(
                    padding: const EdgeInsets.all(10),
                    child: ActionChip(
                        key: const ValueKey('log-jump-latest'),
                        label: Text('↓ $behind 行新日志'),
                        onPressed: _follow))),
        ])),
      ]),
    );
  }
}

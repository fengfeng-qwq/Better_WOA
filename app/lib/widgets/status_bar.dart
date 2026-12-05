/// 底部状态栏：引擎状态、协议、机场 chip 与日志计数
part of '../main.dart';

class _StatusBar extends StatelessWidget {
  const _StatusBar({required this.model});
  final AppModel model;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final e = model.engine;
    final alive = e.state.alive;
    final running = e.state.running;
    return Container(
      height: 30,
      padding: const EdgeInsets.symmetric(horizontal: 12),
      decoration: BoxDecoration(
        color: cs.surfaceContainerLow,
        border: Border(top: BorderSide(color: cs.outlineVariant)),
      ),
      child: Row(children: [
        _dot(context,
            alive ? (running ? cs.primary : cs.tertiary) : cs.error,
            alive ? (running ? kStatusEngineRunning : kStatusEngineReady) : kStatusEngineDisconnected),
        const SizedBox(width: 14),
        Text('协议 ${e.state.proto ?? '—'}', style: tx(context, (t) => t.labelSmall)),
        const SizedBox(width: 14),
        _airportChip(context, e.state.airport),
        const Spacer(),
        // 成功/信息类提示走底栏（3 s 自动收），错误才弹 SnackBar —— 见 DESIGN.md
        if (model.statusMsg != null) ...[
          Tooltip(
              message: model.statusFull ?? '',
              child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 320),
                  child: Text(model.statusMsg!,
                      overflow: TextOverflow.ellipsis,
                      style: tx(context, (t) => t.labelSmall,
                          color: cs.onSurfaceVariant)))),
          const SizedBox(width: 14),
        ],
        Text('日志 ${e.ring.length}/${e.ring.seq}',
            style: tx(context, (t) => t.labelSmall)),
        const SizedBox(width: 14),
        SizedBox(
            width: 70,
            child: Text(model.busy ? kStatusBusy : '',
                style: tx(context, (t) => t.labelSmall, color: cs.primary))),
      ]),
    );
  }

  /// 当前机场档。认不出来时也要占位显示「机场 —」，否则这枚 chip 一消失，
  /// 用户就分不清"没认出来"和"这版根本没做"。
  Widget _airportChip(BuildContext context, String? code) {
    final cs = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.fromLTRB(8, 2, 10, 2),
      decoration: BoxDecoration(
        color: cs.surfaceContainerHighest,
        // 和 chipTheme 同一档（MD3 small = 8dp）：这枚状态 chip 原来用 999 全圆，
        // 定了 chip 令牌之后留着就是"同一种控件两种形状"。
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: cs.outlineVariant),
      ),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        Icon(Icons.flight_takeoff, size: 12, color: cs.onSurfaceVariant),
        const SizedBox(width: 4),
        Text('机场 ${code ?? '—'}',
            key: const ValueKey('airport-chip'),
            style: tx(context, (x) => x.labelSmall, color: cs.onSurfaceVariant)),
      ]),
    );
  }

  Widget _dot(BuildContext context, Color c, String t) => Row(children: [
        AnimatedContainer(
            duration: const Duration(milliseconds: 260),
            curve: Curves.easeOut,
            width: 8,
            height: 8,
            decoration: BoxDecoration(
                color: c,
                shape: BoxShape.circle,
                boxShadow: [BoxShadow(color: c.withValues(alpha: .5), blurRadius: 6)])),
        const SizedBox(width: 6),
        Text(t, style: tx(context, (x) => x.labelSmall, color: c)),
      ]);
}

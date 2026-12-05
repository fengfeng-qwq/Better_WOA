/// 「自动领取金币」子页：开关（走配置真源）+ 两档冷却状态（走 gold_shop.state）
part of '../main.dart';

/// 上半截复用配置页控件（开关只有这一份真源），下半截是状态卡。
/// 状态不进 config：它存在桥那边的 gold_shop.json，界面只是读。
class GoldShopPage extends StatefulWidget {
  const GoldShopPage({super.key, required this.model});
  final AppModel model;
  @override
  State<GoldShopPage> createState() => _GoldShopPageState();
}

class _GoldShopPageState extends State<GoldShopPage> {
  @override
  void initState() {
    super.initState();
    // 进页面自己取一次：不取的话第一次打开永远显示「从未购买」，看着像功能没生效
    widget.model.refreshGoldState();
  }

  static String _time(Object? v) {
    if (v is! num) return kGoldShopNever;
    final d = DateTime.fromMillisecondsSinceEpoch((v.toDouble() * 1000).round());
    String two(int n) => n.toString().padLeft(2, '0');
    return '${d.year}-${two(d.month)}-${two(d.day)} ${two(d.hour)}:${two(d.minute)}';
  }

  Widget _packRow(BuildContext context, String title, Map<Object?, Object?>? row) {
    Widget line(String label, Object? v) => Padding(
        padding: const EdgeInsets.only(top: 2),
        child: Row(children: [
          Text(label, style: Theme.of(context).textTheme.bodySmall),
          const SizedBox(width: 8),
          Expanded(
              child: Text(_time(v),
                  textAlign: TextAlign.right,
                  style: Theme.of(context).textTheme.bodyMedium)),
        ]));
    return Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title, style: Theme.of(context).textTheme.titleSmall),
          line(kGoldShopNextDue, row?['next_due']),
          line(kGoldShopLastBuy, row?['last_purchase']),
        ]));
  }

  @override
  Widget build(BuildContext context) {
    final m = widget.model;
    final cs = Theme.of(context).colorScheme;
    final st = m.goldState;
    final packs = (st?['packs'] as Map?)?.cast<Object?, Object?>();
    final err = st?['error'];
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Expanded(child: ConfigPage(model: m, only: 'settings', onlyGroup: kGroupGoldShop)),
      Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 16),
          // 走 cardTheme（透明底 + 12dp 圆角 + outlineVariant 描边），
          // 与开发者选项的「当前状态」卡同一套外观 —— 原来这里是
          // surfaceContainerHighest 35% 底色、无描边，两张卡看着不是同一种东西。
          child: Card(
              margin: EdgeInsets.zero,
              child: Padding(
                  padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
                  child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        // 副标题不再在这里念第二遍（入口行已经说过），只留刷新钮
                        Row(children: [
                          const Spacer(),
                          IconButton(
                              key: const ValueKey('gold-shop-refresh'),
                              tooltip: kGoldShopRefresh,
                              onPressed: () => m.refreshGoldState(),
                              icon: const Icon(Icons.refresh)),
                        ]),
                        if (err != null)
                          Padding(
                              padding: const EdgeInsets.symmetric(vertical: 6),
                              child: Text('$kGoldShopUnreadable：$err',
                                  style: Theme.of(context)
                                      .textTheme
                                      .bodySmall
                                      ?.copyWith(color: cs.error)))
                        else ...[
                          _packRow(context, kGoldShopPack10,
                              (packs?['10'] as Map?)?.cast<Object?, Object?>()),
                          _packRow(context, kGoldShopPack1,
                              (packs?['1'] as Map?)?.cast<Object?, Object?>()),
                        ],
                      ])))),
    ]);
  }
}

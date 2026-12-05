/// 标题栏：深浅色那颗与「实验版」角标
part of '../main.dart';

class _TitleBar extends StatelessWidget {
  const _TitleBar({required this.model});
  final AppModel model;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    // 关键：DragToMoveArea 只能盖住标题栏的空白部分。
    // 之前整条 42px 都在拖拽区里，配色弹层关闭后会残留一个没有 up 的指针，
    // 之后点左侧导航会被当成拖拽吞掉 —— 就是"换配色后侧栏没反应"的成因。
    return Container(
      height: 42,
      color: cs.surfaceContainer,
      padding: const EdgeInsets.symmetric(horizontal: 10),
      child: Row(children: [
        Expanded(
          child: DragToMoveArea(
            child: Row(children: [
              Icon(Icons.flight_takeoff, size: 18, color: cs.primary),
              const SizedBox(width: 8),
              Text(kAppDisplayName, style: tx(context, (t) => t.titleMedium)),
              const SizedBox(width: 6),
              Container(
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 1),
                  decoration: BoxDecoration(
                      color: cs.secondaryContainer,
                      borderRadius: BorderRadius.circular(4)),
                  child: Text(kTitleBarBetaBadge,
                      style: tx(context, (t) => t.labelSmall,
                          color: cs.onSecondaryContainer))),
            ]),
          ),
        ),
        // 以下全部在拖拽区之外
        // 顶栏的「配色」弹层已按用户要求暂时去掉（2026-11-08）：
        // 配色统一走 设置 → 外观/主题 那一份控件，标题栏只留深浅色这一颗。
        IconButton(
          icon: Icon(model.dark ? Icons.dark_mode : Icons.light_mode),
          tooltip: kTitleBarDarkToggleTooltip,
          onPressed: () {
            model.dark = !model.dark;
            model.saveConfig();
          },
        ),
        IconButton(
            icon: const Icon(Icons.remove), onPressed: () => windowManager.minimize()),
        IconButton(icon: const Icon(Icons.close), onPressed: () async {
          await model.shutdownForClose();
          try {
            await windowManager.close();
          } catch (_) {
            // window_manager 的插件从没接进 Windows runner（windows/CMakeLists.txt
            // 里没有它），close() 必抛 MissingPluginException —— 以前这一抛的后果是
            // "点了 ✕ 引擎被杀了、窗口还留在屏幕上"。兜底走系统退出。
            await SystemNavigator.pop();
          }
        }),
      ]),
    );
  }
}

/// 开发者选项：开发者开关、自动领取金币与手机通知。
part of '../main.dart';

class DeveloperSettingsPage extends StatelessWidget {
  const DeveloperSettingsPage({super.key, required this.model});

  final AppModel model;

  @override
  Widget build(BuildContext context) {
    final m = model;
    return DefaultTabController(
      length: 3,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TabBar(
            isScrollable: true,
            tabs: [
              Tab(
                key: const ValueKey('developer-tab-main'),
                text: kGroupDeveloper,
              ),
              Tab(
                key: const ValueKey('developer-tab-gold'),
                text: kGroupGoldShop,
              ),
              Tab(
                key: const ValueKey('developer-tab-notify'),
                text: kGroupMobileNotify,
              ),
            ],
          ),
          Expanded(
            child: TabBarView(
              children: [
                _DeveloperMainTab(model: m),
                GoldShopPage(model: m),
                ConfigPage(
                  model: m,
                  only: 'settings',
                  onlyGroup: kGroupMobileNotify,
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _DeveloperMainTab extends StatelessWidget {
  const _DeveloperMainTab({required this.model});

  final AppModel model;

  @override
  Widget build(BuildContext context) {
    final m = model;
    final cs = Theme.of(context).colorScheme;
    final developerMode = m.config['developer_mode_enabled'] == true;
    final rpcDiagnostics =
        m.config['developer_rpc_diagnostics_enabled'] == true;
    final dryRunConfigured = m.config['developer_dry_run_enabled'] == true;
    final dryRunEffective = m.stats['dry_run'] == true;
    final dryRunText = dryRunConfigured == dryRunEffective
        ? kDeveloperDryRunEffectiveValue
        : kDeveloperDryRunPendingValue;

    Widget statusRow(String label, String value) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 5),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 92,
            child: Text(
              label,
              style: tx(
                context,
                (t) => t.bodySmall,
                color: cs.onSurfaceVariant,
              ),
            ),
          ),
          Expanded(child: Text(value, style: tx(context, (t) => t.bodySmall))),
        ],
      ),
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Expanded(
          child: ConfigPage(
            model: m,
            only: 'settings',
            onlyGroup: kGroupDeveloper,
          ),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 16),
          child: Card(
            margin: EdgeInsets.zero,
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(
                    kDeveloperStatusTitle,
                    style: Theme.of(context).textTheme.titleSmall,
                  ),
                  const SizedBox(height: 6),
                  statusRow(
                    kDeveloperFrontendLogLabel,
                    developerMode
                        ? kDeveloperFrontendLogDetailedValue
                        : kDeveloperFrontendLogValue,
                  ),
                  statusRow(
                    kDeveloperRpcStatusLabel,
                    rpcDiagnostics
                        ? kDeveloperRpcOnValue
                        : kDeveloperRpcOffValue,
                  ),
                  statusRow(kDeveloperDryRunStatusLabel, dryRunText),
                  statusRow(
                    kDeveloperBackendLogLabel,
                    '$kDeveloperBackendLogValue\n${m.engine.state.logPath ?? kDeveloperLogPathUnavailable}',
                  ),
                ],
              ),
            ),
          ),
        ),
      ],
    );
  }
}

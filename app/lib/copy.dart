/// 用户可见文案的唯一去处（pass 1：配置字段的 label / hint / desc / unit）。
///
/// 为什么是 `const String` 而不是运行时查表：`design.dart` 的 `configGroups` 整张表是 `const`，
/// 里面的文案必须是编译期常量。将来要接 `gen-l10n`，换的是这个文件的后端，调用点不动。
///
/// 还没进来的：`CfgGroup` 标题与 `options` 显示名（pass 2）、带插值的句子、
/// 运行时日志句（`protocol/engine_client.dart` 的 `_push` —— 那是日志不是文案，有意不动）。
library;

import 'version.dart';

/// ── pass 2：分组标题、选项显示名、只读键说明 ──

/// 分组标题 机场与轮转
const String kGroupAirportRotation = '机场与轮转';

/// 分组 机场与轮转 的 note
const String kGroupAirportRotationNote = '换机场时有一两分钟不在任务上；表里只有一个机场等于没轮转。';

/// 分组标题 防卡死
const String kGroupAntiStuck = '防卡死';

/// 分组 防卡死 的 note
const String kGroupAntiStuckNote = '这些管的是这一轮跑得稳不稳。';

/// 分组标题 外观
const String kGroupAppearance = '外观';

/// 分组 外观 的 note
const String kGroupAppearanceNote = '深浅色在标题栏也有同一个入口，两处改的是同一份设置；配色只在外观页改。';

/// 分组标题 按类别处理
const String kGroupByCategory = '按类别处理';

/// 分组标题 设备与方案
const String kGroupDevicePlan = '设备与方案';

/// 分组 设备与方案 的 note
const String kGroupDevicePlanNote = '路径和连接目标改了要重启脚本才生效。';

/// 分组标题 防检测设置
const String kGroupFeel = '防检测设置';

/// 分组标题 自动领取金币
const String kGroupGoldShop = '自动领取金币';

/// 分组 自动领取金币 的 note
const String kGroupGoldShopNote =
    '到冷却自动进商店用银币买金币：10 金币档 7 天、1 金币档 24 小时；买前核对弹窗内容与余额差，对不上就放弃。';

/// 分组 防检测设置 的 note
const String kGroupFeelNote = '这些管的是模拟人手的时长与抖动。';

/// 分组标题 通知
const String kGroupMobileNotify = '通知';

/// 分组 通知 的 note
const String kGroupMobileNotifyNote = '默认全关，按需开启；脚本严重错误、运行报错与自动停止时会发提醒。';

/// 分组标题 不起飞模式
const String kGroupNoTakeoff = '不起飞模式';

/// 分组标题 任务与航线
const String kGroupTaskRoute = '任务与航线';

/// 分组标题 塔台与延迟
const String kGroupTowerDelay = '塔台与延迟';

/// 分组 塔台与延迟 的 note
const String kGroupTowerDelayNote = '塔台剩余时间按实测排程，不是固定 30 分钟一轮。';

/// hiddenConfigKeys['active_branch']
const String kHiddenConfigKeysActiveBranch = '当前执行分支，运行时改写';

/// hiddenConfigKeys['auto_delay_count']
const String kHiddenConfigKeysAutoDelayCount = '续延计数，运行时累加';

/// hiddenConfigKeys['gold_remind_last_daily_hour']
const String kHiddenConfigKeysGoldRemindLastDailyHour = '金币提醒·上次日结的小时';

/// hiddenConfigKeys['gold_remind_last_weekly_week']
const String kHiddenConfigKeysGoldRemindLastWeeklyWeek = '金币提醒·上次周结的周数';

/// hiddenConfigKeys['initial_device_paths_detected']
const String kHiddenConfigKeysInitialDevicePathsDetected = '首次设备路径探测是否完成';

/// hiddenConfigKeys['last_manual_adb_target']
const String kHiddenConfigKeysLastManualAdbTarget = '上一次手动输入的 ADB 目标';

/// hiddenConfigKeys['popup_shown']
const String kHiddenConfigKeysPopupShown = '首次提示是否弹过';

/// hiddenConfigKeys['theme']
const String kHiddenConfigKeysTheme = '实际生效的深浅色档，由主题模式联动写入';

/// hiddenConfigKeys['ui_column_widths']
const String kHiddenConfigKeysUiColumnWidths = '列表列宽，拖动列边界时写入';

/// 字段 mobile_notify_provider 的选项 'dingtalk'
const String kMobileNotifyProviderOptDingtalk = '钉钉';

/// 字段 mobile_notify_provider 的选项 'wecom'
const String kMobileNotifyProviderOptWecom = '企业微信';

/// 字段 screenshot_method 的选项 'nemu_ipc'
const String kScreenshotMethodOptNemuIpc = 'nemu_ipc（MuMu 专用，最快）';

/// sidebarCategories['cargo']
const String kSidebarCategoriesCargo = '📦 货机';

/// sidebarCategories['event']
const String kSidebarCategoriesEvent = '🔵 活动飞机';

/// sidebarCategories['favorites']
const String kSidebarCategoriesFavorites = '❤️ 喜爱/合约';

/// sidebarCategories['fleet']
const String kSidebarCategoriesFleet = '⚠️ 机队';

/// sidebarCategories['passenger']
const String kSidebarCategoriesPassenger = '✈️ 客机';

/// sidebarCategories['players']
const String kSidebarCategoriesPlayers = '🟢 其他玩家';

/// 字段 theme_mode 的选项 'dark'
const String kThemeModeOptDark = '深色';

/// 字段 theme_mode 的选项 'light'
const String kThemeModeOptLight = '浅色';

/// 字段 theme_mode 的选项 'system'
const String kThemeModeOptSystem = '自动';

/// 字段 thinking_mode 的选项 '0'
const String kThinkingModeOpt0 = '关闭';

/// 字段 thinking_mode 的选项 '1'
const String kThinkingModeOpt1 = '短 0.04–0.1s';

/// 字段 thinking_mode 的选项 '2'
const String kThinkingModeOpt2 = '中 0.3–1.0s';

/// 字段 thinking_mode 的选项 '3'
const String kThinkingModeOpt3 = '长 0.8–2.0s';


/// 配置字段 `2d_mode`
const String k2dModeDesc = '处理前把机场视角切到 2D，关掉就切回 3D。';

/// 配置字段 `2d_mode`
const String k2dModeLabel = '切到 2D 视角';

/// 配置字段 `adb_path`
const String kAdbPathHint = '留空自动查找 ADB；修改后需重启脚本';

/// 配置字段 `adb_path`
const String kAdbPathLabel = 'ADB 路径';

/// 配置字段 `airport_rotation`
const String kAirportRotationDesc = '至少两段才会真的轮换；一段最短 5 分钟。';

/// 配置字段 `airport_rotation_enabled`
const String kAirportRotationEnabledDesc = '开 = 脚本在跑时，每在当前机场待够下面的分钟数，就自动换到表里下一个。' '没启动不计时，按启动那一下从头算。';

/// 配置字段 `airport_rotation_enabled`
const String kAirportRotationEnabledLabel = '机场轮转';

/// 配置字段 `airport_rotation`
const String kAirportRotationLabel = '轮转表';

/// 配置字段 `anti_stuck_enabled`
const String kAntiStuckEnabledDesc = '卡住到一定程度先自救（找领奖图标），救不回来就自动停机。';

/// 配置字段 `anti_stuck_enabled`
const String kAntiStuckEnabledLabel = '卡住时自动自救与停机';

/// 配置字段 `anti_stuck_threshold`
const String kAntiStuckThresholdDesc = '调大更迟钝，调小更容易误判。';

/// 配置字段 `anti_stuck_threshold`
const String kAntiStuckThresholdLabel = '连续卡顿几次开始自救';

/// 配置字段 `auto_delay_enabled`
const String kAutoDelayEnabledDesc = '开 = 按间隔自动进塔台续延；关 = 只盯着塔台状态，不进去点。';

/// 配置字段 `auto_delay_enabled`
const String kAutoDelayEnabledLabel = '塔台自动续延';

/// 配置字段 `auto_delay_units`
const String kAutoDelayUnitsDesc = '1 档 = 10 分钟：每隔 N 分钟进塔台把 4 个控制器延长 N 分钟。';

/// 配置字段 `auto_delay_units`
const String kAutoDelayUnitsLabel = '续延档位';

/// 配置字段 `bonus_staff`
const String kBonusStaffDesc = '分配地勤时自动勾选加成项。';

/// 配置字段 `bonus_staff`
const String kBonusStaffLabel = '加成地勤';

/// 配置字段 `cancel_stand_filter`
const String kCancelStandFilterDesc = '塔台关着时不挑机型，停机位里的飞机全部处理。';

/// 配置字段 `cancel_stand_filter`
const String kCancelStandFilterLabel = '塔台关闭时筛选全部飞机';

/// 配置字段 `category_processing_enabled`
const String kCategoryProcessingEnabledDesc = '开启后只处理下面勾选的类别，按顺序轮换。';

/// 配置字段 `category_processing_enabled`
const String kCategoryProcessingEnabledLabel = '启用按类别处理';

/// 配置字段 `category_selection`
const String kCategorySelectionDesc = '至少勾 2 个类别才会轮换；只勾 1 个就固定处理那一类。';

/// 配置字段 `category_selection`
const String kCategorySelectionLabel = '类别勾选';

/// 配置字段 `click_jitter`
const String kClickJitterDesc = '点击落点的随机偏移半径（像素），模拟人手不稳。';

/// 配置字段 `click_jitter`
const String kClickJitterLabel = '点击抖动';

/// 配置字段 `control_method`
const String kControlMethodDesc = '向模拟器发点击的方式，只有这两种可用。';

/// 配置字段 `control_method`
const String kControlMethodLabel = '触控方案';

/// 配置字段 `delay_bribe`
const String kDelayBribeDesc = '延误航班改用贿赂立刻放行，不再干等。';

/// 配置字段 `delay_bribe`
const String kDelayBribeLabel = '延迟行贿';

/// 配置字段 `error_restart_enabled`
const String kErrorRestartEnabledDesc = '统计时间窗内错误达到设定次数，就重启游戏进程。';

/// 配置字段 `error_restart_enabled`
const String kErrorRestartEnabledLabel = '错误频繁自动重启游戏';

/// 配置字段 `error_restart_threshold`
const String kErrorRestartThresholdLabel = '重启触发次数';

/// 配置字段 `error_restart_window_min`
const String kErrorRestartWindowMinLabel = '统计时间窗';

/// 配置字段 `gold_remind_enabled`
const String kGoldRemindEnabledLabel = '启用金币/周结提醒';

/// 配置字段 `gold_shop_enabled`
const String kGoldShopEnabledLabel = '启用自动领取金币';

/// 金币子页：这一档下次可买的时间
const String kGoldShopNextDue = '下次可买';

/// 金币子页：这一档上次买成的时间
const String kGoldShopLastBuy = '上次购买';

/// 金币子页：没有购买记录时的说法（不补 0，也不补 N/A）
const String kGoldShopNever = '从未购买';

/// 金币子页：1 金币档
const String kGoldShopPack1 = '1 金币档';

/// 金币子页：10 金币档
const String kGoldShopPack10 = '10 金币档';

/// 金币子页：刷新按钮
const String kGoldShopRefresh = '刷新';

/// 金币子页：状态文件读不出时的说法
const String kGoldShopUnreadable = '状态文件读不出';

/// 配置字段 `leave_auto_pause`
const String kLeaveAutoPauseDesc = '前台不是游戏时自动暂停，回到游戏再继续。';

/// 配置字段 `leave_auto_pause`
const String kLeaveAutoPauseLabel = '离开游戏自动暂停';

/// 配置字段 `windows_notify_enabled`
const String kWindowsNotifyEnabledLabel = '启用 Windows 通知';

/// 配置字段 `windows_notify_enabled`
const String kWindowsNotifyEnabledDesc = '异常时用系统通知提醒，不需要额外配置。';

/// 配置字段 `mobile_notify_enabled`
const String kMobileNotifyEnabledLabel = '启用手机报错提醒';

/// 配置字段 `mobile_notify_enabled`
const String kMobileNotifyEnabledDesc = '异常时推送到企业微信或钉钉机器人。';

/// 配置字段 `mobile_notify_keyword`
const String kMobileNotifyKeywordDesc = '有的机器人要求消息里含指定关键词才放行。';

/// 配置字段 `mobile_notify_keyword`
const String kMobileNotifyKeywordLabel = '关键词（可选）';

/// 配置字段 `mobile_notify_provider`
const String kMobileNotifyProviderDesc = '只支持这两家机器人。';

/// 配置字段 `mobile_notify_provider`
const String kMobileNotifyProviderLabel = '推送服务商';

/// 配置字段 `mobile_notify_webhook`
const String kMobileNotifyWebhookDesc = '含密钥，只存在本机，界面不回显全文。';

/// 配置字段 `mobile_notify_webhook`
const String kMobileNotifyWebhookLabel = 'Webhook 地址';

/// 通知页三张渠道卡与测试行
const String kNotifyCardWindows = 'Windows 通知';
const String kNotifyCardWindowsSub = '异常时用系统通知提醒，不需要额外配置。';
const String kNotifyCardMobile = '手机推送';
const String kNotifyCardMobileSub = '异常时推送到企业微信或钉钉机器人。';
const String kNotifyCardSchedule = '定时统计与金币提醒';
const String kNotifyCardScheduleSub = '定时触发暂未启用，下方设置只保留待用。';
const String kNotifyTestRow = '发送测试通知';
const String kNotifyTestRowSub = '立刻发一条测试消息，验证这个渠道是否打通。';
const String kNotifyTestSend = '发送';
const String kNotifyNoReply = '桥没有回包，先确认引擎已连接。';

/// 配置字段 `mobile_stats_report_enabled`
const String kMobileStatsReportEnabledLabel = '启用定时统计汇报';

/// 配置字段 `mobile_stats_report_enabled`
const String kMobileStatsReportEnabledDesc = '定时汇报暂未启用，开启也只保存设置。';

/// 配置字段 `gold_remind_enabled`
const String kGoldRemindEnabledDesc = '定时金币提醒暂未启用。';

/// 配置字段 `mobile_stats_report_hours`
const String kMobileStatsReportHoursLabel = '汇报间隔';

/// 配置字段 `mobile_stats_report_hours`
const String kMobileStatsReportHoursUnit = '小时';

/// 配置字段 `mumu_path`
const String kMumuPathLabel = 'MuMu 路径';

/// 配置字段 `no_takeoff_auto_logout_interval`
const String kNoTakeoffAutoLogoutIntervalDesc = '不起飞模式下每隔多少分钟小退一次。';

/// 配置字段 `no_takeoff_auto_logout_interval`
const String kNoTakeoffAutoLogoutIntervalLabel = '自动小退间隔';

/// 配置字段 `no_takeoff_logout_enabled`
const String kNoTakeoffLogoutEnabledDesc = '不开不起飞模式，也能按间隔单独小退一次。';

/// 配置字段 `no_takeoff_logout_enabled`
const String kNoTakeoffLogoutEnabledLabel = '启用独立小退';

/// 配置字段 `no_takeoff_mode`
const String kNoTakeoffModeDesc = '只做接机和待飞侧的活，不真的放飞；筛选策略会跟着变。';

/// 配置字段 `no_takeoff_mode`
const String kNoTakeoffModeLabel = '启用不起飞模式';

/// 配置字段 `no_takeoff_switch_interval`
const String kNoTakeoffSwitchIntervalDesc = '在两类活之间轮换的间隔（秒）。';

/// 配置字段 `no_takeoff_switch_interval`
const String kNoTakeoffSwitchIntervalLabel = '轮切间隔';

/// 配置字段 `no_takeoff_switch_interval`
const String kNoTakeoffSwitchIntervalUnit = '秒';

/// 配置字段 `public_adb_targets`
const String kPublicAdbTargetsHint = 'ip:port，多个用逗号或分号';

/// 配置字段 `public_adb_targets`
const String kPublicAdbTargetsLabel = '公共 ADB 目标';

/// 配置字段 `random_task_order`
const String kRandomTaskOrderDesc = '每轮打乱待处理航班顺序，避免总从同一架开始。';

/// 配置字段 `random_task_order`
const String kRandomTaskOrderLabel = '随机任务选择';

/// 配置字段 `route_auto_pause`
const String kRouteAutoPauseDesc = '停在航线管理界面时自动暂停，免得在里面乱点。';

/// 配置字段 `route_auto_pause`
const String kRouteAutoPauseLabel = '航线管理界面自动暂停';

/// 配置字段 `route_back_minutes`
const String kRouteBackMinutesDesc = '在这个界面待超过设定分钟数就自动退回主界面。';

/// 配置字段 `route_back_minutes`
const String kRouteBackMinutesLabel = '无操作自动返回';

/// 配置字段 `route_back_minutes`
const String kRouteBackMinutesUnit = '分钟';

/// 配置字段 `screenshot_method`
const String kScreenshotMethodDesc = '取画面越快，离场扫描漏得越少。';

/// 配置字段 `screenshot_method`
const String kScreenshotMethodLabel = '截图方案';

/// 配置字段 `skip_staff`
const String kSkipStaffDesc = '分配完不再回读确认，快一些，漏判时也不会提示。';

/// 配置字段 `skip_staff`
const String kSkipStaffLabel = '跳过地勤分配验证';

/// 配置字段 `skip_unassigned`
const String kSkipUnassignedDesc = '没分到地勤的航班直接跳过，不反复回头试。';

/// 配置字段 `skip_unassigned`
const String kSkipUnassignedLabel = '跳过未分配航班';

/// 配置字段 `slide_min`
const String kSlideMinDesc = '一次滑动的随机时长区间（毫秒）。';

/// 配置字段 `slide_min`
const String kSlideMinLabel = '滑动耗时';

/// 配置字段 `speed_mode`
const String kSpeedModeDesc = '动作更快，但出错更难察觉；建议只在盯着的时候开。';

/// 配置字段 `speed_mode`
const String kSpeedModeLabel = '速度优化';

/// 配置字段 `standalone_logout_interval`
const String kStandaloneLogoutIntervalDesc = '独立小退的间隔（分钟），与上面那条各自计时。';

/// 配置字段 `standalone_logout_interval`
const String kStandaloneLogoutIntervalLabel = '独立小退间隔';

/// 配置字段 `swipe_jitter`
const String kSwipeJitterDesc = '滑动起止点的随机偏移半径，比点击抖得更大一点。';

/// 配置字段 `swipe_jitter`
const String kSwipeJitterLabel = '滑动抖动';

/// 配置字段 `theme_mode`
const String kThemeModeDesc = '选「自动」会随 Windows 的深浅色变化；只影响界面。';

/// 配置字段 `theme_mode`
const String kThemeModeLabel = '主题模式';

/// 配置字段 `thinking_mode`
const String kThinkingModeDesc = '每步动作之间插一段随机停顿，选档即可。';

/// 配置字段 `thinking_mode`
const String kThinkingModeLabel = '随机思考时间';

const String kConfirmGuardMsLabel = '确认后防连点间隔';

const String kConfirmGuardMsDesc = '点完机位确认/选择后至少等这么久且画面有更新才进行下一次点击（50–1000ms）。';

/// 配置字段 `tower_open_stand_only`
const String kTowerOpenStandOnlyDesc = '塔台 4 个控制器都开着时，停机位只处理待飞的。';

/// 配置字段 `tower_open_stand_only`
const String kTowerOpenStandOnlyLabel = '塔台开启时仅筛选待飞';

/// 配置字段 `ui_seed`
const String kUiSeedDesc = '整套配色由这一个颜色派生。';

/// 配置字段 `ui_seed`
const String kUiSeedLabel = '配色';

/// 配置字段 `vehicle_buy`
const String kVehicleBuyDesc = '地勤需求里带载具时自动购买。';

/// 配置字段 `vehicle_buy`
const String kVehicleBuyLabel = '购买载具';

/// ── pass 3：术语表 ──
///
/// 为什么只做这十个：`main.dart` 里 192 处中文串有 171 种各只出现一次，而且一大半是
/// 带运行时变量的诊断行。把一次性整句换成 `kOverviewPageText37` 这种名字，今天只减可读性、
/// 换一个假想的第二语言。术语不一样：同一个概念在两处写成两种说法，是用户能看见的漂移，
/// 也是 `app/test/copy_terms_test.dart` 钉住的东西。

const String kTermRotation = '轮转';
const String kTermOverview = '总览';
const String kTermConfig = '配置';
const String kTermSettings = '设置';
const String kTermQuickSettings = '快速设置';
const String kTermSave = '保存';
const String kTermCancel = '取消';
const String kTermAddSegment = '加一段';
const String kTermCodeMissing = '未填三字码';
const String kTermLogs = '日志';

/// 「N 分钟」在三处渲染同一个数，写法必须一致。
String termMinutes(int n) => '$n 分钟';

/// ── 版本可见性（B7+B8）──
///
/// 措辞放这儿，值放 `version.dart`：出问题时第一句要问的就是「你那是哪一版、哪一笔提交」，
/// 所以这两串常驻在关于页，报障时看得见。

const String kAppDisplayName = 'Better WOA';

/// 应用自己声明的标题（带版本后缀）。注意 Windows 上**这条目前不会生效**：
/// `window_manager` 从没接进 Windows 构建（`windows/CMakeLists.txt` 里没有它），
/// `WindowOptions.title` 只是留在 Dart 侧的声明；屏幕上那条 OS 标题栏来自
/// `windows/runner/main.cpp`，现在写死的还是 `woa_better`，没有版本串。
/// 所以报障要的版本与提交号看关于页那一行（[versionLine]）。
const String kAppWindowTitle = '$kAppDisplayName · $appVersion';

/// 关于页那完整一行（提交号只有这儿放得下）
String versionLine(String version, String gitSha) =>
    '版本 $version · 提交 $gitSha';

/// ── 关于页 ──
///
/// 这一段只放"关于页上会渲染的句子"。许可与署名的条目在 `about_notices.dart`：
/// 那是数据表（名称/许可/用途/链接），不是文案，表里任何一条改一个词都要同步
/// 仓库根的 THIRD_PARTY_NOTICES.md。

/// 设置页入口行「关于」的标题与副标题（子页页头复用标题常量）
const String kAboutTitle = '关于';
const String kAboutSub = '版本、许可与署名、仓库与反馈入口';

/// 应用自己的许可声明
const String kAboutLicenseBadge = 'GPL-3.0';
const String kAboutOwnLicense = '本程序按 GNU GPL v3 发布，完整条文见仓库根的 LICENSE。';

/// 第三方来源摘要块的标题（入口行与子页页头共用）、副标题与小标题
const String kAboutNoticesTitle = '第三方来源与署名';
const String kAboutNoticesSub = '5 条来源、复制的文件与完整清单入口';
const String kAboutCopiedFilesTitle = '其中逐字或改写复制的文件';
const String kAboutNoticesFull = '完整清单与改动说明见 THIRD_PARTY_NOTICES.md';

/// 外链块的标题与三条链接的标题
const String kAboutLinksTitle = '仓库与反馈';
const String kAboutLinkRepo = '项目仓库';
const String kAboutLinkIssues = '问题反馈';
const String kAboutLinkNotices = '第三方清单';

/// 外链打开失败时的说法（浏览器没起来、或链接被系统拦下）
const String kAboutOpenFailed = '打不开这个链接';

/// 「检查更新」按钮：仅开发者模式可见，按下只打开 Releases 页面
const String kAboutCheckUpdate = '前往 Releases 页面';

/// 开发者选项里的显示开关
const String kDeveloperShowCheckUpdateLabel = '关于页显示「检查更新」';
const String kDeveloperShowCheckUpdateDesc =
    '打开后关于页多一个按钮，按下只是打开 GitHub Releases 页面，不联网比对版本。';

/// ── pass 4：界面 chrome 文案（按钮 / 运行状态 / 本场统计卡片标签）──
/// 来源是 main.dart 各页里写死的中文字面量，逐页往里收；调用点只留标识符。
const String kBtnScan = '扫描';
const String kBtnStart = '启动';
const String kBtnStop = '停止';
const String kBtnPause = '暂停';
const String kBtnResume = '继续';

/// 运行状态的三种说法
const String kStateRunning = '运行中';
const String kStateStandby = '待命';
const String kStateDisconnected = '未连接';

/// 总览页：设备卡片
const String kOverviewDevice = '设备';
const String kOverviewDeviceHint = '选择设备';
const String kOverviewDeviceHintEmpty = '未发现设备（启动 MuMu 后点扫描）';
const String kOverviewLiveOutput = '实时输出';

/// 总览页：本场统计的卡片标签
const String kOverviewSessionStats = '本场统计';
const String kStatRuntime = '运行时长';
const String kStatApproach = '进场';
const String kStatDepart = '离场';
const String kStatStandStaff = '机位 / 地勤';
const String kStatRunState = '运行状态';
const String kStatTower = '塔台状态';
const String kTowerNotDetected = '未检测';
const String kTowerNotStarted = '塔台未启动';
const String kStatConfigFile = '配置文件';
const String kStatTotalOps = '总操作数';
const String kStatLoopEfficiency = '循环效率';
const String kStatDataSource = '数据来源';

/// 塔台剩余时间：一小时以内用分秒，达到一小时用小时分秒。
String towerRemainingText(int seconds) {
  final s = seconds < 0 ? 0 : seconds;
  final hours = s ~/ 3600;
  final minutes = (s % 3600) ~/ 60;
  final secs = s % 60;
  if (hours > 0) return '剩余 $hours小时$minutes分$secs秒';
  return '剩余 $minutes分$secs秒';
}

/// 塔台卡片文案。没有运行/没有检测证据时，绝不把旧缓存说成真实状态。
String towerStatusText(Map<String, Object?>? tower,
    {required bool running, required bool paused}) {
  if (!running || paused || tower?['detection_enabled'] != true) {
    return kTowerNotDetected;
  }
  if (tower?['state'] == 'off') return kTowerNotStarted;
  final raw = tower?['remaining_sec'];
  final remaining = raw is int ? raw : (raw is num ? raw.round() : null);
  if (tower?['state'] == 'on' && remaining != null) {
    return towerRemainingText(remaining);
  }
  return kTowerNotDetected;
}

/// 日志页两枚图标的说明
const String kLogsCopyAllTooltip = '复制全部日志';
const String kLogsFollowBottomTooltip = '回到底部并跟随新日志';

/// 设置页入口行的标题与摘要（title 用的是分组常量，这里只放摘要和新标题）
const String kSettingsAppearanceTitle = '外观/主题';
const String kSettingsAppearanceSub = '深浅色、配色、纯黑与文本缩放';
const String kSettingsFeelSub = '滑动时长、点击/滑动抖动、随机思考';
const String kSettingsAntiStuckSub = '连续告警自愈、离开自动暂停、错误频繁重启';
const String kSettingsDeviceSub = 'ADB/模拟器路径、截图与触控方案';
const String kSettingsNotifySub = '异常提醒、系统通知与手动测试';
const String kSettingsNotifyHint = '每张卡片右侧开关控制该渠道；点卡片展开设置与测试。';

/// 设置页入口行「自动领取金币」的副标题
const String kSettingsGoldShopSub = '银币换金币：两档冷却与下次可买时间';
const String kSettingsPageHint = '点一行进入对应设置；跟机场无关，改了对所有机场都生效';

/// 开发者选项
const String kGroupDeveloper = '开发者选项';
const String kGroupDeveloperNote = '集中管理测试功能与自动领取金币；开发者模式开启后，设置主页也会显示后一项入口。';
const String kSettingsDeveloperSub = '测试功能、详细日志与实验性设置';
const String kDeveloperModeLabel = '开发者模式';
const String kDeveloperModeDesc = '前端显示全部日志、取消重复折叠，并在设置主页显示自动领取金币入口。';
const String kDeveloperRpcDiagnosticsLabel = 'RPC 关键诊断';
const String kDeveloperRpcDiagnosticsDesc = '记录启停、配置和机场切换等关键请求；普通用户日志中仍会隐藏。';
const String kDeveloperDryRunLabel = '只读观察模式';
const String kDeveloperDryRunDesc = '抑制点击、滑动和破坏性命令；下次启动引擎后生效。';
const String kDeveloperCliControlLabel = '允许命令行接管';
const String kDeveloperCliControlDesc = '把本实例的控制端口写到本机数据目录，供命令行工具连接并操作；关闭时无头命令行仍可自行起桥。';
const String kDeveloperStatusTitle = '当前状态';
const String kDeveloperFrontendLogLabel = '前端日志';
const String kDeveloperFrontendLogValue = '普通用户清单';
const String kDeveloperFrontendLogDetailedValue = '详细（全部日志）';
const String kDeveloperRpcStatusLabel = 'RPC 诊断';
const String kDeveloperBackendLogLabel = '后端日志';
const String kDeveloperBackendLogValue = '全量原始日志';
const String kDeveloperLogPathUnavailable = '桥启动后显示路径';
const String kDeveloperRpcOnValue = '已开启';
const String kDeveloperRpcOffValue = '已关闭';
const String kDeveloperDryRunStatusLabel = '只读观察';
const String kDeveloperDryRunEffectiveValue = '已生效';
const String kDeveloperDryRunPendingValue = '下次启动生效';

/// ── pass 4：main 页（值由搬迁脚本按原字面量生成，未手抄）──
const String kConfigAutoSaveHint = '改完自动保存；部分项要重启脚本才生效';
const String kConfigEditingDefaultProfile = '正在编辑「我的默认」：没建档的机场都用这一套';
const String kConfigEngineDefaultNote = '（未设置，走引擎默认值）';
const String kConfigModuleAllFalse = '未设置，按全部关闭处理';
const String kConfigProfileDefault = '默认';
const String kConfigQuickHint = '改完自动保存';
const String kConfigReload = '重新读取';

/// ── pass 4：main 页（值由搬迁脚本按原字面量生成，未手抄）──
const String kRotationByMinutesRatio = '按分钟数比例';
const String kRotationCodeError = '要 3 个字母';
const String kRotationCodeExample = '如 ZRH';
const String kRotationCodeField = '机场三字码';
const String kRotationCodeHint = '必须 3 个字母；填错这一段会被引擎丢掉';
const String kRotationCurrent = '当前';
const String kRotationDeleteSegment = '删掉这一段';
const String kRotationDragToSort = '拖动排序';
const String kRotationDurationField = '待多久';
const String kRotationDurationHint = '5–1440 分钟；滑条只到 240，更长的直接填数字';
const String kRotationEditorDisabledHint = '先打开上面的「机场轮转」，这一段才能编辑。';
const String kRotationEditorEmpty = '先在左边加一段，再在这里填三字码和时长。';
const String kRotationEmptyList = '还没有段。至少填两行，轮换才会真的动。';
const String kRotationEngineIdle = '引擎没在跑';
const String kRotationFetching = '读取中…';
const String kRotationNextSegment = '下一段';
const String kRotationNoBaseline = '还没起算';
const String kRotationNoSegments = '还没有段';
const String kRotationNotInTable = '不在表上';
const String kRotationNotStarted = '脚本未启动，轮转计时静止';
const String kRotationNoteExample = '如 苏黎世（只给自己看）';
const String kRotationNoteField = '备注';
const String kRotationNoteHint = '只给自己看，不参与识别';
const String kRotationPausedHint = '暂停中，恢复后再计时';
const String kRotationPlanTitle = '轮转计划';
const String kRotationSwitching = '切换机场中…';
const String kRotationTimeline = '一轮时间轴';
const String kStateOff = '未开启';
const String kStateOn = '已开启';
const String kTermMoveDown = '下移';
const String kTermMoveUp = '上移';

/// ── pass 4：main 页（值由搬迁脚本按原字面量生成，未手抄）──
const String kStatusBusy = '处理中…';
const String kStatusEngineDisconnected = '引擎未连接';
const String kStatusEngineReady = '引擎就绪';
const String kStatusEngineRunning = '引擎运行中';
const String kTitleBarBetaBadge = '实验版';
const String kTitleBarDarkToggleTooltip = '深浅色';

/// ── pass 4：main 页（值由搬迁脚本按原字面量生成，未手抄）──
const String kTermConfirm = '确定';
const String kThemeDeleteSeedConfirm = '确定删除这套配色？';
const String kThemePaletteDialogTitle = '调色板';
const String kThemePureBlackLabel = '纯黑模式';
const String kThemeResetConfirm = '确定把主题色、自定义色与配色变体都恢复默认？';
const String kThemeSeedExists = '这套配色已经在列表里了';
const String kThemeTextScaleLabel = '文本缩放';
const String kThemeVariantDialogTitle = '主题色彩';
const String kVariantContent = '内容';
const String kVariantFidelity = '保真';
const String kVariantFruitSalad = '果盘';
const String kVariantMonochrome = '单色';
const String kVariantNeutral = '中性';
const String kVariantRainbow = '彩虹';
const String kVariantTonalSpot = '色调点';
const String kVariantVibrant = '鲜艳';

/// ── pass 4：main 页（值由搬迁脚本按原字面量生成，未手抄）──
const String kNumberDialogNeedInt = '要填整数';

/// ── pass 5：机场档管理浮窗（E）──
const String kAirportManageTooltip = '管理机场档（排序/删除）';
const String kAirportManageTitle = '管理机场档';
const String kAirportManageEmpty = '还没有建档的机场。用旁边的加号建一个。';
const String kAirportManageClose = '关闭';
const String kAirportCreateLabel = '建档';
const String kAirportCreateTitle = '新建一档';
const String kAirportCreateHint = '填 3 个大写字母。建档=复制现在生效的这一套值，以后改默认不影响它。';
const String kAirportDeleteLabel = '删除';
const String kAirportDeleteBody = '再点一次删除：删了之后这个机场走「我的默认」，档里那些值不再单独生效。';
const String kAirportDeleteCurrentBody =
    '再点一次删除：这个机场正是当前生效的那一档，删掉后它回退「我的默认」，识别到的机场不变。';
const String kAirportDeleteArmedTooltip = '再点一次确认删除';

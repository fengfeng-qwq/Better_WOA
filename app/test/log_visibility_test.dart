import 'package:flutter_test/flutter_test.dart';
import 'package:woa_better/protocol/engine_client.dart';

void main() {
  test('普通用户隐藏清单中的诊断日志', () {
    final policy = LogVisibilityPolicy();
    const hidden = <String>[
      '>>> [RPC] #12 config.apply {"auto_delay_enabled":true}',
      '>>> [扫描调试] 最终设备列表: []',
      '🔬 [只读] 已抑制 click (100,200)',
      '>>> [WOA_DEBUG] 正在进行截图与触控方案测试...',
      '>>> [nemu_ipc DEBUG] 已保存: E:/debug/nemu.png',
      '识别结果: pending_approach.png (分数: 0.91)',
      'click 使用 adb shell input tap logical=(100,200)',
      'swipe (100,200) -> (300,400) duration=250',
      '🔬 [轮转] 换机场：塔台状态已清零，8s 后按新机场重读',
      '[统计] 已跨 0 点，将统计写入 CSV',
      '保存统计数据失败: disk full',
      '📊 [OCR双跑] 100 次：一致 100 不一致 0 只有模板 0 只有onnx 0 '
          'onnx读不出 0（失败率 0.0%，目标<10%）两边都读不出 0｜均耗时 33ms',
    ];
    for (final line in hidden) {
      expect(policy.shouldShow(line), isFalse, reason: line);
    }
  });

  test('普通用户保留状态、告警和已确认的动作流水', () {
    final policy = LogVisibilityPolicy();
    const visible = <String>[
      '引擎就绪 pid=1234 job=ok config=已存在',
      '⚠️ [底层] 截图连续3次全部失败，尝试 ADB 重连...',
      '-> 执行动作: 分配机位 @ (490,770)',
      '-> ✅ 领取成功！',
      '[统计] ✈ 进场飞机: 12 架次',
      '... (后续重复消息已折叠)',
    ];
    for (final line in visible) {
      expect(policy.shouldShow(line), isTrue, reason: line);
    }
  });

  test('开发者模式显示全部且不折叠重复消息', () {
    final policy = LogVisibilityPolicy(developerMode: true);
    expect(policy.shouldShow('>>> [RPC] #12 config.apply {}'), isTrue);
    expect(policy.shouldShow('识别结果: pending_approach.png'), isTrue);
    expect(policy.foldDuplicates, isFalse);
    expect(LogVisibilityPolicy().foldDuplicates, isTrue);
  });
}

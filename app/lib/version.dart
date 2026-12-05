/// 构建时注入的版本与提交号 —— 真源只有两处：`pubspec.yaml`（版本）与 git（提交）。
///
/// 这两个值由构建命令用 `--dart-define` 传进来（CI 与本地构建都从 pubspec 读，不手填）。
/// 没传的时候是 `dev-build`：那是**故意的可见异常**，让人一眼认出"这个 exe 没注入版本"，
/// 而不是悄悄显示一个不知道从哪来的号。
library;

const String appVersion =
    String.fromEnvironment('APP_VERSION', defaultValue: 'dev-build');

const String appGitSha =
    String.fromEnvironment('GIT_SHA', defaultValue: 'dev-build');

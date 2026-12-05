"""安装器、分发与 Winget 模板的离线契约测试，不运行安装器。"""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


def section(text: str, name: str) -> str:
    match = re.search(
        rf"^\[{re.escape(name)}\][ \t]*\n(.*?)(?=^\[|\Z)",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if not match:
        raise AssertionError(f"缺少段落：{name}")
    return match.group(1)


class InstallerContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.installer = (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8")
        cls.usage = (ROOT / "packaging" / "使用说明.txt").read_text(encoding="utf-8")
        cls.workflow = (ROOT / ".github" / "workflows" / "build-verify-package.yml").read_text(
            encoding="utf-8"
        )
        cls.winget_path = ROOT / "packaging" / "BetterWOA.Better_WOA.yaml"
        cls.winget = cls.winget_path.read_text(encoding="utf-8")

    def test_fixed_identity_and_per_user_scope(self) -> None:
        required = (
            "AppId={{F5900A2C-AE74-4C5F-9A27-DA709F35E9FE}",
            "AppName=Better_WOA",
            "AppPublisher=Better_WOA Contributors",
            "PrivilegesRequired=lowest",
            "ArchitecturesAllowed=x64compatible",
            "ArchitecturesInstallIn64BitMode=x64compatible",
            r"DefaultDirName={localappdata}\Programs\Better_WOA",
        )
        for directive in required:
            with self.subTest(directive=directive):
                self.assertIn(directive, self.installer)
        self.assertNotIn(r"{commonappdata}\Better_WOA", self.installer)
        self.assertNotIn(r"{autopf}\Better_WOA", self.installer)

    def test_installer_output_name_is_versioned(self) -> None:
        self.assertIn("OutputBaseFileName=Better_WOA-{#AppVersion}-win-x64-setup", self.installer)

    def test_installer_has_no_invalid_app_end_name_directive(self) -> None:
        self.assertNotIn("AppEndName=", self.installer)

    def test_installer_sources_are_recursive_and_exclude_adb_and_private_data(self) -> None:
        files = section(self.installer, "Files")
        self.assertIn("Flags: ignoreversion recursesubdirs createallsubdirs", files)
        for name in (
            "woa_better.exe", "flutter_windows.dll", "data", "runtime", "bridge",
            "engine", "models", "tools", "使用说明.txt",
        ):
            with self.subTest(name=name):
                self.assertIn(name, files)
        self.assertIn(r"\adb_tools\*", files)
        for excluded in (".git", ".venv", "woa_samples", "release_assets", "*.log", "*.bmp"):
            with self.subTest(excluded=excluded):
                self.assertIn(excluded, self.installer)

    def test_installer_never_writes_or_deletes_user_data(self) -> None:
        self.assertNotIn(r"{appdata}\Better_WOA", self.installer)
        self.assertNotIn(r"{userappdata}\Better_WOA", self.installer)
        self.assertNotIn("[Dirs]", self.installer)
        self.assertNotIn("[Registry]", self.installer)
        self.assertIn(r"%APPDATA%\Better_WOA\adb\adb.exe", self.usage)
        self.assertIn("不会自动创建或修改", self.usage)

    def test_shortcuts_tasks_and_no_autorun(self) -> None:
        icons = section(self.installer, "Icons")
        self.assertIn(r"{autoprograms}\Better_WOA\Better_WOA.lnk", icons)
        self.assertIn(r"{autoprograms}\Better_WOA\卸载 Better_WOA.lnk", icons)
        tasks = section(self.installer, "Tasks")
        self.assertIn("Flags: unchecked", tasks)
        self.assertIn(r"{userdesktop}\Better_WOA.lnk", icons)
        run = section(self.installer, "Run")
        self.assertIn("Flags: nowait postinstall unchecked shellexec", run)
        self.assertEqual(len([line for line in run.splitlines() if line.strip()]), 1)
        self.assertNotIn("RunOnceId", self.installer)
        uninstall_delete = section(self.installer, "UninstallDelete")
        self.assertNotIn("{userdesktop}\\Better_WOA.lnk", uninstall_delete)

    def test_running_instance_blocks_install_without_restart_manager(self) -> None:
        self.assertIn("CloseApplications=no", self.installer)
        self.assertNotIn("CloseApplicationsFilter", self.installer)
        code = section(self.installer, "Code")
        self.assertIn("function InitializeSetup(): Boolean;", code)
        self.assertIn("FindWindowW@user32.dll stdcall", code)
        self.assertIn("function FindWindow(lpClassName: String; lpWindowName: String): HWND;", code)
        self.assertNotIn("PChar", code)
        self.assertIn("FindWindow('FLUTTER_RUNNER_WIN32_WINDOW', 'woa_better')", code)
        self.assertIn("MsgBox(", code)
        self.assertIn("Result := False;", code)
        self.assertNotIn("TerminateProcess", code)
        self.assertNotIn("taskkill", code)

    def test_license_and_info_files(self) -> None:
        self.assertIn("LicenseFile=..\\LICENSE", self.installer)
        self.assertIn("InfoBeforeFile=使用说明.txt", self.installer)
        self.assertIn("InfoAfterFile=使用说明.txt", self.installer)

    def test_chinese_language_file_is_vendored(self) -> None:
        self.assertIn('MessagesFile: "ChineseSimplified.isl"', self.installer)
        self.assertNotIn("compiler:Languages\\ChineseSimplified.isl", self.installer)
        self.assertTrue((ROOT / "packaging" / "ChineseSimplified.isl").is_file())
        self.assertTrue((ROOT / "packaging" / "ChineseSimplified.LICENSE").is_file())
        self.assertLess((ROOT / "packaging" / "ChineseSimplified.isl").stat().st_size, 20000)
        language = (ROOT / "packaging" / "ChineseSimplified.isl").read_text(encoding="utf-8")
        self.assertIn("[LangOptions]", language)
        self.assertIn("[Messages]", language)
        self.assertIn("LanguageName=简体中文", language)

    def test_workflow_compiles_installer_and_runs_silent_smoke_tests(self) -> None:
        self.assertIn("ISCC.exe", self.workflow)
        self.assertIn("/DAppVersion=", self.workflow)
        self.assertIn("/DSourceDir=", self.workflow)
        self.assertIn("/O", self.workflow)
        for switch in ("'/VERYSILENT'", "'/SUPPRESSMSGBOXES'", "'/NORESTART'", "'/SP-'"):
            with self.subTest(switch=switch):
                self.assertIn(switch, self.workflow)
        self.assertIn("woa-install.log", self.workflow)
        self.assertIn("woa-uninstall.log", self.workflow)
        self.assertIn("installer-upgrade-sentinel.txt", self.workflow)
        self.assertIn("WOA-installer-win64", self.workflow)
        self.assertIn('Add-Content -LiteralPath "$dir\\bridge\\bridge.py"', self.workflow)
        self.assertIn('(Get-FileHash -Algorithm SHA256 "$dir\\bridge\\bridge.py").Hash', self.workflow)
        self.assertIn('(Get-FileHash -Algorithm SHA256 "pkg\\bridge\\bridge.py").Hash', self.workflow)
        self.assertIn("$entry[0].DisplayVersion -ne $env:APP_VERSION", self.workflow)
        self.assertIn("Start-Process -FilePath $setup", self.workflow)
        self.assertIn("Start-Process -FilePath \"$dir\\unins000.exe\"", self.workflow)
        self.assertIn("-Wait -PassThru", self.workflow)
        self.assertIn("$process.ExitCode", self.workflow)
        self.assertIn("[Security.Cryptography.SHA256]::HashData([byte[]](9, 8, 7, 6))", self.workflow)
        self.assertIn("[Security.Cryptography.SHA256]::HashData([byte[]](1, 2, 3, 4))", self.workflow)
        self.assertNotIn("[Convert]::ToHexString([byte[]](9, 8, 7, 6))", self.workflow)
        self.assertNotIn("[Convert]::ToHexString([byte[]](1, 2, 3, 4))", self.workflow)
        self.assertNotIn('throw "静默安装失败：$LASTEXITCODE"', self.workflow)
        self.assertNotIn('throw "静默升级失败：$LASTEXITCODE"', self.workflow)
        self.assertNotIn('throw "静默卸载失败：$LASTEXITCODE"', self.workflow)

    def test_tag_release_asset_contract(self) -> None:
        release_assets = self.workflow.partition("      - name: 准备发布资产")[2]
        release_assets = release_assets.partition("      - uses:")[0]
        for name in (
            "Better_WOA-$version-win-x64.zip",
            "Better_WOA-$version-win-x64-setup.exe",
            "SHA256SUMS.txt", "release.json", "installer.json", "--installer",
        ):
            with self.subTest(name=name):
                self.assertIn(name, release_assets)
        self.assertIn("      - name: 准备发布资产", self.workflow)
        self.assertNotIn("      - name: 准备稳定版发布资产", self.workflow)

    def test_beta_creates_draft_prerelease(self) -> None:
        release_job = self.workflow.partition("\n  release:\n")[2]
        self.assertIn("if: needs.build.outputs.is_tag == 'true'", release_job)
        self.assertIn("draft: true", release_job)
        self.assertIn(
            "prerelease: ${{ needs.build.outputs.channel == 'beta' }}",
            release_job,
        )
        self.assertNotIn("prerelease: false", release_job)

    def test_beta_release_notes_are_generated_without_becoming_assets(self) -> None:
        release_job = self.workflow.partition("\n  release:\n")[2]
        self.assertIn("body_path: release-notes.md", release_job)
        for text in ("公开测试版", "未签名", "没有自动更新器", "暂不提交 Winget"):
            with self.subTest(text=text):
                self.assertIn(text, release_job)
        self.assertNotIn("generate_release_notes: true", release_job)

    def test_winget_singleton_matches_installer_and_platform_tools_dependency(self) -> None:
        self.assertTrue(self.winget.startswith(
            "# yaml-language-server: $schema=https://aka.ms/winget-manifest.singleton.1.12.0.schema.json"
        ))
        for value in (
            "PackageIdentifier: BetterWOA.Better_WOA",
            "PackageVersion: 1.0.0",
            "PackageLocale: en-US",
            "Publisher: Better_WOA Contributors",
            "PackageName: Better_WOA",
            "License: GPL-3.0-only",
            "ShortDescription: World of Airports 桌面自动化助手",
            "InstallerType: inno",
            "ManifestType: singleton",
            "ManifestVersion: 1.12.0",
            "Architecture: x64",
            "PackageIdentifier: Google.PlatformTools",
            "Silent: /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-",
        ):
            with self.subTest(value=value):
                self.assertIn(value, self.winget)
        self.assertNotIn("AppsAndFeaturesEntry", self.winget)
        self.assertNotIn("UninstallSwitches", self.winget)
        self.assertNotIn("UpgradeBehavior: uninstallPrevious", self.winget)
        self.assertIn('InstallerSha256: "', self.winget)
        self.assertRegex(self.winget, r"InstallerUrl: https://")
        self.assertFalse((ROOT / "packaging" / "BetterWOA.Better_WOA.installer.yaml").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)

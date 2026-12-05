# Move/resize a window to an exact physical size so that widget-test fractions
# map 1:1 onto screen pixels. PowerShell is made DPI-aware first, otherwise
# MoveWindow takes virtualised coordinates (this mismatch caused earlier
# misaligned screenshots).
param([Parameter(Mandatory=$true)][int]$Pid_,
      [Parameter(Mandatory=$true)][int]$W,
      [Parameter(Mandatory=$true)][int]$H,
      [int]$X=180, [int]$Y=60)
$sig=@'
using System;using System.Runtime.InteropServices;
public struct R3 { public int L,T,R,B; }
public static class U {
 [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
 [DllImport("user32.dll")] public static extern bool MoveWindow(IntPtr h,int x,int y,int w,int hh,bool repaint);
 [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out R3 r);
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
}
'@
Add-Type -TypeDefinition $sig
[void][U]::SetProcessDPIAware()
$p = Get-Process -Id $Pid_ -ErrorAction SilentlyContinue
if (-not $p) { Write-Output "ABORT noproc"; exit 1 }
# 窗口句柄在进程刚起来的那一两百毫秒里可能还是 Zero —— 早先这里直接 ABORT，
# 于是尺寸没摆正，后面按分数坐标点的全是偏的。重试而不是放弃。
# 注意 PowerShell 变量名不区分大小写：这里绝不能叫 $h，它会把参数 $H（高度）
# 覆盖成 HWND 数值，实测窗口被撑到整块屏幕。
$hwnd = [IntPtr]::Zero
for ($i = 0; $i -lt 20; $i++) {
  $p = Get-Process -Id $Pid_ -ErrorAction SilentlyContinue
  if (-not $p) { Write-Output "ABORT died"; exit 1 }
  $hwnd = $p.MainWindowHandle
  if ($hwnd -ne [IntPtr]::Zero) { break }
  Start-Sleep -Milliseconds 250
}
if ($hwnd -eq [IntPtr]::Zero) { Write-Output "ABORT nohwnd"; exit 2 }
[void][U]::SetForegroundWindow($hwnd)
Start-Sleep -Milliseconds 200
if (-not [U]::MoveWindow($hwnd,$X,$Y,$W,$H,$true)) { Write-Output "ABORT movefailed"; exit 3 }
Start-Sleep -Milliseconds 350
$r = New-Object R3
[void][U]::GetWindowRect($hwnd,[ref]$r)
Write-Output ("MOVED pid={0} want={1}x{2} rect={3},{4},{5},{6} size={7}x{8}" -f `
  $Pid_,$W,$H,$r.L,$r.T,$r.R,$r.B,($r.R-$r.L),($r.B-$r.T))

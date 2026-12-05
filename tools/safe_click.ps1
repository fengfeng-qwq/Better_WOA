# Safe clicker for the Flutter spike: resolves the target window's real rect, and
# refuses to click unless WindowFromPoint says the pixel belongs to OUR process.
# Blind absolute-coordinate clicking previously hit an unrelated on-screen window.
param([Parameter(Mandatory=$true)][int]$Pid_,
      [Parameter(Mandatory=$true)][double]$Fx,
      [Parameter(Mandatory=$true)][double]$Fy,
      [string]$Label='click')
$sig=@'
using System;using System.Runtime.InteropServices;
public struct R3 { public int L,T,Rt,B; }
public static class W3 {
 [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
 [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out R3 r);
 [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(POINT p);
 [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
 [DllImport("user32.dll")] public static extern IntPtr GetShellWindow();
 [DllImport("user32.dll")] public static extern bool SetCursorPos(int x,int y);
 [DllImport("user32.dll")] public static extern void mouse_event(uint f,uint d,uint x,uint y,IntPtr e);
 [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
}
public struct POINT { public int X; public int Y; }
'@
Add-Type -TypeDefinition $sig
[void][W3]::SetProcessDPIAware()

$p = Get-Process -Id $Pid_ -ErrorAction SilentlyContinue
if (-not $p) { Write-Output "ABORT noproc"; exit 1 }
$hwnd = $p.MainWindowHandle
if ($hwnd -eq [IntPtr]::Zero) { Write-Output "ABORT nohwnd"; exit 2 }
if (-not [W3]::IsWindowVisible($hwnd)) { Write-Output "ABORT hidden"; exit 3 }

$r = New-Object R3
# Prefer DWM extended frame bounds so fractional-DPI offsets don't skew the maths
$cb = 16
try { Add-Type -AssemblyName System.Drawing } catch {}
if (([W3]::GetWindowRect($hwnd, [ref]$r)) -eq $false) { Write-Output "ABORT norect"; exit 4 }
$w = $r.Rt - $r.L; $h = $r.B - $r.T
$x = [int]($r.L + $w * $Fx)
$y = [int]($r.T + $h * $Fy)

$pt = New-Object POINT; $pt.X = $x; $pt.Y = $y
$hit = [W3]::WindowFromPoint($pt)
$hitPid = 0
[void][W3]::GetWindowThreadProcessId($hit, [ref]$hitPid)
$shell = [W3]::GetShellWindow()

if ($hit -eq [IntPtr]::Zero -or $hit -eq $shell -or [int]$hitPid -ne [int]$p.Id) {
    Write-Output ("ABORT notmine label={0} at=({1},{2}) hitpid={3} wantpid={4}" -f $Label,$x,$y,$hitPid,$p.Id)
    exit 5
}

[void][W3]::SetCursorPos($x,$y)
Start-Sleep -Milliseconds 80
[W3]::mouse_event(0x0002,0,0,0,[IntPtr]::Zero)
Start-Sleep -Milliseconds 50
[W3]::mouse_event(0x0004,0,0,0,[IntPtr]::Zero)
Write-Output ("CLICKED label={0} at=({1},{2}) frac=({3},{4}) rect={5}x{6}+{7}+{8}" -f $Label,$x,$y,$Fx,$Fy,$w,$h,$r.L,$r.T)

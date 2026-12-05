# Copy a screen rectangle straight off the live desktop, then nearest-neighbour
# upscale for eyeballing detail. NOTE: param() must be the FIRST statement in a
# PowerShell script -- any Add-Type above it silently invalidates every variable.
param([Parameter(Mandatory=$true)][int]$X,[Parameter(Mandatory=$true)][int]$Y,
      [Parameter(Mandatory=$true)][int]$W,[Parameter(Mandatory=$true)][int]$H,
      [Parameter(Mandatory=$true)][string]$Out,[double]$Zoom=2.5)
Add-Type -AssemblyName System.Drawing
$bmp=New-Object System.Drawing.Bitmap($W,$H)
$g=[System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($X,$Y,0,0,(New-Object System.Drawing.Size($W,$H)))
$g.Dispose()
$big=New-Object System.Drawing.Bitmap([int]($W*$Zoom),[int]($H*$Zoom))
$g2=[System.Drawing.Graphics]::FromImage($big)
$g2.InterpolationMode=[System.Drawing.Drawing2D.InterpolationMode]::NearestNeighbor
$g2.DrawImage($bmp,0,0,[int]($W*$Zoom),[int]($H*$Zoom))
$g2.Dispose();$bmp.Dispose()
$big.Save($Out,[System.Drawing.Imaging.ImageFormat]::Png);$big.Dispose()
Write-Output "region ok $Out"

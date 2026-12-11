param(
  [string]$Exe = "$PSScriptRoot\..\dist\LocSim.exe",
  [string]$Name = "iOS 模拟定位"
)

if (-not (Test-Path $Exe)) {
  Write-Host "找不到 $Exe，先运行 scripts\build_exe.cmd" -ForegroundColor Red
  exit 1
}

$Exe = (Resolve-Path $Exe).Path
$desktop = [Environment]::GetFolderPath("Desktop")
$link = Join-Path $desktop "$Name.lnk"

$shell = New-Object -ComObject WScript.Shell
$sc = $shell.CreateShortcut($link)
$sc.TargetPath = $Exe
$sc.WorkingDirectory = Split-Path $Exe
$sc.IconLocation = "$Exe,0"
$sc.Description = "通过 USB 设置 iPhone 模拟定位"
$sc.Save()

Write-Host "已创建快捷方式：$link"

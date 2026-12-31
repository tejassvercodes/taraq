param([string]$Serial = 'emulator-5576')
$ErrorActionPreference = 'Stop'
if ($Serial -notmatch '^emulator-\d+$') { throw 'Select a local Android emulator' }
$sdk = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { "$HOME\AppData\Local\Android\Sdk" }
$adb = Join-Path $sdk 'platform-tools\adb.exe'
$remote = '/data/local/tmp/taraq-simulator-ui.xml'

function Invoke-Adb {
    & $adb -s $Serial @args
    if ($LASTEXITCODE -ne 0) { throw 'Emulator input failed' }
}

function Get-Screen {
    Invoke-Adb shell uiautomator dump $remote | Out-Null
    try { return [xml]((Invoke-Adb shell cat $remote) -join '') }
    finally { Invoke-Adb shell rm $remote | Out-Null }
}

function Tap-Control($screen, [string]$label) {
    $node = $screen.SelectSingleNode("//node[@package='dev.taraq.guardian' and @text='$label']")
    if (!$node -or $node.bounds -notmatch '\[(\d+),(\d+)\]\[(\d+),(\d+)\]') { return $false }
    $x = [int](([int]$Matches[1] + [int]$Matches[3]) / 2)
    $y = [int](([int]$Matches[2] + [int]$Matches[4]) / 2)
    Invoke-Adb shell input tap $x $y | Out-Null
    return $true
}

$features = Invoke-Adb shell pm list features
if ($features -notcontains 'feature:android.hardware.type.automotive') { throw 'Select the AAOS emulator' }
Invoke-Adb shell am start -W -n dev.taraq.guardian/.MainActivity | Out-Null
$screen = Get-Screen
if (!(Tap-Control $screen 'Settings')) { throw 'Return to TARAQ standby before starting the simulator' }

# Scroll inside the native settings panel until the debug control is visible.
for ($attempt = 0; $attempt -lt 4; $attempt++) {
    $screen = Get-Screen
    if ($screen.SelectSingleNode("//node[@package='dev.taraq.guardian' and @text='Run local crash drill']")) { break }
    $panel = $screen.SelectNodes("//node[@package='dev.taraq.guardian' and @scrollable='true']") | Select-Object -First 1
    if (!$panel -or $panel.bounds -notmatch '\[(\d+),(\d+)\]\[(\d+),(\d+)\]') { throw 'Developer tools are not visible' }
    $x = [int](([int]$Matches[1] + [int]$Matches[3]) / 2)
    $top = [int]$Matches[2]
    $bottom = [int]$Matches[4]
    Invoke-Adb shell input swipe $x ($bottom-24) $x ($top+24) 450 | Out-Null
}
if (!$screen.SelectSingleNode("//node[@package='dev.taraq.guardian' and @text='Run local crash drill']")) {
    throw 'Run local crash drill was not reachable'
}
Write-Host 'TARAQ crash fixture armed. Press Enter to inject one simulated impact. Ctrl+C exits.'
Read-Host | Out-Null
if (!(Tap-Control (Get-Screen) 'Run local crash drill')) { throw 'Crash drill control changed. Nothing was injected.' }
Write-Host 'Impact injected. Check the emulator for the 35-second countdown.'

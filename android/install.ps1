param([Parameter(Mandatory=$true)][string]$Serial,[int]$Port=8040)
$ErrorActionPreference = "Stop"
if ($Serial -notmatch '^emulator-[0-9]+$') { throw "Choose an emulator, not a physical car." }
$sdk = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { "$HOME\AppData\Local\Android\Sdk" }
$adb = Join-Path $sdk 'platform-tools\adb.exe'
function Invoke-TaraqAdb {
    & $adb -s $Serial @args
    if ($LASTEXITCODE -ne 0) { throw 'ADB action failed' }
}
$features = Invoke-TaraqAdb shell pm list features
if ($features -notcontains 'feature:android.hardware.type.automotive') { throw 'Use an AAOS virtual device' }
$tokens = Join-Path $PSScriptRoot '..\.local\tokens.json'
$vehicle = (Get-Content -LiteralPath $tokens -Raw | ConvertFrom-Json).vehicle
$contact = (Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\.local\contact.key') -Raw).Trim()
if (!$vehicle -or !$contact) { throw 'Start the local server first.' }
$apk = Join-Path $PSScriptRoot 'app\build\outputs\apk\drill\app-drill.apk'
Invoke-TaraqAdb install -r $apk
Invoke-TaraqAdb reverse tcp:8040 "tcp:$Port"
$id = (Invoke-TaraqAdb shell am get-current-user).Trim()
if ($id -notmatch '^[0-9]+$') { throw 'No active driver' }
function Send-Private([string]$Value, [string]$Name) {
    $Value | & $adb -s $Serial shell "run-as dev.taraq.guardian --user $id sh -c 'mkdir -p files && cat > files/$Name'"
    if ($LASTEXITCODE -ne 0) { throw 'Unable to pair test driver' }
}
Send-Private $vehicle 'vehicle.token'
Send-Private $contact 'contact.key'
Invoke-TaraqAdb shell am start -W -n dev.taraq.guardian/.MainActivity

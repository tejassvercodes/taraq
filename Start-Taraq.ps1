param([ValidateSet("simulate","live")][string]$Mode="simulate",
      [string]$Serial="emulator-5576",[string]$Phone="")
$ErrorActionPreference="Stop"
Set-Location $PSScriptRoot
if(Get-NetTCPConnection -LocalPort 8040 -State Listen -ErrorAction SilentlyContinue){
    throw "Port 8040 is in use. Release it first. Nothing was stopped."
}
if($Serial -notmatch '^emulator-(\d+)$'){throw "Select an AAOS emulator"}
$port=$Matches[1]
if(!$env:ANDROID_HOME){$env:ANDROID_HOME="$HOME\AppData\Local\Android\Sdk"}
$adb="$env:ANDROID_HOME\platform-tools\adb.exe"
if(!((& $adb devices) -match "^$Serial\s")){
    $env:ANDROID_AVD_HOME="$PSScriptRoot\.local"
    if(!(Test-Path "$env:ANDROID_AVD_HOME\TARAQ.ini")){throw "Boot your AAOS emulator first"}
    Start-Process "$env:ANDROID_HOME\emulator\emulator.exe" -WindowStyle Normal -ArgumentList "-avd TARAQ -port $port -no-snapshot -gpu host -feature -Vulkan -memory 2560 -cores 4"
}
$end=(Get-Date).AddMinutes(4)
do {
    Start-Sleep 2
    $online=(& $adb devices) -match "^$Serial\s+device$"
    if((Get-Date) -gt $end){throw 'Emulator boot timed out'}
} until ($online -and (& $adb -s $Serial shell getprop sys.boot_completed 2>$null) -eq "1" -and (& $adb -s $Serial shell am get-current-user) -match "^[1-9]\d*$")
if($Phone){
    if($Phone -notmatch '^[a-zA-Z0-9_-]+$' -or $Phone.StartsWith("emulator-")){throw "Use a USB phone serial"}
    & $adb -s $Phone reverse tcp:8040 tcp:8040
    if($LASTEXITCODE){throw "USB phone not paired. Omit -Phone for laptop fallback."}
    Write-Host "Open http://127.0.0.1:8040/dispatcher on the phone."
}
python -c "from backend.config import contact_key, credentials; credentials(); contact_key()"
if($LASTEXITCODE){throw "Cannot load local identities"}
if($Mode -eq "simulate"){
    if(!(Test-Path "$PSScriptRoot\android\app\build\outputs\apk\drill\app-drill.apk")){
        Push-Location "$PSScriptRoot\android"
        try {
            & .\gradlew.bat :app:assembleDrill
            if($LASTEXITCODE){throw "Build failed"}
        }finally{Pop-Location}
    }
    & "$PSScriptRoot\android\install.ps1" -Serial $Serial
}
else {
    & $adb -s $Serial reverse tcp:8040 tcp:8040
    if($LASTEXITCODE){throw "Cannot pair car"}
}
python run.py "--$Mode" --serial $Serial --open-pages

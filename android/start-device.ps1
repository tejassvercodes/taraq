# Start the project-specific AAOS emulator interactively on this workstation.
$ErrorActionPreference = 'Stop'
$env:ANDROID_HOME = "$HOME\AppData\Local\Android\Sdk"
$env:ANDROID_AVD_HOME = (Resolve-Path "$PSScriptRoot\..\.local").Path
if (!(Test-Path "$env:ANDROID_AVD_HOME\TARAQ.ini")) { throw 'Use the README to pair your own AAOS emulator.' }
& "$env:ANDROID_HOME\emulator\emulator.exe" -avd TARAQ -port 5576 -no-snapshot -gpu host -feature -Vulkan -memory 2560 -cores 4

param([Parameter(Mandatory=$true)][ValidateSet("simulator","dispatcher","console")][string]$Page,[switch]$Phone)
$ErrorActionPreference="Stop"
$role=if($Page -eq "console"){"coordinator"}else{$Page}
$key=(Get-Content -Raw "$PSScriptRoot\.local\tokens.json" | ConvertFrom-Json).$role
try {
    $response=Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8040/pair/new -Headers @{Authorization="Bearer $key"} -MaximumRedirection 0
} catch {throw "Unable to pair. Check that the TARAQ server is running."}
if($Phone){
    Add-Type -AssemblyName System.Windows.Forms
    [void][System.Windows.Forms.MessageBox]::Show($response.code,"TRAINING DRILL - Private $Page pairing - 120 seconds")
}else{
    Set-Clipboard -Value $response.code
    Write-Host "Single-use $Page code copied. Paste within 120 seconds. Keep the clipboard private."
}

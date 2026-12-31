# Saves the Sarvam call settings for this Windows user. Values are never printed.
# Run in your own terminal: powershell -ExecutionPolicy Bypass -File tools\setup_sarvam.ps1
$ErrorActionPreference = 'Stop'
$fields = [ordered]@{
    SARVAM_API_KEY       = 'Workspace API key'
    SARVAM_ORG_ID        = 'Organisation ID'
    SARVAM_WORKSPACE_ID  = 'Workspace ID'
    SARVAM_AGENT_ID      = 'Agent (app) ID'
    SARVAM_AGENT_VERSION = 'Published agent version, for example 1'
    SARVAM_CONNECTION_ID = 'Phone connection ID'
    SARVAM_FROM_NUMBER   = 'Rented Sarvam number, for example +9180XXXXXXXX'
    TARAQ_CALL_TEST_TO   = 'Your own mobile, for example +9198XXXXXXXX'
}
Write-Host 'Press Enter to keep a value that is already set.'
foreach ($name in $fields.Keys) {
    $current = [Environment]::GetEnvironmentVariable($name, 'User')
    $state = if ($current) { 'already set' } else { 'missing' }
    while ($true) {
        $prompt = "$($fields[$name]) [$state]"
        if ($name -eq 'SARVAM_API_KEY') {
            $secure = Read-Host $prompt -AsSecureString
            $value = [Net.NetworkCredential]::new('', $secure).Password.Trim()
        } else { $value = (Read-Host $prompt).Trim() }
        if (!$value) {
            if ($current) { $value = $current; break }
            Write-Host 'This value is needed.'; continue
        }
        if ($name -in 'SARVAM_FROM_NUMBER', 'TARAQ_CALL_TEST_TO') {
            $value = $value -replace '[\s\-()]', ''
            if ($value -notmatch '^\+[1-9][0-9]{7,14}$') { Write-Host 'Include the country code, for example +91.'; continue }
        }
        if ($name -eq 'SARVAM_AGENT_VERSION' -and $value -notmatch '^[1-9][0-9]*$') { Write-Host 'Use a whole number.'; continue }
        break
    }
    if ($value -ne $current) { [Environment]::SetEnvironmentVariable($name, $value, 'User') }
    Set-Item "env:$name" $value
}
Write-Host 'Saved. Checking without placing a call...'
Push-Location (Split-Path $PSScriptRoot)
try {
    python tools/test_communications.py call
    python tools/test_communications.py call --check-auth
} finally { Pop-Location }

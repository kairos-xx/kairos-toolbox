$ErrorActionPreference = 'Stop'
$root = (Get-Volume -FileSystemLabel 'CONJURE').DriveLetter + ':'
$driver = Get-PSDrive -PSProvider FileSystem | ForEach-Object { Join-Path $_.Root 'NetKVM\w11\{{DRIVER_ARCHITECTURE}}\netkvm.inf' } | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($driver) {
    pnputil.exe /add-driver $driver /install
    Start-Sleep -Seconds 5
}
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
Set-Service -Name sshd -StartupType Automatic
Start-Service -Name sshd
$ssh = Join-Path $env:ProgramData 'ssh'
$keys = Join-Path $ssh 'administrators_authorized_keys'
Set-Content -LiteralPath $keys -Value '{{PUBLIC_KEY}}' -Encoding ascii
icacls.exe $keys /inheritance:r /grant 'SYSTEM:F' /grant 'Administrators:F' | Out-Null
$config = Join-Path $ssh 'sshd_config'
Add-Content -LiteralPath $config -Value "`nPasswordAuthentication no`nPubkeyAuthentication yes"
Restart-Service -Name sshd
$winlogon = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
Set-ItemProperty -LiteralPath $winlogon -Name AutoAdminLogon -Value '0'
Remove-ItemProperty -LiteralPath $winlogon -Name DefaultPassword -ErrorAction SilentlyContinue
$python = Join-Path $root '{{PYTHON_INSTALLER}}'
$process = Start-Process -FilePath $python -Wait -PassThru -ArgumentList '/quiet InstallAllUsers=1 PrependPath=1 Include_test=0 Include_launcher=1'
if ($process.ExitCode -ne 0) { exit $process.ExitCode }
New-NetFirewallRule -Name 'Conjure-SSH' -DisplayName 'Conjure SSH' -Direction Inbound -Protocol TCP -LocalPort 22 -Action Allow -ErrorAction SilentlyContinue | Out-Null
Set-Content -LiteralPath 'C:\conjure-ready.txt' -Value 'ready'

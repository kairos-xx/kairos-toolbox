"""Render fixed VM programs with data-only command arguments."""

from __future__ import annotations

from base64 import b64encode
from json import dumps
from shlex import join
from subprocess import list2cmdline
from typing import Final, final


@final
class Programs:
    """Keep remote command execution independent of the host shell.

    Attributes:
        run: Deadline-bound guest command, with descendant cleanup.
        prepare: Lock known passwords and prepare the isolated workspace.
        stage: Write one bounded artifact chunk under the guest identity.
        windows_prepare: Create a standard Windows SSH account and workspace.
        windows_terminal: Run PowerShell inside the guest's SSH PTY.
        bootstrap: Execute trusted provisioning source delivered over stdin.

    """

    run: Final[str] = """from base64 import b64decode
from json import loads
from os import name
from subprocess import Popen, run, TimeoutExpired
from sys import stdin, exit
p = loads(b64decode(stdin.buffer.read(1048577)))
c = Popen(p['argv'], cwd=p['workspace'], start_new_session=name != 'nt')
try:
    exit(c.wait(timeout=p['timeout']))
except TimeoutExpired:
    if name == 'nt':
        run(['taskkill', '/PID', str(c.pid), '/T', '/F'], timeout=10)
    else:
        from os import killpg
        from signal import SIGKILL
        killpg(c.pid, SIGKILL)
    c.wait(timeout=10)
    exit(124)
"""
    bootstrap: Final[str] = """from sys import stdin, argv
from json import loads
p = loads(stdin.buffer.read(1048577))
argv[:] = ['provision', *p['argv']]
exec(compile(p['program'], '<guest-provision>', 'exec'))
"""
    windows_prepare: Final[str] = """from base64 import b64encode
from json import dumps, loads
from pathlib import Path
from secrets import token_urlsafe
from subprocess import run, PIPE
from sys import argv
script = r'''$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$secrets = [Console]::In.ReadToEnd() | ConvertFrom-Json
$p = ConvertTo-SecureString $secrets.agent -AsPlainText -Force
$user = New-LocalUser -Name 'mcpagent' -Password $p -PasswordNeverExpires
Add-LocalGroupMember -SID 'S-1-5-32-545' -Member 'mcpagent'
$credential = [pscredential]::new("$env:COMPUTERNAME\\mcpagent", $p)
$child = Start-Process -FilePath "$env:SystemRoot/System32/cmd.exe" `
    -ArgumentList @('/d', '/c', 'exit', '0') `
    -WorkingDirectory $env:SystemRoot `
    -Credential $credential -LoadUserProfile -Wait -PassThru
$key = 'HKLM:/SOFTWARE/Microsoft/Windows NT/CurrentVersion/ProfileList/'
$profile = (Get-ItemProperty -LiteralPath ($key + $user.SID.Value) `
    -Name 'ProfileImagePath').ProfileImagePath
if (-not (Test-Path -LiteralPath (Join-Path $profile 'NTUSER.DAT'))) {
    throw 'Private native Windows profile hive is unavailable'
}
$admin = ConvertTo-SecureString $secrets.admin -AsPlainText -Force
Get-LocalUser | Where-Object {$_.Enabled -and $_.Name -ne 'mcpagent'} |
ForEach-Object {Set-LocalUser -Name $_.Name -Password $admin}
$profile | ConvertTo-Json -Compress
'''
result = run(
    ['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand',
     b64encode(script.encode('utf-16-le')).decode()],
    input=dumps({'agent': token_urlsafe(48), 'admin': token_urlsafe(48)}),
    check=True, timeout=90, stdout=PIPE, text=True)
profile = Path(loads(result.stdout))
if not profile.is_dir():
    raise OSError('Private Windows user profile was not created')
workspace = Path(argv[1])
workspace.mkdir(parents=True, exist_ok=True)
ssh = profile / '.ssh'
ssh.mkdir(parents=True, exist_ok=True)
(ssh / 'authorized_keys').write_text(argv[2] + '\\n', encoding='ascii')
for target in (workspace, ssh, ssh / 'authorized_keys'):
    rights = '(OI)(CI)F' if target.is_dir() else 'F'
    run(['icacls', str(target), '/inheritance:r', '/grant:r',
         'mcpagent:' + rights, '*S-1-5-18:' + rights,
         '*S-1-5-32-544:' + rights], check=True, timeout=30)
    run(['icacls', str(target), '/setowner', 'mcpagent', '/T'],
        check=True, timeout=30)
"""
    windows_terminal: Final[str] = """from os import chdir
from subprocess import call
from sys import argv, exit
chdir(argv[1])
exit(call(['powershell.exe', '-NoLogo', '-NoProfile']))
"""
    prepare: Final[str] = """from pathlib import Path
from os import chown
from pwd import getpwnam
from subprocess import run
from sys import argv
w = Path(argv[1])
run(['useradd', '-m', '-d', str(w), '-s', '/bin/sh', 'mcpagent'],
    check=True, timeout=15)
w.mkdir(mode=0o700, parents=True, exist_ok=True)
u = getpwnam('mcpagent')
chown(w, u.pw_uid, u.pw_gid)
w.chmod(0o700)
ssh = w / '.ssh'
ssh.mkdir(mode=0o700)
key = ssh / 'authorized_keys'
key.write_text(argv[3] + '\\n', encoding='ascii')
key.chmod(0o600)
for target in (ssh, key):
    chown(target, u.pw_uid, u.pw_gid)
for user in ('root', argv[2], 'mcpagent'):
    run(['passwd', '-l', user], check=True, timeout=10)
"""
    stage: Final[str] = """from base64 import b64decode
from pathlib import Path
from sys import argv
p = Path(argv[1])
with p.open('wb' if argv[2] == '0' else 'ab') as f:
    f.write(b64decode(argv[3]))
p.chmod(0o600)
"""


def remote_command(*, argv: tuple[str, ...], windows: bool) -> str:
    """Encode a trusted remote argv without host-shell evaluation.

    Args:
        argv: Exact guest program arguments.
        windows: Whether SSH uses the Windows default command shell.

    Returns:
        POSIX-quoted argv or a data-encoded Windows Python relay.

    """
    if not windows:
        return join(split_command=argv)
    encoded: str = b64encode(s=dumps(obj=list(argv)).encode()).decode()
    script: str = (
        "from base64 import b64decode;from json import loads;"
        "from subprocess import call;from sys import exit;"
        f"exit(call(loads(b64decode('{encoded}'))))"
    )
    return list2cmdline(seq=(argv[0], "-c", script))

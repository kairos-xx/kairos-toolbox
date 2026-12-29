"""Build fixed guest programs for offline installs and HTTP resource relays."""

from __future__ import annotations

from base64 import b64encode
from json import dumps
from typing import TYPE_CHECKING, Final, final

if TYPE_CHECKING:
    from mcp_shipyard.models import JsonObject


@final
class Programs:
    """Keep audited guest source separate from untrusted JSON arguments.

    Attributes:
        relay: Bounded loopback HTTP relay; follows no redirects.
        install: Offline, dependency-closed wheel installation.
        terminal: POSIX guest PTY; stdin is the broker-owned control stream.
        stage: Write one bounded artifact chunk under the guest identity.

    """

    relay: Final[str] = """from base64 import b64decode, b64encode
from http.client import HTTPConnection
from json import loads, dumps
from sys import argv
p = loads(b64decode(argv[1]))
c = HTTPConnection('127.0.0.1', p['port'], timeout=10)
try:
    c.request(
        p['method'],
        p['path'],
        body=b64decode(p['body']),
        headers={'Content-Type': p['content_type']},
    )
    r = c.getresponse()
    b = r.read(524289)
    if len(b) > 524288:
        raise ValueError('Resource response exceeds its byte limit')
    print(dumps(
        {
            'status': r.status,
            'content_type': r.getheader(
                'Content-Type',
                'application/octet-stream',
            ),
            'body': b64encode(b).decode(),
        }
    ))
finally:
    c.close()
"""
    install: Final[str] = """from json import loads
from base64 import b64decode
from pathlib import Path
from subprocess import run
from sys import argv, executable, exit
from os import name
from venv import EnvBuilder
p = loads(b64decode(argv[1]))
python = executable
if not p['system']:
    target = Path(p['workspace']) / '.venv'
    if not target.exists():
        EnvBuilder(with_pip=not bool(p['pip_seed'])).create(target)
    python = str(target / (
        'Scripts/python.exe' if name == 'nt' else 'bin/python'
    ))
arguments = [
    'install',
    '--no-index',
    '--no-deps',
    '--disable-pip-version-check',
    *p['wheels'],
]
if p['system']:
    arguments.insert(1, '--break-system-packages')
command = [python, '-m', 'pip', *arguments]
if p['pip_seed']:
    bootstrap = (
        "from sys import path,argv;from runpy import run_module;"
        "path.insert(0,argv.pop(1));run_module('pip',run_name='__main__')"
    )
    command = [python, '-c', bootstrap, p['pip_seed'], *arguments]
exit(run(command, check=False, timeout=120).returncode)
"""
    terminal: Final[str] = """from os import environ
from pty import spawn
environ['TERM'] = 'xterm-256color'
spawn(['/bin/sh'])
"""
    stage: Final[str] = """from base64 import b64decode
from pathlib import Path
from sys import argv
p = Path(argv[1])
with p.open('wb' if argv[2] == '0' else 'ab') as f:
    f.write(b64decode(argv[3]))
p.chmod(0o600)
"""


def payload(*, value: JsonObject) -> str:
    """Encode arguments as data rather than interpolated source.

    Args:
        value: Validated operation arguments.

    Returns:
        ASCII base64 JSON argument.

    """
    return b64encode(s=dumps(obj=value, allow_nan=False).encode()).decode()

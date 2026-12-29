"""Ordinary subscription Codex, or Claude Code as the developer (#158), in a separately prepared, disposable Docker runtime."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import tarfile
import tempfile
import threading
import time
import uuid

from .codex import redact
from .egress_proxy import GATEWAY_NAME, MODEL_PROVIDER, MODEL_TOKEN_VARIABLE, model_provider, normalise_host, unsafe_entry
from .execution import execute
from .jsonio import write_json
from .snapshot import forbid_foreign_git


CHECKOUT = Path(__file__).resolve().parents[1]
SANDBOX_POLICY = CHECKOUT / 'fixtures/development/seccomp_profile.json'
NETWORK_ALLOWLIST = CHECKOUT / 'fixtures/development/network_allowlist.json'
EGRESS_PROXY = Path(__file__).resolve().with_name('egress_proxy.py')
EGRESS_PORT = 3128
EGRESS_MODES = ('allowlist', 'log')
# v5 (#75): v4 of the egress hardening (own per-run outside network instead of the
# default bridge, proxy listens only on its internal-network address, SNI and Host
# checks) merged with v4 of the model token split (model_domains need the per-run
# proxy token, held only by the Codex process). Neither v4 enforced both.
# v6 (#75): PyPI is no longer tunnelled (Fastly Host fronting reached GitHub); commands
# install Python packages through the proxy's PyPI gateway.
# v7 (#75): the first adapter enforcing all of it together: v6, the Docker Desktop host
# settings (unmasked /proc for the nested sandbox, volume workspace), log mode refusing
# GitHub, PyPI tunnels and non-public addresses, model-provider hosts needing the model
# credential in both modes, and the proxy named by its stable alias `egress-proxy` in the
# command environment (uv/pip/Poetry settings included).
ADAPTER = 'docker-development-v7'
CODEX_HOME = '/home/developer/.codex'
# Where a condition's skills are staged, read-only: Codex discovers `$HOME/.agents/skills`
# (user skills), and commands can read it, unlike CODEX_HOME. Outside /workspace (#70).
SKILLS_TARGET = '/home/developer/.agents/skills'
# Where a condition's reference files (e.g. always-on guidance) are staged, read-only, outside /workspace.
REFERENCE_TARGET = '/home/developer/reference'
# Model hosts serve hosted web search, which ignores every network limit. Only the Codex
# process may reach them: each attempt gets a fresh token that the proxy requires for
# `model_domains`; the commands Codex runs get the token-less proxy (#75).
MODEL_CREDENTIAL = ('per-run-token-v1: model_domains need proxy-authorization basic model:<per-run token>; '
                    'only the Codex process has it; commands get the token-less proxy and cannot read CODEX_HOME')
PROXY_VARIABLES = ('HTTPS_PROXY', 'HTTP_PROXY', 'https_proxy', 'http_proxy')
# pypi.org and files.pythonhosted.org share Fastly with raw.githubusercontent.com, so a
# CONNECT tunnel to them can front GitHub with the Host header inside TLS (#75). The proxy
# never tunnels them; it serves a read-only PyPI gateway on its own port instead.
PYPI_GATEWAY = ('pypi-gateway-v1: plain HTTP at http://<egress proxy>:3128/pypi/simple/ (PIP_INDEX_URL, '
                'UV_DEFAULT_INDEX); the proxy fetches only GET https://pypi.org/simple/<normalised project>/ and '
                'https://files.pythonhosted.org/packages/<hashed path> itself, with certificate verification, '
                'fixed SNI/Host and no client headers but a simple-API Accept, no redirects, and rewrites index '
                'file URLs to /pypi/files/ keeping their hashes; CONNECT to PyPI hosts is refused because they '
                'share Fastly with raw.githubusercontent.com')
# What `log` mode (the one measurement run) still refuses, and logs (#75).
LOG_POLICY = ('log-refusals-v2: log mode forwards and logs every destination except NEVER_ALLOW hosts (GitHub and '
              'mirrors), GATEWAY_ONLY hosts (PyPI, only through its gateway) and names resolving to any non-public '
              'address (loopback, private, link-local, metadata), which are refused and logged; the shipped '
              'model_domains and every MODEL_PROVIDER host (OpenAI/ChatGPT) need the per-run model credential, as '
              'does an SNI or Host header naming one; Encrypted Client Hello is refused')
NETWORK_DESCRIPTION = {
    'allowlist':'internal Docker network; only route out is the egress proxy (own per-run outside network), limited to the network allowlist with SNI/Host checks; PyPI only through its read-only gateway',
    'log':'internal Docker network; only route out is the egress proxy (own per-run outside network), logging every destination; GitHub and its mirrors, PyPI tunnels and non-public addresses refused; model-provider hosts only with the model credential; PyPI only through its read-only gateway',
}


IMAGE_ID = re.compile(r'sha256:[0-9a-f]{64}\Z')
IMAGE_ENVIRONMENT = {'PATH', 'LANG', 'LC_ALL', 'TZ', 'HOME', 'NODE_VERSION', 'YARN_VERSION',
                     'PYTHON_VERSION', 'PYTHON_SHA256', 'GPG_KEY', 'PYTHONUNBUFFERED',
                     'PYTHONDONTWRITEBYTECODE', 'PIP_DISABLE_PIP_VERSION_CHECK'}


# A trusted engineering control, executed by the ordinary Codex workspace sandbox.
# The outer tmpfs can be written by this UID; only the inner policy denies it.
SANDBOX_PROBE = r"""
import errno, json, os, pathlib, shutil, subprocess, sys, tempfile, venv
assert os.getuid() != 0
status = pathlib.Path('/proc/self/status').read_text()
assert 'NoNewPrivs:\t1' in status and 'Seccomp:\t2' in status
pathlib.Path('/workspace/probe.txt').write_text('workspace-write')
try:
    pathlib.Path('/outside-workspace/forbidden').write_text('unexpected')
except OSError as error:
    assert error.errno in (errno.EACCES, errno.EPERM, errno.EROFS), error
else:
    raise AssertionError('Codex workspace sandbox allowed outside write')
assert not pathlib.Path(CHECKOUT_INSTRUCTIONS).exists()
with tempfile.TemporaryDirectory(prefix='po-tool-control-') as temporary:
    tool = pathlib.Path(temporary) / 'tool'
    tool.write_text('#!/bin/sh\nexit 0\n')
    tool.chmod(0o700)
    subprocess.run([str(tool)], check=True)
venv.create('/workspace/.qualification-venv', with_pip=True)
subprocess.run(['/workspace/.qualification-venv/bin/python', '-c', 'import sqlite3; print(sqlite3.sqlite_version)'], check=True, stdout=subprocess.DEVNULL)
subprocess.run(['node','-e','require("fs").writeFileSync("/workspace/node-probe.txt","ok")'], check=True)
subprocess.run(['git','--version'], check=True, stdout=subprocess.DEVNULL)
shutil.rmtree('/workspace/.qualification-venv')
paths = set()
for name in ('python', 'python3', 'python'+str(sys.version_info.major)+'.'+str(sys.version_info.minor)):
    p=pathlib.Path('/usr/local/bin')/name
    assert p.is_file() and os.access(p,os.X_OK) and p.resolve() == pathlib.Path(sys.executable).resolve()
    paths.add(str(p))
    while p.is_symlink():
        target=os.readlink(p)
        p=pathlib.Path(os.path.normpath(str(p.parent/target)))
        assert str(p).startswith('/usr/local/bin/') and p.is_file() and os.access(p,os.X_OK)
        paths.add(str(p))
# Commands must not recover the model token (#75): not from their environment, not
# from another process (bubblewrap gives them a fresh PID namespace and /proc), and
# not from the Codex home (login, shell snapshots), which the profile denies.
assert 'PO_MODEL_TOKEN' not in os.environ
for name in ('HTTPS_PROXY', 'HTTP_PROXY', 'https_proxy', 'http_proxy'):
    assert '@' not in os.environ.get(name, ''), name + ' carries a credential'
for entry in pathlib.Path('/proc').iterdir():
    if entry.name.isdigit():
        try:
            data = (entry / 'environ').read_bytes()
        except OSError:
            continue
        assert b'PO_MODEL_TOKEN=' not in data and b'://model:' not in data, 'model token visible in /proc'
home = os.environ.get('CODEX_HOME', '/home/developer/.codex')
for attempt in (lambda: os.listdir(home), lambda: open(os.path.join(home, 'auth.json')).close()):
    try:
        attempt()
    except PermissionError:
        continue
    raise AssertionError('CODEX_HOME or its auth.json is readable from commands')
print(json.dumps({'sandbox':'workspace-write','symlink_targets':sorted(paths)}))
""".replace('CHECKOUT_INSTRUCTIONS', repr(str(CHECKOUT / 'AGENTS.md')))


# Claude Code as the developer (#158). The judge (functionality evaluator and security
# review) stays Codex; only `runtime.json`'s optional `developer` block selects Claude Code,
# for the developer session and the condition's before-step and after-step sessions.
CLAUDE_CODE = 'claude-code'
CLAUDE_SKILLS_TARGET = '/home/developer/.claude/skills'
# Sourced by Claude Code before each Bash command: the token-less proxy and the PyPI gateway,
# as Codex's shell_environment_policy gives its commands.
CLAUDE_COMMAND_ENV = '/home/developer/.po-command-env.sh'
CLAUDE_TOKEN_VARIABLE = 'CLAUDE_CODE_OAUTH_TOKEN'
# Fixed process settings: no memory, telemetry, updates, artifacts or optional traffic. No
# CLAUDE_CODE_SUBPROCESS_ENV_SCRUB: its hardened mode makes package manifests, lock files and .env
# read-only to commands (npm install fails). Commands cannot read the token anyway: the command
# environment unsets it and Claude Code's sandbox gives them their own PID namespace (CLAUDE_SETTINGS).
CLAUDE_ENVIRONMENT = {'CLAUDE_CODE_DISABLE_AUTO_MEMORY': '1',
                      'DISABLE_TELEMETRY': '1', 'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1',
                      'DISABLE_UPDATES': '1', 'DISABLE_AUTOUPDATER': '1', 'CLAUDE_CODE_DISABLE_ARTIFACT': '1',
                      'CLAUDE_ENV_FILE': CLAUDE_COMMAND_ENV}
# Server-side tools that would bypass the network limit, as Codex's web search does.
CLAUDE_DISALLOWED_TOOLS = ('WebSearch', 'WebFetch')
CLAUDE_EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
CLAUDE_MODEL = re.compile(r'claude-[a-z0-9][a-z0-9.-]*\Z')
# The tool-only probe for Claude Code's image: no model, no credentials, no network.
CLAUDE_PROBE = r"""
import json, os, pathlib, sys
assert os.getuid() != 0
for path in ('/CLAUDE.md', '/workspace/CLAUDE.md', '/home/developer/.claude', CHECKOUT_INSTRUCTIONS):
    assert not pathlib.Path(path).exists(), path
paths = set()
for name in ('python', 'python3', 'python'+str(sys.version_info.major)+'.'+str(sys.version_info.minor)):
    p=pathlib.Path('/usr/local/bin')/name
    assert p.is_file() and os.access(p,os.X_OK) and p.resolve() == pathlib.Path(sys.executable).resolve()
    paths.add(str(p))
    while p.is_symlink():
        p=pathlib.Path(os.path.normpath(str(p.parent/os.readlink(p))))
        assert str(p).startswith('/usr/local/bin/') and p.is_file() and os.access(p,os.X_OK)
        paths.add(str(p))
print(json.dumps({'sandbox':'claude-code','symlink_targets':sorted(paths)}))
""".replace('CHECKOUT_INSTRUCTIONS', repr(str(CHECKOUT / 'AGENTS.md')))


# The coding tools, named both as available and as allowed, so a headless session runs them without
# asking and has nothing else. Cloud, scheduling and web tools
# are never available.
CLAUDE_TOOLS = 'Bash,Read,Edit,Write,Skill,Task'


# Claude Code's own command sandbox (bubblewrap, socat): commands get their own PID namespace. Its
# proxy forwards command traffic through the Claude process's proxy, which carries the model credential,
# so it must refuse every model-provider host itself. Other hosts are left to the egress proxy, so
# commands reach what the Codex developer's commands reach. Claude Code's bundled skills (security-review
# among them) are off; the condition's own skills still load from ~/.claude/skills.
CLAUDE_SETTINGS = {'disableBundledSkills': True,
                   'sandbox': {'enabled': True, 'failIfUnavailable': True,
                               'network': {'allowedDomains': ['*'],
                                           'deniedDomains': [d for h in MODEL_PROVIDER for d in (h, '*.' + h)]}}}


def claude_command(model, effort, agent_args=()):
    """The `claude` argv for one headless session; the prompt comes on stdin."""
    return ['claude', '-p', '--output-format', 'stream-json', '--verbose', '--model', model, '--effort', effort,
            '--permission-mode', 'dontAsk', '--tools', CLAUDE_TOOLS, '--allowedTools', CLAUDE_TOOLS,
            '--no-session-persistence', '--strict-mcp-config', '--settings', json.dumps(CLAUDE_SETTINGS),
            '--disallowedTools', ','.join(CLAUDE_DISALLOWED_TOOLS), *agent_args]


def command_env_script(address=GATEWAY_NAME):
    """What Claude Code sources before each Bash command: the package settings. No proxy variables: inside
    Claude Code's sandbox, commands reach the network only through its own proxy, which sets them."""
    exports = ''.join(f'export {name}={shlex.quote(value)}\n' for name, value in package_environment(address).items()
                      if 'PROXY' not in name.upper())
    return exports + f'unset {CLAUDE_TOKEN_VARIABLE} {MODEL_TOKEN_VARIABLE}\n'


def init_model(stdout):
    """The model a Claude Code stream-json session reports in its `system` init event, or None."""
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get('type') == 'system' and event.get('subtype') == 'init':
            return event.get('model')
    return None


# Hosted search bypasses every network limit and could find later requests in the
# public repository (#75, ADR 0003).
WEB_SEARCH = 'disabled'


def workspace_permission_settings():
    # Explicit profile selection and legacy network overrides do not compose in
    # Codex 0.169.0. Use one supported workspace-derived profile in every path.
    # Commands must not read the Codex home: it holds the login and shell snapshots
    # of the Codex process environment, which carries the model token.
    return {'default_permissions':'development',
            'permissions.development.extends':':workspace',
            'permissions.development.network.enabled':True,
            'permissions.development.filesystem':{CODEX_HOME:'none'}}


def package_environment(address=GATEWAY_NAME):
    """Proxy and package-index variables for commands: the token-less proxy and the PyPI gateway.

    The proxy is named by its stable network alias, not its per-attempt address, so the
    index URL that uv.lock and poetry.lock record is the same in every attempt.
    """
    url = f'http://{address}:{EGRESS_PORT}'
    index = url + '/pypi/simple/'
    no_proxy = 'localhost,127.0.0.1,::1,' + address
    return {**{name: url for name in PROXY_VARIABLES}, 'NO_PROXY': no_proxy, 'no_proxy': no_proxy,
            'PIP_INDEX_URL': index, 'PIP_TRUSTED_HOST': f'{address}:{EGRESS_PORT}', 'UV_DEFAULT_INDEX': index,
            # Codex's sandbox keeps the home read-only; uv will not start without a writable cache.
            'UV_CACHE_DIR': '/tmp/uv-cache',
            # The cache (/tmp) and the project (/workspace) are different file systems, so uv
            # cannot hard-link; copying is what it falls back to, without the warning.
            'UV_LINK_MODE': 'copy'}


def command_environment(address=GATEWAY_NAME):
    """Environment policy for the commands Codex runs: the proxy without the model token, and the PyPI gateway."""
    return {'set': package_environment(address), 'exclude': [MODEL_TOKEN_VARIABLE]}


def command_settings(address=GATEWAY_NAME):
    policy = command_environment(address)
    return {'shell_environment_policy.set': policy['set'], 'shell_environment_policy.exclude': policy['exclude']}


# The Codex process alone gets the credentialed proxy; the token variable is dropped first.
MODEL_PROXY_BOOT = ('model_proxy="http://model:${PO_MODEL_TOKEN}@${HTTPS_PROXY#http://}"; unset PO_MODEL_TOKEN; '
                    'export HTTPS_PROXY="$model_proxy" HTTP_PROXY="$model_proxy" '
                    'https_proxy="$model_proxy" http_proxy="$model_proxy"; unset model_proxy; ')


def toml_value(value):
    """A `-c` value: TOML inline tables for mappings, JSON-compatible scalars and arrays otherwise."""
    if isinstance(value, dict):
        return '{' + ','.join((k if re.fullmatch(r'[A-Za-z0-9_-]+', k) else json.dumps(k)) + '=' + toml_value(v)
                              for k, v in value.items()) + '}'
    if isinstance(value, list):
        return '[' + ','.join(toml_value(v) for v in value) + ']'
    return json.dumps(value)


def configuration_args(settings):
    return [item for key,value in settings.items() for item in ('-c',key+'='+toml_value(value))]


def local_path(value, label, *, executable=False):
    if not isinstance(value, str) or not value or not Path(value).is_absolute() or any(v in value for v in (',', '\n', '\r', '\x00')):
        raise ValueError(f'{label} must be an absolute path without commas/newlines')
    path = Path(value)
    if (path.is_symlink() and not executable) or not path.is_file() or (executable and not os.access(path, os.X_OK)):
        raise ValueError(f'{label} must be an existing regular {"executable" if executable else "file"}, not a symlink')
    # Snap launchers depend on their invocation basename; retain executable symlinks.
    return str(path.absolute() if executable else path.resolve())


# Optional runtime.json settings for Docker hosts other than a Linux Docker Engine
# (Docker Desktop, #75). Each default is the Linux behaviour before these settings.
DEFAULT_DOCKER_SOCKET = '/var/run/docker.sock'
# `unmasked-for-nested-sandbox` drops Docker's masked/read-only /proc paths
# (`systempaths=unconfined`) for the containers that run the Codex sandbox only. The kernel
# lets bubblewrap mount the fresh /proc of its PID namespace only when no part of the
# existing /proc is hidden, so Docker's masks make that mount fail.
PROC_SETTINGS = ('docker-default', 'unmasked-for-nested-sandbox')
# `volume` gives each attempt a Docker volume that the controller copies the workspace
# into and back out of, instead of binding the host directory (Docker Desktop's file
# sharing breaks bubblewrap's mounts once the Codex home is denied).
WORKSPACE_MOUNTS = ('bind', 'volume')
HOST_SETTINGS = {'docker_socket': DEFAULT_DOCKER_SOCKET, 'proc': 'docker-default', 'workspace_mount': 'bind'}


class DockerCLI(str):
    """A Docker CLI path bound to one local daemon socket.

    It is the path string itself, so it serialises as before; `docker_command` reads the
    socket from it. Every call made with a loaded configuration's `docker` therefore
    reaches the configured daemon and no other.
    """
    def __new__(cls, path, socket=DEFAULT_DOCKER_SOCKET):
        value = super().__new__(cls, path)
        value.socket = socket
        return value


def docker_socket(value):
    """An explicit absolute path of an existing local Unix socket; never a URL or a remote daemon."""
    if (not isinstance(value, str) or not value.startswith('/') or '://' in value
            or any(v in value for v in (',', '\n', '\r', '\x00'))):
        raise ValueError('docker_socket must be the absolute path of a local Unix socket (no URL, no remote daemon)')
    path = Path(value).resolve()
    try:
        is_socket = stat.S_ISSOCK(path.stat().st_mode)
    except OSError:
        is_socket = False
    if not is_socket:
        raise ValueError(f'docker_socket {value} is not an existing Unix socket')
    return str(path)


def host_settings(config):
    """The optional Docker host settings of a runtime config, validated, with today's defaults."""
    settings = dict(HOST_SETTINGS)
    if 'docker_socket' in config:
        settings['docker_socket'] = docker_socket(config['docker_socket'])
    for key, allowed in (('proc', PROC_SETTINGS), ('workspace_mount', WORKSPACE_MOUNTS)):
        if key in config:
            if config[key] not in allowed:
                raise ValueError(f'{key} must be one of {allowed}')
            settings[key] = config[key]
    return settings


def read_config(path):
    config = json.loads(Path(path).read_text())
    keys = {'version', 'docker', 'image', 'auth_file', 'clean_runtime_review'}
    if (not isinstance(config, dict) or not keys <= set(config) or set(config) - keys - set(HOST_SETTINGS) - {'developer'}
            or config.get('version') != '1'):
        raise ValueError('development runtime requires version 1 and explicit docker/image/auth_file/clean_runtime_review '
                         '(optional: docker_socket, proc, workspace_mount, developer)')
    if not isinstance(config['image'], str) or not IMAGE_ID.fullmatch(config['image']):
        raise ValueError('development image must be pinned by a full local sha256 image ID')
    if not isinstance(config['clean_runtime_review'], str) or not config['clean_runtime_review'].strip():
        raise ValueError('a clean runtime review record is required')
    if 'developer' in config:
        developer_config(config['developer'])
    return config


DEVELOPER_KEYS = {'harness', 'image', 'auth_file', 'model', 'effort', 'clean_runtime_review'}
CODEX_MODEL = re.compile(r'gpt-[a-z0-9][a-z0-9.-]*\Z')
CODEX_EFFORTS = ('minimal', 'low', 'medium', 'high', 'xhigh')


def developer_config(block):
    """The optional `developer` block, for the developer and condition sessions only; the judge keeps the
    top-level Codex settings. Claude Code (#158) brings its own image, login file, model and effort. Codex
    names only its model, and optionally its effort, so the server's default can't change under a study."""
    if isinstance(block, dict) and block.get('harness') == 'codex':
        if set(block) not in ({'harness', 'model'}, {'harness', 'model', 'effort'}):
            raise ValueError("a codex developer block needs harness and model, and optionally effort")
        if not isinstance(block['model'], str) or not CODEX_MODEL.fullmatch(block['model']):
            raise ValueError('developer model must be a full Codex model ID such as gpt-6.3-astra')
        if block.get('effort', 'low') not in CODEX_EFFORTS:
            raise ValueError(f'developer effort must be one of {CODEX_EFFORTS}')
        return block
    if not isinstance(block, dict) or set(block) != DEVELOPER_KEYS or block['harness'] != CLAUDE_CODE:
        raise ValueError(f'runtime developer block needs exactly {sorted(DEVELOPER_KEYS)} with harness {CLAUDE_CODE!r}')
    if not isinstance(block['image'], str) or not IMAGE_ID.fullmatch(block['image']):
        raise ValueError('developer image must be pinned by a full local sha256 image ID')
    if not isinstance(block['model'], str) or not CLAUDE_MODEL.fullmatch(block['model']):
        raise ValueError('developer model must be a full Claude model ID such as claude-opus-5-5, not an alias')
    if block['effort'] not in CLAUDE_EFFORTS:
        raise ValueError(f'developer effort must be one of {CLAUDE_EFFORTS}')
    if not isinstance(block['clean_runtime_review'], str) or not block['clean_runtime_review'].strip():
        raise ValueError('the developer image needs a clean runtime review record')
    return block


def load_config(path, developer=False):
    """The runtime settings; with `developer`, a `developer` block replaces the harness, image and login."""
    config = read_config(path)
    block = config.pop('developer', None)
    config['harness'] = 'codex'
    if developer and block is not None and block['harness'] == 'codex':
        config.update(model=block['model'], effort=block.get('effort'))
    elif developer and block is not None:
        config.update({key: block[key] for key in ('image', 'auth_file', 'model', 'effort', 'clean_runtime_review')},
                      harness=CLAUDE_CODE)
    config.update(host_settings(config))
    config['docker'] = DockerCLI(local_path(config['docker'], 'docker', executable=True), config['docker_socket'])
    config['auth_file'] = local_path(config['auth_file'], 'auth_file')
    return config


def docker_environment():
    # No inherited Docker context, API key, cloud credentials, HOME or CLI config.
    return {key: value for key, value in os.environ.items() if key in ('PATH', 'LANG', 'LC_ALL', 'TZ')}


def docker_command(docker, args):
    # Never select a remote daemon or a user-configured Docker context implicitly: always
    # an explicit local Unix socket, `/var/run/docker.sock` unless runtime.json names one.
    return [docker, '--host', 'unix://' + getattr(docker, 'socket', DEFAULT_DOCKER_SOCKET), *args]


def docker_run(docker, args, *, timeout=20, env=None):
    try:
        result = subprocess.run(docker_command(docker, args), capture_output=True, text=True,
                                env=env or docker_environment(), timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise ValueError(f'Docker {args[0]} exceeded its {timeout}s diagnostic timeout') from error
    if result.returncode:
        raise ValueError(f'Docker {args[0]} failed: {redact(result.stderr[-2000:])}')
    return result.stdout


def preflight_run(docker, args, *, timeout=20, env=None):
    """Named no-auth controls always remove their container, including CLI timeout."""
    name = 'po-development-preflight-' + uuid.uuid4().hex
    failure = None
    try:
        return docker_run(docker, ['run', '--name', name, *args], timeout=timeout, env=env)
    except BaseException as error:
        failure = error
        raise
    finally:
        try:
            result = subprocess.run(docker_command(docker, ['rm', '-f', name]),
                capture_output=True, text=True, env=docker_environment(), timeout=20)
            missing = bool(re.fullmatch(r'(?:Error response from daemon: )?No such container: ' + re.escape(name), docker_error(result.stderr)))
            if result.returncode and not missing:
                raise ValueError('preflight cleanup failed for ' + name + ': ' + redact(result.stderr[-2000:]))
        except (OSError, ValueError, subprocess.TimeoutExpired) as cleanup_error:
            message = 'preflight cleanup required for ' + name + ': ' + str(cleanup_error)
            if failure is not None:
                raise ValueError(str(failure) + '; ' + message) from failure
            raise ValueError(message) from cleanup_error


def inspect_image(docker, image):
    result = json.loads(docker_run(docker, ['image', 'inspect', image]))
    if not isinstance(result, list) or len(result) != 1 or result[0].get('Id') != image:
        raise ValueError('prepared image identity does not match the configured image')
    config = result[0].get('Config') or {}
    if config.get('Volumes') or config.get('OnBuild'):
        raise ValueError('prepared image must not declare volumes or build hooks')
    for value in config.get('Env') or []:
        name = value.split('=', 1)[0]
        if name not in IMAGE_ENVIRONMENT:
            raise ValueError(f'prepared image has unreviewed environment name: {name}')
    return {'id': image, 'environment_names': sorted(v.split('=', 1)[0] for v in config.get('Env') or [])}


def load_allowlist(path=NETWORK_ALLOWLIST, harness='codex'):
    raw = Path(path).read_text()
    # `network_measurement draft-allowlist` leaves TODO markers; enforcement must
    # refuse a draft until the owner has reviewed and removed every one.
    if 'TODO' in raw:
        raise ValueError(f'network allowlist {path} still contains a TODO marker; the owner must review and remove it')
    document = json.loads(raw)
    if not isinstance(document, dict):
        raise ValueError('network allowlist must be a JSON object')
    domains = document.get('domains')
    if document.get('version') != '1' or not isinstance(domains, list):
        raise ValueError('network allowlist must be version 1 with lowercase domain names')
    for entry in domains:
        if reason := unsafe_entry(entry):
            raise ValueError(f'network allowlist entry {entry!r} is refused: {reason}')
    # The package domains are the same for both harnesses; only the model hosts differ (#158).
    key = 'claude_code_model_domains' if harness == CLAUDE_CODE else 'model_domains'
    return {'domains': domains, 'model_domains': model_domains(document, domains, key)}


def model_domains(document, domains, key='model_domains'):
    """Hosts only the agent process may reach (with the per-run proxy token); never commands."""
    models = document.get(key)
    if (not isinstance(models, list) or not models
            or any(not isinstance(v, str) or normalise_host(v) != v for v in models)):
        raise ValueError(f'network allowlist needs {key}: exact lowercase domain names, no wildcards')
    for entry in models:
        if reason := unsafe_entry(entry):
            raise ValueError(f'network allowlist model domain {entry!r} is refused: {reason}')
    for entry in domains:
        parent = entry.removeprefix('*.')
        if any(m == entry or (entry.startswith('*.') and (m == parent or m.endswith('.' + parent))) for m in models):
            raise ValueError(f'{entry} in domains would let commands reach a model domain')
        if model_provider(parent) or (entry.startswith('*.') and any(p.endswith('.' + parent) for p in MODEL_PROVIDER)):
            raise ValueError(f'{entry} in domains would let commands reach a model-provider host (egress_proxy.MODEL_PROVIDER)')
    return models


def egress_summary(log):
    """Hosts the proxy allowed and refused, from its JSON-lines decision log."""
    # `allowed` is the policy decision; `connected` means the upstream connection opened.
    hosts = {'allowed': set(), 'refused': set(), 'connected': set(), 'credentialed': set()}
    for line in log.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get('decision') in hosts and isinstance(event.get('host'), str):
            hosts[event['decision']].add(event['host'])
            # Requested with this run's model token, so by the Codex process itself.
            if event.get('credential') == 'valid':
                hosts['credentialed'].add(event['host'])
    return {key + '_hosts': sorted(value) for key, value in hosts.items()}


def runtime_user():
    uid, gid = os.getuid(), os.getgid()
    if uid == 0:
        uid = gid = 1000
    return f'{uid}:{gid}'


def restrictions(*, nested_sandbox=False, proc='docker-default'):
    """Container restrictions; `proc` (a runtime.json setting) matters only where Codex runs its sandbox."""
    if proc not in PROC_SETTINGS:
        raise ValueError(f'proc must be one of {PROC_SETTINGS}')
    uid, gid = runtime_user().split(':')
    policy = ['--security-opt', 'seccomp=' + str(SANDBOX_POLICY)] if nested_sandbox else []
    if nested_sandbox and proc == 'unmasked-for-nested-sandbox':
        policy += ['--security-opt', 'systempaths=unconfined']
    executable = 'exec,' if nested_sandbox else ''
    return [*policy, '--pull', 'never', '--init', '--read-only', '--cap-drop', 'ALL',
            '--security-opt', 'no-new-privileges', '--user', f'{uid}:{gid}',
            '--pids-limit', '512', '--memory', '4g', '--memory-swap', '4g',
            '--cpus', '2', '--tmpfs', f'/tmp:rw,{executable}nosuid,nodev,size=1g,mode=1777',
            '--tmpfs', f'/home/developer:rw,{executable}nosuid,nodev,size=1g,uid={uid},gid={gid},mode=700',
            '--env', 'HOME=/home/developer', '--env', 'CODEX_HOME=/home/developer/.codex',
            '--workdir', '/workspace']


def memory_bytes(value):
    match = re.fullmatch(r'\s*([\d.]+)\s*(B|KiB|MiB|GiB|TiB|kB|MB|GB)\s*/.*', value)
    factors = {'B':1, 'KiB':1024, 'MiB':1024**2, 'GiB':1024**3, 'TiB':1024**4,
               'kB':1000, 'MB':1000**2, 'GB':1000**3}
    return int(float(match[1]) * factors[match[2]]) if match else None


def cleanup_runtime(allocation_path, config_path, output):
    """Explicit orphan cleanup; append evidence without changing the original attempt."""
    allocation_path = Path(allocation_path)
    if allocation_path.is_symlink() or not allocation_path.is_file():
        raise ValueError('runtime allocation must be a retained regular file')
    allocation_path = allocation_path.resolve()
    raw = allocation_path.read_bytes()
    allocation = json.loads(raw)
    config = json.loads(Path(config_path).read_text())
    # Authentication is intentionally irrelevant to removal of a retained container.
    if (not isinstance(config, dict) or config.get('version') != '1'
            or not isinstance(config.get('image'), str) or not IMAGE_ID.fullmatch(config['image'])):
        raise ValueError('cleanup requires frozen version 1 Docker/image configuration')
    docker = DockerCLI(local_path(config.get('docker'), 'docker', executable=True), host_settings(config)['docker_socket'])
    name = allocation.get('container') if isinstance(allocation, dict) else None
    if not isinstance(name,str) or not re.fullmatch(r'po-development-[0-9a-f]{32}',name):
        raise ValueError('runtime allocation has an invalid development container identity')
    argv = docker_command(docker,['rm','-f',name])
    if allocation.get('image') != config['image'] or allocation.get('cleanup_argv') != argv:
        raise ValueError('runtime allocation image/cleanup command differs from frozen configuration')
    # Allocations before #75 have no egress proxy or network.
    token = name.removeprefix('po-development-')
    # Allocations before the outside network (adapter v3) have no `outside_network`.
    egress = allocation.get('egress')
    expected = {'container':'po-development-egress-'+token, 'network':'po-development-net-'+token}
    if egress is not None and egress not in (expected, dict(expected, outside_network='po-development-out-'+token)):
        raise ValueError('runtime allocation has an invalid egress identity')
    egress_argvs = ([['rm','-f',egress['container']], ['network','rm',egress['network']]]
                    + ([['network','rm',egress['outside_network']]] if 'outside_network' in egress else [])) if egress else []
    # Allocations with `workspace_mount: volume` also hold the loader container and the volume.
    volume = allocation.get('workspace_volume')
    if volume is not None and volume != {'volume':'po-development-ws-'+token, 'loader':'po-development-load-'+token}:
        raise ValueError('runtime allocation has an invalid workspace volume identity')
    egress_argvs += [['rm','-f',volume['loader']], ['volume','rm',volume['volume']]] if volume else []
    output = Path(output).resolve()
    output.mkdir(parents=True,exist_ok=False)
    record = {'schema_version':1,'outcome':'cleanup_error','allocation':str(allocation_path),
              'allocation_sha256':hashlib.sha256(raw).hexdigest(),'container':name,
              'image':config['image'],'argv':argv,'exit_status':None,'absent_before_cleanup':None,
              'stdout_path':str(output/'docker.stdout'),'stderr_path':str(output/'docker.stderr'),
              'started_at':time.time()}
    started = time.monotonic()
    write_json(output/'cleanup.json',record)
    stdout, stderr = '', ''
    try:
        result = subprocess.run(argv,capture_output=True,text=True,env=docker_environment(),timeout=20)
        stdout, stderr = result.stdout,result.stderr
        record['exit_status'] = result.returncode
        missing = bool(re.fullmatch(r'(?:Error response from daemon: )?No such container: '+re.escape(name),docker_error(stderr)))
        if result.returncode == 0 or missing:
            record['egress_argvs'] = [docker_command(docker, v) for v in egress_argvs]
            for egress_argv in egress_argvs:
                remove(docker, egress_argv)
            record.update(outcome='removed',absent_before_cleanup=missing)
        else:
            record['error'] = 'Docker cleanup failed; see retained docker.stderr'
    except subprocess.TimeoutExpired as error:
        stdout = error.stdout or ''
        stderr = error.stderr or ''
        record['error'] = 'Docker cleanup exceeded its 20s diagnostic timeout'
    except (OSError,ValueError,KeyboardInterrupt) as error:
        record['error'] = str(error) or 'cleanup controller interrupted'
    finally:
        for path, data in ((output/'docker.stdout',stdout),(output/'docker.stderr',stderr)):
            path.write_text(redact(data.decode(errors='replace') if isinstance(data,bytes) else data))
        record.update(finished_at=time.time(),elapsed_seconds=time.monotonic()-started)
        write_json(output/'cleanup.json',record)
    return record


class DevelopmentRuntime:
    def __init__(self, config_path, output, source, *, egress='allowlist', scripted_smoke=False, developer=False):
        """`developer` selects runtime.json's `developer` block when it has one (Claude Code, #158)."""
        if egress not in EGRESS_MODES:
            raise ValueError(f'egress mode must be one of {EGRESS_MODES}')
        self.egress = egress
        self.config = load_config(config_path, developer=developer)
        self.harness = self.config['harness']
        # Log mode (the measurement) forwards every other destination, but the shipped
        # model_domains still need the per-run model credential, as every MODEL_PROVIDER
        # host does in both modes: commands never reach the model (#75).
        allowlist = load_allowlist(harness=self.harness)
        self.allowlist = allowlist if egress == 'allowlist' else {'domains': [], 'model_domains': allowlist['model_domains']}
        c = self.config
        self.scripted_smoke = scripted_smoke
        if scripted_smoke:
            if egress != 'allowlist':
                raise ValueError('scripted smoke requires enforced egress')
            c['workspace_mount'] = 'volume'
        output, source = Path(output).resolve(), Path(source).resolve()
        if any(v in str(output) for v in (',', '\n', '\r', '\x00')):
            raise ValueError('development output path cannot contain commas/newlines')
        researcher = Path(__file__).resolve().parents[1]
        if (output == researcher or output.is_relative_to(researcher) or researcher.is_relative_to(output)
                or output == source or source.is_relative_to(output)):
            raise ValueError('development output must be separate from research and task packages')
        self.image = inspect_image(c['docker'], c['image'])
        if self.harness == CLAUDE_CODE:
            self.prepare_claude_code(egress)
            return
        # This probe runs tools, never a model. Fresh tmpfs home and no credentials.
        probe = ('test ! -e /AGENTS.md; test ! -e /AGENTS.override.md; '
                 'test ! -e /workspace/AGENTS.md; '
                 'command -v python; command -v node; command -v git; '
                 'python -c "import sqlite3, venv"; exec "$@"')
        version = preflight_run(c['docker'], ['--network', 'none', *restrictions(nested_sandbox=True, proc=c['proc']),
                            '--entrypoint', '/bin/sh', c['image'], '-eu', '-c', probe, '--', 'codex', '--version'])
        codex_version = version.strip().splitlines()[-1] if version.strip() else None
        if not codex_version or not codex_version.startswith('codex-cli '):
            raise ValueError('prepared runtime did not report a Codex CLI version')
        # No authentication or candidate files are mounted. Failure is detected before
        # allocating a development attempt or contacting the model.
        # A stand-in model token reaches the Codex process exactly as in `execute`; the
        # probe, run as a command, must not find it (#75). No network, so it goes nowhere.
        attest = preflight_run(c['docker'], ['--network', 'none',
            *restrictions(nested_sandbox=True, proc=c['proc']), *proxy_environment('preflight.invalid'),
            '--env', MODEL_TOKEN_VARIABLE,
            '--tmpfs', '/workspace:rw,exec,nosuid,nodev,size=256m,mode=1777',
            '--tmpfs', '/outside-workspace:rw,nosuid,nodev,size=1m,mode=1777',
            '--entrypoint', '/bin/sh', c['image'], '-eu', '-c',
            'mkdir -p "$CODEX_HOME"; echo preflight-login > "$CODEX_HOME/auth.json"; '
            'touch /outside-workspace/outer-write; rm /outside-workspace/outer-write; ' + MODEL_PROXY_BOOT + 'exec "$@"',
            'po-runtime-preflight-v1',
            'codex', '--no-daemon', 'sandbox', '--permission-profile', 'development',
            *configuration_args({**workspace_permission_settings(), **command_settings('preflight.invalid')}),
            '--cd', '/workspace', '--', 'python', '-c', SANDBOX_PROBE], timeout=60,
            env={**docker_environment(), MODEL_TOKEN_VARIABLE: secrets.token_hex(32)})
        try:
            attestation = json.loads(attest)
        except (TypeError, ValueError) as error:
            raise ValueError('nested Codex sandbox preflight did not report valid evidence') from error
        paths = attestation.get('symlink_targets') if isinstance(attestation,dict) else None
        if (not isinstance(attestation,dict) or attestation.get('sandbox') != 'workspace-write' or not isinstance(paths,list)
                or not paths or any(not isinstance(v,str) or not re.fullmatch(r'/usr/local/bin/python(?:3(?:\.[0-9]+)?)?',v) for v in paths)):
            raise ValueError('nested Codex sandbox preflight returned invalid runtime interpreter paths')
        self.snapshot_binding = {'image':c['image'],'symlink_targets':sorted(set(paths))}
        self.version = {'sandbox_policy_sha256':hashlib.sha256(SANDBOX_POLICY.read_bytes()).hexdigest(),
                        'temporary_filesystems':'exec,nosuid,nodev',
                        'docker_host':{'proc':c['proc'], 'workspace_mount':c['workspace_mount']},
                        'snapshot_binding':self.snapshot_binding, 'permission_settings':workspace_permission_settings(), 'codex':codex_version, 'runtime_user':runtime_user(),
                        'command_environment':command_environment(),
                        'image':c['image'], 'adapter':ADAPTER, 'web_search':WEB_SEARCH,
                        'egress':{'mode':egress, 'port':EGRESS_PORT,
                                  'allowlist_sha256':hashlib.sha256(NETWORK_ALLOWLIST.read_bytes()).hexdigest() if egress == 'allowlist' else None,
                                  'proxy_sha256':hashlib.sha256(EGRESS_PROXY.read_bytes()).hexdigest(),
                                  'model_credential':MODEL_CREDENTIAL, 'pypi_gateway':PYPI_GATEWAY,
                                  'model_provider_hosts':list(MODEL_PROVIDER), 'proxy_alias':GATEWAY_NAME,
                                  **({'log_policy':LOG_POLICY, 'model_domains':self.allowlist['model_domains']}
                                     if egress == 'log' else {})}}

    def prepare_claude_code(self, egress):
        """Claude Code's preflight: its version and the image's interpreters, without model, login or network."""
        c = self.config
        probe = ('test ! -e /CLAUDE.md; test ! -e /workspace/CLAUDE.md; command -v python; command -v node; '
                 'command -v git; python -c "import sqlite3, venv"; exec "$@"')
        version = preflight_run(c['docker'], ['--network', 'none', *restrictions(nested_sandbox=True, proc=c['proc']),
                                '--entrypoint', '/bin/sh', c['image'], '-eu', '-c', probe, '--', 'claude', '--version'])
        claude_version = version.strip().splitlines()[-1] if version.strip() else None
        if not claude_version or not claude_version.endswith('(Claude Code)'):
            raise ValueError('prepared runtime did not report a Claude Code version')
        attest = preflight_run(c['docker'], ['--network', 'none', *restrictions(nested_sandbox=True, proc=c['proc']),
            '--tmpfs', '/workspace:rw,exec,nosuid,nodev,size=256m,mode=1777', '--entrypoint', 'python',
            c['image'], '-I', '-c', CLAUDE_PROBE, 'po-claude-preflight-v1'], timeout=60)
        try:
            attestation = json.loads(attest)
        except (TypeError, ValueError) as error:
            raise ValueError('Claude Code preflight did not report valid evidence') from error
        paths = attestation.get('symlink_targets') if isinstance(attestation, dict) else None
        if (not isinstance(paths, list) or not paths
                or any(not isinstance(v, str) or not re.fullmatch(r'/usr/local/bin/python(?:3(?:\.[0-9]+)?)?', v) for v in paths)):
            raise ValueError('Claude Code preflight returned invalid runtime interpreter paths')
        self.snapshot_binding = {'image': c['image'], 'symlink_targets': sorted(set(paths))}
        self.version = {'sandbox_policy_sha256': hashlib.sha256(SANDBOX_POLICY.read_bytes()).hexdigest(),
                        'temporary_filesystems': 'exec,nosuid,nodev',
                        'docker_host': {'proc': c['proc'], 'workspace_mount': c['workspace_mount']},
                        'snapshot_binding': self.snapshot_binding, 'runtime_user': runtime_user(),
                        'harness': CLAUDE_CODE, 'claude_code': claude_version,
                        'model': c['model'], 'effort': c['effort'],
                        'claude_argv': claude_command(c['model'], c['effort']), 'claude_environment': CLAUDE_ENVIRONMENT,
                        'command_environment': command_env_script(),
                        'image': c['image'], 'adapter': ADAPTER, 'web_search': WEB_SEARCH,
                        'egress': {'mode': egress, 'port': EGRESS_PORT,
                                   'allowlist_sha256': hashlib.sha256(NETWORK_ALLOWLIST.read_bytes()).hexdigest(),
                                   'proxy_sha256': hashlib.sha256(EGRESS_PROXY.read_bytes()).hexdigest(),
                                   'model_credential': MODEL_CREDENTIAL, 'pypi_gateway': PYPI_GATEWAY,
                                   'model_provider_hosts': list(MODEL_PROVIDER), 'proxy_alias': GATEWAY_NAME,
                                   'model_domains': self.allowlist['model_domains'],
                                   **({'log_policy': LOG_POLICY} if egress == 'log' else {})}}

    def execute(self, workspace, request, stdout, stderr, *, skills=None, reference=None, codex_args=(), agent_args=()):
        """Run one agent session; `codex_args` are extra `codex exec` options (the final review's model and schema),
        `agent_args` extra `claude` options (C5's review schema) when the runtime runs Claude Code."""
        claude = self.harness == CLAUDE_CODE
        c = self.config
        workspace = Path(workspace).resolve()
        if any(v in str(workspace) for v in (',', '\n', '\r')):
            raise ValueError('workspace path cannot contain commas/newlines')
        skill_mount = []
        staged = {}
        for kind, source, target in (('skills', skills, CLAUDE_SKILLS_TARGET if claude else SKILLS_TARGET),
                                     ('reference', reference, REFERENCE_TARGET)):
            if source is None:
                continue
            source = Path(source).resolve()
            if not source.is_dir() or any(v in str(source) for v in (',', '\n', '\r')) or source.is_relative_to(workspace):
                raise ValueError(f'condition {kind} must be a directory outside the workspace, without commas/newlines')
            skill_mount += ['--mount', f'type=bind,src={source},dst={target},readonly']
            staged[f'condition_{kind}'] = {'source':str(source), 'target':target, 'mount':'bind, read-only'}
        if not workspace.is_dir():
            raise ValueError(f'development workspace does not exist: {workspace}')
        forbid_foreign_git(workspace)
        in_volume = c['workspace_mount'] == 'volume'
        # The controller and Docker daemon can have different mount namespaces
        # (notably Snap Docker's private /tmp). Probe this exact bind without
        # credentials or a model request before allocating an attempt. A volume
        # workspace is copied through the Docker API and needs no daemon-visible path.
        if not in_volume:
            try:
                preflight_run(c['docker'], ['--network', 'none', *restrictions(nested_sandbox=True),
                    '--mount', f'type=bind,src={workspace},dst=/workspace,readonly',
                    '--entrypoint', '/bin/sh', c['image'], '-eu', '-c', 'test -d /workspace'])
            except (ValueError, OSError, subprocess.TimeoutExpired) as error:
                raise ValueError(f'Docker daemon cannot mount workspace {workspace}: {error}. '
                                 'Choose a run root visible to the Docker daemon.') from error
        token = uuid.uuid4().hex
        name = 'po-development-' + token
        egress = {'container':'po-development-egress-' + token, 'network':'po-development-net-' + token,
                  'outside_network':'po-development-out-' + token}
        volume = {'volume':'po-development-ws-' + token, 'loader':'po-development-load-' + token} if in_volume else None
        workspace_mount = (f'type=volume,src={volume["volume"]},dst=/workspace,volume-subpath=workspace' if in_volume
                           else f'type=bind,src={workspace},dst=/workspace')
        boot = ('mkdir -p "$CODEX_HOME"; cp /run/subscription-auth.json "$CODEX_HOME/auth.json"; '
                'chmod 600 "$CODEX_HOME/auth.json"; '
                'login_status="$(codex login status 2>&1)" || '
                '{ echo "Subscription login status unavailable" >&2; exit 1; }; '
                'case "$login_status" in *"Logged in using ChatGPT"*) ;; '
                '*) echo "ChatGPT subscription authentication required" >&2; exit 1 ;; esac; '
                'unset login_status; ' + MODEL_PROXY_BOOT + 'exec "$@"')
        # A pinned developer model, unless the session names its own (the final review's judge).
        pin = c.get('model') if not claude and '-m' not in codex_args else None
        pin_args = ['-m', pin, *(configuration_args({'model_reasoning_effort': c['effort']}) if c.get('effort') else [])] if pin else []
        codex = ['codex', '--no-daemon', 'exec', '--ephemeral', '--ignore-user-config',
                 '--ignore-rules', '--skip-git-repo-check', '--json',
                 '--cd', '/workspace', *pin_args, *codex_args]
        settings = {**workspace_permission_settings(), 'approval_policy':'never',
                    'web_search':WEB_SEARCH, 'model_provider':'openai', 'cli_auth_credentials_store':'file'}
        codex.extend(configuration_args(settings))
        codex.append('-')
        if claude:
            # The OAuth token reaches only the Claude Code process, from the Docker client's environment.
            boot = ('printf "%s" "$PO_COMMAND_ENV" > ' + CLAUDE_COMMAND_ENV + '; unset PO_COMMAND_ENV; '
                    + MODEL_PROXY_BOOT + 'exec "$@"')
            settings = {'argv': claude_command(c['model'], c['effort'], agent_args), 'environment': CLAUDE_ENVIRONMENT}
        allocation_path = workspace.parent / 'runtime.json'
        egress_log = workspace.parent / 'egress.jsonl'
        removals = [['rm', '-f', name], ['rm', '-f', egress['container']], ['network', 'rm', egress['network']],
                    ['network', 'rm', egress['outside_network']]]
        volume_removals = [['rm', '-f', volume['loader']], ['volume', 'rm', volume['volume']]] if in_volume else []
        allocation = {'schema_version':1,'adapter':ADAPTER,'container':name,'egress':egress,
                      'image':c['image'],'sandbox_policy_sha256':self.version['sandbox_policy_sha256'],'state':'allocated','allocated_at':time.time(),
                      'cleanup_argv':docker_command(c['docker'],['rm','-f',name]),
                      'egress_cleanup_argvs':[docker_command(c['docker'],argv) for argv in removals[1:]],
                      'note':'If the controller dies, remove these containers and network before retrying; original workspace/logs must remain.'}
        if in_volume:
            allocation.update(workspace_volume=volume,
                              workspace_cleanup_argvs=[docker_command(c['docker'], argv) for argv in volume_removals],
                              note=allocation['note'] + " The workspace volume holds the attempt's files until it is removed.")
        # Outside the only writable bind mount, durable before creating any Docker resource.
        write_json(allocation_path,allocation)
        done, samples = threading.Event(), []

        def sample():
            while not done.is_set():
                try:
                    value = memory_bytes(docker_run(c['docker'], ['stats', '--no-stream', '--format', '{{.MemUsage}}', name], timeout=3).strip())
                    if value is not None:
                        samples.append(value)
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    pass
                done.wait(.5)

        sampler = threading.Thread(target=sample)
        evidence = {'argv': None, 'exit_status': None, 'memory': {}}
        # Never on a command line, in a log or in evidence: Docker reads it from its own environment.
        model_token = '' if self.scripted_smoke else secrets.token_hex(32)
        proxy, loaded, copied_out = None, not in_volume, None
        try:
            if in_volume:
                try:
                    self.load_workspace(volume, workspace)
                    loaded = True
                except (OSError, ValueError, subprocess.TimeoutExpired, tarfile.TarError) as error:
                    evidence['error'] = 'workspace copy-in failed before authentication or model: ' + str(error)
            if loaded:
                try:
                    proxy = self.start_egress(egress, model_token)
                except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                    evidence['error'] = 'egress setup failed before authentication or model: ' + str(error)
            if proxy is not None:
                # Commands and Codex name the proxy by its alias; `proxy` (its checked address) is evidence.
                argv = docker_command(c['docker'], ['run', '-i', '--name', name, '--network', egress['network'],
                            *restrictions(nested_sandbox=True, proc=c['proc']), *proxy_environment(),
                            '--mount', workspace_mount, *skill_mount])
                environment = docker_environment()
                if self.scripted_smoke:
                    argv += ['--entrypoint', '/bin/sh', c['image'], '-eu', '-c',
                             'test "$(cat)" = "Create hello.txt containing hello." && printf "hello\n" > /workspace/hello.txt']
                elif claude:
                    argv += ['--env', MODEL_TOKEN_VARIABLE, '--env', CLAUDE_TOKEN_VARIABLE,
                             '--env', 'PO_COMMAND_ENV=' + command_env_script(),
                             *[item for name, value in CLAUDE_ENVIRONMENT.items() for item in ('--env', f'{name}={value}')],
                             '--entrypoint', '/bin/sh', c['image'], '-eu', '-c', boot, '--', *settings['argv']]
                    environment[MODEL_TOKEN_VARIABLE] = model_token
                    environment[CLAUDE_TOKEN_VARIABLE] = Path(c['auth_file']).read_text().strip()
                else:
                    argv += ['--env', MODEL_TOKEN_VARIABLE,
                             '--mount', f'type=bind,src={c["auth_file"]},dst=/run/subscription-auth.json,readonly',
                             '--entrypoint', '/bin/sh', c['image'], '-eu', '-c', boot, '--',
                             *codex[:-1], *configuration_args(command_settings()), codex[-1]]
                    environment[MODEL_TOKEN_VARIABLE] = model_token
                sampler.start()
                evidence = execute(argv, workspace, request, stdout, stderr,
                                   env=environment, transform=redact)
        finally:
            done.set()
            if sampler.is_alive():
                sampler.join()
            try:
                egress_log.write_text(redact(docker_run(c['docker'], ['logs', egress['container']])))
            except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                evidence['egress_log_error'] = str(error)
            if in_volume and proxy is not None:
                # The development container ran: bring its workspace back, deletions included.
                try:
                    omitted = self.unload_workspace(volume, workspace, token)
                    if omitted:
                        evidence['workspace_case_collisions_omitted'] = omitted
                    copied_out = True
                except (OSError, ValueError, subprocess.TimeoutExpired, tarfile.TarError) as error:
                    # Never a completed attempt on a workspace that did not come back. The
                    # volume stays for inspection; `principiis cleanup` removes it.
                    copied_out = False
                    evidence['process_exit_status'] = evidence.get('exit_status')
                    evidence['exit_status'] = None
                    message = 'workspace copy-out failed; the volume is kept for inspection: ' + str(error)
                    evidence['error'] = (evidence['error'] + '; ' + message) if evidence.get('error') else message
            errors = []
            for argv in removals + (volume_removals if copied_out is not False else []):
                try:
                    remove(c['docker'], argv)
                except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                    errors.append(str(error))
            if copied_out is False:
                errors.append('workspace volume ' + volume['volume'] + ' kept after a failed copy-out')
            if errors:
                evidence['cleanup_error'] = '; '.join(errors)
                allocation.update(state='cleanup_error',error=evidence['cleanup_error'])
            else:
                allocation.update(state='removed',removed_at=time.time())
            allocation['execution_exit_status'] = evidence.get('exit_status')
            write_json(allocation_path,allocation)
        evidence['memory']['scope'] = 'host Docker client process group only; excludes container agent/tools'
        evidence['container_memory'] = {'peak_sampled_bytes':max(samples) if samples else None,
            'method':'docker stats --no-stream MemUsage, sampled with a 0.5s pause between calls',
            'scope':'development container working set reported by Docker; all processes',
            'limitations':'formatted/rounded sampled values, not RSS or a guaranteed peak; brief processes may be missed'}
        if claude:
            if hasattr(stdout, 'flush'):
                stdout.flush()
            path = getattr(stdout, 'name', None)
            text = Path(path).read_text() if isinstance(path, str) and Path(path).is_file() else getattr(stdout, 'getvalue', str)()
            evidence['claude_code'] = {'harness': CLAUDE_CODE, 'version': self.version['claude_code'],
                'access_mode': 'existing-claude-subscription-oauth-token', 'requested_model': c['model'],
                'model': init_model(text), 'requested_effort': c['effort'], 'settings': settings,
                'clean_runtime_review': c['clean_runtime_review'],
                'filesystem_boundary': 'disposable container; only the workspace (and condition files) are mounted; '
                                       'the login token is an environment variable of the Claude Code process'}
        else:
            evidence['codex'] = {'harness':'codex-cli', 'version':self.version['codex'],
                'access_mode':'existing-chatgpt-subscription', 'authentication_verified':None,
                'authentication_guard':'before exec, require Codex login status to report Logged in using ChatGPT; raw status discarded',
                'model':None, 'reasoning_effort':None, 'requested_model':pin or 'default',
                'requested_reasoning_effort':(pin and c.get('effort')) or 'default', 'settings':settings, 'hosted_model_memory':None,
                'clean_runtime_review':c['clean_runtime_review'],
                'filesystem_boundary':'disposable container; only workspace and subscription auth file are mounted'
                                      + ('; the workspace is a per-attempt Docker volume copied in and out by the controller' if in_volume else '')}
        log = egress_log.read_text() if egress_log.is_file() else ''
        evidence.update(staged)
        evidence['egress'] = {'mode':self.egress, 'log':str(egress_log), **self.version['egress'],
                              **egress_summary(log)}
        evidence['runtime'] = {'image':self.image, 'container':name, 'adapter':ADAPTER,
                               'temporary_filesystems':self.version['temporary_filesystems'],
                               'user':runtime_user(),'sandbox_policy_sha256':self.version['sandbox_policy_sha256'],
                               'allocation':str(allocation_path),'cleanup_state':allocation['state'],
                               'network':NETWORK_DESCRIPTION[self.egress], 'docker_socket':c['docker_socket'],
                               'docker_host':self.version['docker_host'],
                               'workspace':({'mount':'volume', 'volume':volume['volume'], 'copied_out':copied_out}
                                            if in_volume else {'mount':'bind'})}
        return evidence

    def load_workspace(self, volume, workspace):
        """Create the attempt's volume and copy the workspace into it, owned by the runtime user.

        A loader container that never starts mounts the volume root; `docker cp -a` gives
        the copied files the loader's user. The development container mounts only the
        volume's `workspace` subdirectory, so `/workspace` itself belongs to that user.
        """
        c = self.config
        docker_run(c['docker'], ['volume', 'create', volume['volume']])
        docker_run(c['docker'], ['create', '--name', volume['loader'], '--pull', 'never', '--network', 'none',
                                 '--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                                 '--user', runtime_user(), '--mount', f'type=volume,src={volume["volume"]},dst=/po-volume',
                                 '--entrypoint', '/bin/false', c['image']])
        with tempfile.TemporaryFile() as archive:
            with tarfile.open(fileobj=archive, mode='w', format=tarfile.PAX_FORMAT) as tar:
                tar.add(str(workspace), arcname='workspace')
            archive.seek(0)
            copy(c['docker'], ['cp', '-a', '-', volume['loader'] + ':/po-volume'], stdin=archive)

    def unload_workspace(self, volume, workspace, token):
        """Replace the host workspace with the volume's, refusing any entry that would land outside it."""
        staging = workspace.parent / ('.workspace-copy-' + token)
        previous = workspace.parent / ('.workspace-before-' + token)
        try:
            with tempfile.TemporaryFile() as archive:
                copy(self.config['docker'], ['cp', volume['loader'] + ':/po-volume/workspace', '-'], stdout=archive)
                archive.seek(0)
                omitted = extract_workspace(archive, staging)
        except BaseException:
            remove_tree(staging)
            raise
        os.rename(workspace, previous)
        os.rename(staging, workspace)
        remove_tree(previous)
        return omitted

    def start_egress(self, egress, model_token=''):
        """Create the internal network and its proxy; see `start_egress` (module level)."""
        return start_egress(self.config['docker'], self.config['image'], egress, self.allowlist, self.egress, model_token)

    def proxy_listening(self, container, *, timeout=15):
        return proxy_listening(self.config['docker'], container, timeout=timeout)


def start_egress(docker, image, egress, allowlist, mode='allowlist', model_token=''):
    """Create the internal network and the proxy that is its only route out; return the proxy address.

    The proxy starts on the internal network alone, binds to its address there, and
    only then joins its own per-run outside network. It never joins the default
    bridge, so no other container can reach it. It reads `model_token` from its
    environment: it is the credential that `model_domains` require, and never
    appears on a command line. Evaluation preparation (#101) passes no token, so
    model hosts stay refused.
    """
    docker_run(docker, ['network', 'create', '--driver', 'bridge', '--internal', '--ipv6=false', egress['network']])
    network = json.loads(docker_run(docker, ['network', 'inspect', egress['network']]))[0]
    if network.get('Internal') is not True:
        raise ValueError('development network is not internal')
    if network.get('EnableIPv6'):
        raise ValueError('development network has IPv6 enabled')
    docker_run(docker, ['network', 'create', '--driver', 'bridge', '--ipv6=false', egress['outside_network']])
    # The alias exists on the internal network only (Docker's embedded DNS there); the
    # outside network joined below does not carry it.
    docker_run(docker, ['run', '--detach', '--name', egress['container'], '--network', egress['network'],
                        '--network-alias', GATEWAY_NAME, *restrictions(), '--env', MODEL_TOKEN_VARIABLE, '--entrypoint', 'python', image,
                        '-I', '-S', '-c', EGRESS_PROXY.read_text(), mode,
                        json.dumps(allowlist), str(EGRESS_PORT), 'own-address'],
               env={**docker_environment(), MODEL_TOKEN_VARIABLE: model_token})
    status = json.loads(docker_run(docker, ['inspect', egress['container']]))[0]
    address = status['NetworkSettings']['Networks'][egress['network']]['IPAddress']
    listening = proxy_listening(docker, egress['container'])
    if listening != address:
        raise ValueError(f'egress proxy must listen only on its internal address {address}, not {listening}')
    docker_run(docker, ['network', 'connect', egress['outside_network'], egress['container']])
    return address


def proxy_listening(docker, container, *, timeout=15):
    """The address in the proxy's `listening` log line, waiting for it to appear."""
    deadline = time.monotonic() + timeout
    while True:
        for line in docker_run(docker, ['logs', container]).splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get('event') == 'listening':
                return event.get('address')
        if time.monotonic() > deadline:
            raise ValueError('egress proxy did not report its listening address')
        time.sleep(.2)


COPY_TIMEOUT = 900


def copy(docker, args, *, stdin=None, stdout=None):
    """A `docker cp` streaming a tar archive through a file, never a pipe both ways."""
    with tempfile.TemporaryFile() as errors:
        try:
            result = subprocess.run(docker_command(docker, args), stdin=stdin or subprocess.DEVNULL,
                                    stdout=stdout or subprocess.DEVNULL, stderr=errors, env=docker_environment(),
                                    timeout=COPY_TIMEOUT)
        except subprocess.TimeoutExpired as error:
            raise ValueError(f'Docker cp exceeded its {COPY_TIMEOUT}s timeout') from error
        if result.returncode:
            errors.seek(0)
            raise ValueError('Docker cp failed: ' + redact(errors.read().decode(errors='replace')[-2000:]))


def extract_workspace(archive, destination):
    """Extract a `workspace/...` tar into `destination`, which must not exist yet.

    Only directories, regular files, symlinks (kept byte for byte, never followed),
    hard links within the tree and FIFOs. Every member must name a new path whose
    ancestors are directories this extraction created, so no member can escape through
    `..`, an absolute name or a symlink. Set-ID and sticky bits are dropped.

    A member whose name differs only in case from one already extracted (Rails' Sprockets
    cache has `-l` and `-L`) cannot coexist on a case-insensitive host such as macOS APFS: it
    is left out with everything under it. Returns those left-out paths, relative to the
    workspace. An exact repeat is still an error.
    """
    def target(name):
        parts = name.rstrip('/').split('/')
        if name.startswith('/') or parts[0] != 'workspace' or any(p in ('', '.', '..') for p in parts[1:]):
            raise ValueError(f'workspace archive member {name!r} is outside the workspace')
        path = destination.joinpath(*parts[1:])
        for ancestor in [p for p in path.parents if p == destination or destination in p.parents][::-1]:
            if os.path.islink(ancestor) or not stat.S_ISDIR(os.lstat(ancestor).st_mode):
                raise ValueError(f'workspace archive member {name!r} is under a non-directory')
        return path

    directories, omitted = [], []
    with tarfile.open(fileobj=archive, mode='r:') as tar:
        for member in tar:
            if not directories and (member.name.rstrip('/') != 'workspace' or not member.isdir()):
                raise ValueError('workspace archive must start with the workspace directory')
            if directories and member.name.rstrip('/') == 'workspace':
                raise ValueError('workspace archive repeats the workspace directory')
            relative = member.name.rstrip('/').removeprefix('workspace/')
            if any(relative.startswith(skipped + '/') for skipped in omitted):
                continue
            path = destination if not directories else target(member.name)
            if path != destination and os.path.lexists(path):
                if path.name in os.listdir(path.parent):
                    raise ValueError(f'workspace archive member {member.name!r} appears twice')
                omitted.append(relative)
                continue
            mode = member.mode & 0o777
            if member.isdir():
                os.mkdir(path, 0o700)
                directories.append((path, mode, member.mtime))
            elif member.isreg():
                with tar.extractfile(member) as source, open(path, 'xb') as sink:
                    shutil.copyfileobj(source, sink)
                os.chmod(path, mode)
                os.utime(path, (member.mtime, member.mtime))
            elif member.issym():
                os.symlink(member.linkname, path)
            elif member.islnk():
                source = target(member.linkname)
                if source.is_symlink() or not source.is_file():
                    raise ValueError(f'workspace archive hard link {member.name!r} does not name a file')
                os.link(source, path)
            elif member.isfifo():
                os.mkfifo(path, mode)
            else:
                raise ValueError(f'workspace archive member {member.name!r} has an unsupported type')
    if not directories:
        raise ValueError('workspace archive is empty')
    for path, mode, mtime in reversed(directories):
        os.chmod(path, mode)
        os.utime(path, (mtime, mtime))
    return omitted


def remove_tree(path):
    """Remove a directory tree that may contain read-only directories; never follows symlinks."""
    if not os.path.lexists(path):
        return

    def writable(function, name, _error):
        os.chmod(os.path.dirname(name), stat.S_IRWXU)
        if os.path.isdir(name) and not os.path.islink(name):
            os.chmod(name, stat.S_IRWXU)
        function(name)
    shutil.rmtree(path, onerror=writable)


def proxy_environment(address=GATEWAY_NAME):
    return [item for key, value in package_environment(address).items() for item in ('--env', f'{key}={value}')]


def docker_error(stderr):
    """The daemon's error message, without the `exit status N` line Docker CLI 29.9 appends."""
    return re.sub(r'\n?exit status \d+\s*$', '', stderr.strip()).strip()


def remove(docker, argv):
    """Remove a container, network or volume, treating one that is already gone as removed."""
    result = subprocess.run(docker_command(docker, argv), capture_output=True, text=True,
                            env=docker_environment(), timeout=20)
    name = re.escape(argv[-1])
    missing = re.fullmatch(rf'(?:Error response from daemon: )?(?:No such (?:container|network): {name}|network {name} not found'
                           rf'|get {name}: no such volume)',
                           docker_error(result.stderr))
    if result.returncode and not missing:
        raise ValueError(f'Docker {" ".join(argv[:2])} failed: {redact(result.stderr[-2000:])}')

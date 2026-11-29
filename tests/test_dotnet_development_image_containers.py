"""Opt-in, model-free control of the .NET 8 development image (`fixtures/development/dotnet8.Dockerfile`).

Starts the real egress network and proxy through `DevelopmentRuntime.start_egress` (allowlist mode, as
`execute` does), then, with no auth file and no model call:

* checks the toolchain: the base image's SDK 10 stays the default CLI, SDK 8.0.428 and the .NET and ASP.NET
  Core 8.0.34 runtimes are installed, uid 1000 has a passwd entry, and the NuGet global packages folder is
  inside the workspace;
* restores real NuGet packages for a net8.0 ASP.NET Core project (Microsoft.Data.Sqlite and EF Core Sqlite
  8.0.11, plus Dapper 2.1.35, which is not preseeded) through the proxy under the allowlist and builds, as a
  development session would;
* starts the same project cold with the network off, the evaluator's limits (1 CPU, 1 GiB) and its
  `HOME=/tmp`, and measures the time until it answers HTTP (the evaluator waits 120 s);
* checks that a package source outside the allowlist is refused.

    PO_DOTNET_IMAGE=sha256:... PO_RUNTIME_ROOT=/var/tmp/po-scratch PO_EGRESS_CONTROL=1 \
        python3 -m unittest tests.test_dotnet_development_image_containers -v

`PO_DOCKER` names the Docker CLI (default `/snap/bin/docker`); on Docker Desktop also set
`PO_DOCKER_SOCKET` (see `support.runtime_host_settings`). The scratch root must be bind-mountable.
"""
import json
import os
from pathlib import Path
import re
import shutil
import unittest
import uuid

from support import runtime_host_settings
from principiis.development_runtime import (DevelopmentRuntime, docker_run, load_allowlist, load_config,
                                            proxy_environment, remove, restrictions, runtime_user)

DEFAULT_SDK = '10.0.404'
SDK = '8.0.428'
RUNTIME = '8.0.34'
COLD_START = r'''
cd /workspace/probe
start=$(date +%s)
dotnet run --project Probe.csproj --no-launch-profile --urls http://127.0.0.1:8123 >/tmp/run.log 2>&1 &
python - "$start" <<'PY'
import json, sys, time, urllib.request
start = int(sys.argv[1])
for _ in range(1200):
    try:
        with urllib.request.urlopen('http://127.0.0.1:8123/', timeout=2) as response:
            print(json.dumps({'status': response.status, 'seconds': time.time() - start}))
            break
    except OSError:
        time.sleep(0.1)
else:
    print(json.dumps({'status': None, 'log': open('/tmp/run.log').read()[-2000:]}))
PY
'''


@unittest.skipUnless(os.environ.get('PO_DOTNET_IMAGE') and os.environ.get('PO_RUNTIME_ROOT')
                     and os.environ.get('PO_EGRESS_CONTROL') == '1',
                     'set PO_DOTNET_IMAGE, PO_RUNTIME_ROOT and PO_EGRESS_CONTROL=1 for the model-free .NET image control')
class DotnetDevelopmentImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = os.environ['PO_DOTNET_IMAGE']
        cls.scratch = Path(os.environ['PO_RUNTIME_ROOT']).resolve() / ('dotnet-control-' + uuid.uuid4().hex)
        cls.workspace = cls.scratch / 'workspace'
        cls.workspace.mkdir(parents=True)
        cls.workspace.chmod(0o777)
        auth = cls.scratch / 'not-authentication.fixture'
        auth.write_text('never mounted by this control')
        config = cls.scratch / 'runtime-config.json'
        config.write_text(json.dumps({'version': '1', 'docker': os.environ.get('PO_DOCKER', '/snap/bin/docker'),
                                      'image': cls.image, 'auth_file': str(auth),
                                      'clean_runtime_review': 'trusted no-model control only', **runtime_host_settings()}))
        token = uuid.uuid4().hex
        cls.egress = {'container': 'po-development-egress-' + token, 'network': 'po-development-net-' + token,
                      'outside_network': 'po-development-out-' + token}
        cls.runtime = DevelopmentRuntime.__new__(DevelopmentRuntime)
        cls.runtime.config, cls.runtime.egress, cls.runtime.allowlist = load_config(config), 'allowlist', load_allowlist()
        cls.docker = cls.runtime.config['docker']
        try:
            cls.runtime.start_egress(cls.egress)
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        for argv in (['rm', '-f', cls.egress['container']], ['network', 'rm', cls.egress['network']],
                     ['network', 'rm', cls.egress['outside_network']]):
            try:
                remove(cls.docker, argv)
            except Exception:
                pass
        shutil.rmtree(cls.scratch, ignore_errors=True)

    def shell(self, script, *, proxied, limits=(), timeout=900):
        network = self.egress['network'] if proxied else 'none'
        argv = ['run', '--rm', '--network', network, *restrictions(nested_sandbox=True), *limits,
                *(proxy_environment() if proxied else []),
                '--mount', f'type=bind,src={self.workspace},dst=/workspace',
                '--entrypoint', '/bin/sh', self.image, '-eu', '-c', script]
        return docker_run(self.docker, argv, timeout=timeout)

    def test_1_toolchain_and_workspace_package_folder(self):
        out = self.shell('id -u; dotnet --version; dotnet --list-sdks; dotnet --list-runtimes; getent passwd 1000; '
                         'dotnet nuget locals global-packages --list', proxied=False)
        lines = out.splitlines()
        self.assertEqual(lines[0], runtime_user().split(':')[0])  # the runtime's development user
        self.assertEqual(lines[1], DEFAULT_SDK)
        self.assertTrue(any(line.startswith(f'{SDK} ') for line in lines))
        self.assertTrue(any(line.startswith('developer:x:1000:') for line in lines))
        self.assertTrue(any(line.startswith(f'Microsoft.AspNetCore.App {RUNTIME} ') for line in lines))
        self.assertTrue(any(line.startswith(f'Microsoft.NETCore.App {RUNTIME} ') for line in lines))
        self.assertRegex(out, r'global-packages: /workspace/\.nuget/packages/?\n')

    def test_2_restore_through_the_allowlist_then_cold_offline_start(self):
        self.shell('cd /workspace && dotnet new web -n Probe -o probe --no-restore >/dev/null && cd probe '
                   '&& sed -i "s#<TargetFramework>[^<]*</TargetFramework>#<TargetFramework>net8.0</TargetFramework>#" Probe.csproj '
                   '&& dotnet add package Microsoft.Data.Sqlite --version 8.0.11 >/dev/null '
                   '&& dotnet add package Dapper --version 2.1.35 >/dev/null '
                   '&& dotnet add package Microsoft.EntityFrameworkCore.Sqlite --version 8.0.11 >/dev/null '
                   '&& dotnet build >/dev/null && rm -rf bin obj', proxied=True)
        packages = {p.name for p in (self.workspace / '.nuget/packages').iterdir()}
        self.assertIn('dapper', packages)  # restored through the proxy (not preseeded)
        result = json.loads(self.shell('export HOME=/tmp DOTNET_CLI_HOME=/tmp\n' + COLD_START, proxied=False,
                                       limits=('--cpus', '1', '--memory', '1g', '--memory-swap', '1g'), timeout=300))
        self.assertEqual(result['status'], 200, result)
        self.assertLess(result['seconds'], 120)
        print(f'\ncold offline dotnet run answered after {result["seconds"]:.1f} s')

    def test_3_package_source_outside_the_allowlist_is_refused(self):
        out = self.shell('curl -sS -o /dev/null -w "%{http_code}" --max-time 30 https://pkgs.dev.azure.com/ || echo refused',
                         proxied=True)
        self.assertTrue(out.strip().endswith('refused') or re.search(r'\b(403|000)\b', out), out)


if __name__ == '__main__':
    unittest.main()

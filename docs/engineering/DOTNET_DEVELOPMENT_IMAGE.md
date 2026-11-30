# .NET 8 development image for the team expense manager

Status: **built and checked locally on 2026-11-29 (linux/arm64), model-free; not yet used for a live
development run.** Recipe: [`fixtures/development/dotnet8.Dockerfile`](../../fixtures/development/dotnet8.Dockerfile).
The shared `fixtures/development/Dockerfile` is unchanged.

## Why

The team expense manager requests require C#/.NET 8 and ASP.NET Core 8 (`requests/01.txt`). An evaluator binds
only when its manifest `runtime_image` equals the run's development image, so the application needs a pinned
image that can develop and run .NET 8 apps. Its evaluator (`benchmarks/team-expense-manager/evaluator/v2/`)
pins this image as `runtime_image`.

## What it is

- **Base:** `principiis-development:measurement-candidate` (local ID `sha256:a20bdded…`), the image the network
  limits were measured with. It has Codex 0.169.0, Python 3.12, Node 20, PHP 8.4/Composer, Go 1.24 and
  .NET SDK 10.0.404, runs as user 1000:1000 and uses `/workspace`.
- **Added:** .NET SDK 8.0.428 with the .NET and ASP.NET Core 8.0.34 runtimes and 8.0 targeting packs.
  - Source: Microsoft's tarball, verified against the SHA-512 in the 8.0 release metadata.
  - It is merged into `/usr/share/dotnet` without overwriting, so the SDK 10 CLI stays the default driver
    (`dotnet --version` is 10.0.404). That CLI builds `net8.0` projects, and they run on the 8.0 runtime.
  - .NET 8 reached end of support on 2026-11-10; the requests still name it.
- **A passwd entry for uid 1000** (`developer`, home `/home/developer`). .NET 8 named mutexes fail with "cannot
  open the device or file" for a uid without one (found here; SDK 10 is not affected). The development runtime
  on macOS runs the container as the host uid, so this matters to the evaluator, which always uses 1000.
- **A machine-wide NuGet config** (`/etc/opt/NuGet/Config/workspace-packages.config`, no new `ENV`):
  - the global packages folder is `/workspace/.nuget/packages`, so packages restored during development
    stay in the snapshot. Evaluator v2 no longer relies on that: its preparation phase restores into
    `/workspace/.po-nuget` (`NUGET_PACKAGES`) through the development proxy and builds, and the offline app
    runs with `dotnet run --no-build`;
  - a read-only fallback folder `/usr/share/nuget-fallback` is preseeded at build time with
    Microsoft.Data.Sqlite and Microsoft.EntityFrameworkCore.Sqlite 8.0.11 and their dependencies.
- **Nothing else changes:** no package source is added, and no proxy settings or new environment names.

Build:

```bash
docker image inspect principiis-development:measurement-candidate --format '{{.Id}}'   # expect sha256:a20bdded…
tar -C fixtures/development -cf - dotnet8.Dockerfile | docker build -f dotnet8.Dockerfile \
  --build-arg BASE_IMAGE=principiis-development:measurement-candidate -t po-expense-development:dotnet8 -
```

Result on this host: `sha256:1a78d322f0814bf170506664e24c1db09c143222418c1d171b89b371a15070ef` (arm64). A rebuild
gives a new ID, so the image ID, not the recipe, is the pin.

## Network

`api.nuget.org` and `www.nuget.org` are on the allowlist, and the allowlist is unchanged. The opt-in control
`tests/test_dotnet_development_image_containers.py` starts the real egress network and proxy in allowlist mode,
as `execute` does, with no auth file and no model. It showed:

- **Toolchain:** the default SDK is 10.0.404, SDK 8.0.428 is listed, the 8.0.34 runtimes are present, uid 1000
  has a passwd entry, and the global packages folder is `/workspace/.nuget/packages`.
- **Restore through the proxy:** a `net8.0` ASP.NET Core project restores Microsoft.Data.Sqlite and EF Core Sqlite
  8.0.11, plus Dapper 2.1.35, which is not preseeded. Then it builds.
- **Cold offline start:** the same project, started cold with `--network none`, 1 CPU, 1 GiB and `HOME=/tmp`,
  answered HTTP after about 8.5 s. The evaluator waits up to 120 s.
- **Refusal:** a package source outside the allowlist is refused.

```bash
PO_DOTNET_IMAGE=sha256:1a78d322… PO_RUNTIME_ROOT=<scratch> PO_EGRESS_CONTROL=1 PO_DOCKER=<docker> \
  PO_DOCKER_SOCKET=$HOME/.docker/run/docker.sock PO_RUNTIME_PROC=unmasked-for-nested-sandbox \
  python3 -m unittest discover -s tests -p test_dotnet_development_image_containers.py -v
```

## Using it for a run

Use a runtime config for this application whose `image` is the ID above. The evaluator refuses any other
development image: `init` fails with "candidate runtime differs from the retained development image".

## Not verified

- A live Codex development session in this image.
- The Codex workspace sandbox preflight against this image.
- amd64: the recipe supports it, but only arm64 was built.

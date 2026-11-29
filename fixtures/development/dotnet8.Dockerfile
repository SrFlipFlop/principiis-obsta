# Development image for the C#/.NET 8 application (team expense manager).
#
# Base: the measurement-candidate development image the network limits were measured with
# (Codex 0.169.0, Python 3.12, Node 20, PHP 8.4/Composer, Go 1.24, .NET SDK 10.0.404; user 1000:1000,
# /workspace), by its local tag; check that the tag resolves to the expected image ID before building
# (BuildKit cannot use a bare local image ID as a base). The resulting image ID is the pin.
#
# Added for the requests (`requests/01.txt`: C#/.NET 8, ASP.NET Core 8): the .NET 8.0.34 runtimes
# (Microsoft.NETCore.App, Microsoft.AspNetCore.App), their 8.0 targeting packs and SDK 8.0.428, merged
# into /usr/share/dotnet without overwriting anything, so the SDK 10 CLI stays the default driver and
# builds net8.0 projects, which run on the 8.0 runtime. Source: Microsoft's official tarball, verified
# against the SHA-512 in https://builds.dotnet.microsoft.com/dotnet/release-metadata/8.0/releases.json
# (release 8.0.34 of 2026-11-10; .NET 8 reached end of support that day).
#
# The image also gives uid 1000 a passwd entry (`developer`, home /home/developer): .NET 8 named
# mutexes fail for a uid without one. No new ENV names (inspect_image allows only reviewed ones):
#   - a machine-wide NuGet config points the global packages folder at /workspace/.nuget/packages, so
#     packages restored during development (through the egress proxy; api.nuget.org is allowlisted)
#     are retained with the workspace snapshot and the evaluator's offline `dotnet run` finds them;
#   - the same config adds a read-only fallback folder preseeded with Microsoft.Data.Sqlite and
#     Microsoft.EntityFrameworkCore.Sqlite 8.0.11 (restored at build time with NuGet's own signature
#     and hash checks). No package source is added.
#
# Build (BuildKit sets TARGETARCH; arm64 and amd64 are supported):
#   tar -C fixtures/development -cf - dotnet8.Dockerfile | docker build -f dotnet8.Dockerfile \
#     --build-arg BASE_IMAGE=principiis-development:measurement-candidate \
#     -t po-expense-development:dotnet8 -
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
USER 0
ARG TARGETARCH
ARG DOTNET8_SDK_VERSION=8.0.428
ARG DOTNET8_RUNTIME_VERSION=8.0.34
ARG DOTNET8_SDK_SHA512_ARM64=bcc10091e404baaec01d538be8bd7125a33a8338594a6a795b1036128ace747a450d3f1482f16210b6a7ee937b911488676109156ec2c905ce31030badb1b0f2
ARG DOTNET8_SDK_SHA512_AMD64=33212bb99a2bf003973d41106c7e8fe94208a12958ff601d4a476be379403c85a7dc9183a6ec64dfb44ded7102965be09f35add1758e68e9251bae7891d7b7bf
RUN default_sdk="$(dotnet --version)" \
    && case "${TARGETARCH}" in \
      arm64) rid=linux-arm64; sum="${DOTNET8_SDK_SHA512_ARM64}" ;; \
      amd64) rid=linux-x64; sum="${DOTNET8_SDK_SHA512_AMD64}" ;; \
      *) echo "unsupported architecture ${TARGETARCH}" >&2; exit 1 ;; \
    esac \
    && curl -fsSL -o /tmp/dotnet8.tar.gz \
      "https://builds.dotnet.microsoft.com/dotnet/Sdk/${DOTNET8_SDK_VERSION}/dotnet-sdk-${DOTNET8_SDK_VERSION}-${rid}.tar.gz" \
    && echo "${sum}  /tmp/dotnet8.tar.gz" | sha512sum -c - \
    && mkdir /tmp/dotnet8 && tar -xzf /tmp/dotnet8.tar.gz -C /tmp/dotnet8 \
    && cp -an /tmp/dotnet8/. /usr/share/dotnet/ \
    && rm -rf /tmp/dotnet8 /tmp/dotnet8.tar.gz \
    && test "$(dotnet --version)" = "${default_sdk}" \
    && dotnet --list-sdks | grep -q "^${DOTNET8_SDK_VERSION} " \
    && dotnet --list-runtimes | grep -q "^Microsoft.AspNetCore.App ${DOTNET8_RUNTIME_VERSION} " \
    && dotnet --list-runtimes | grep -q "^Microsoft.NETCore.App ${DOTNET8_RUNTIME_VERSION} " \
    && (getent passwd 1000 || useradd --uid 1000 --no-create-home --home-dir /home/developer --shell /bin/sh developer)
ARG SEED_PACKAGES="Microsoft.Data.Sqlite:8.0.11 Microsoft.EntityFrameworkCore.Sqlite:8.0.11"
RUN mkdir -p /tmp/seed /tmp/seed-home /usr/share/nuget-fallback /etc/opt/NuGet/Config \
    && cd /tmp/seed \
    && printf '%s\n' '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net8.0</TargetFramework></PropertyGroup><ItemGroup>' > seed.csproj \
    && for item in ${SEED_PACKAGES}; do \
         printf '<PackageReference Include="%s" Version="%s" />\n' "${item%%:*}" "${item##*:}" >> seed.csproj; done \
    && printf '%s\n' '</ItemGroup></Project>' >> seed.csproj \
    && HOME=/tmp/seed-home DOTNET_CLI_HOME=/tmp/seed-home dotnet restore seed.csproj --packages /usr/share/nuget-fallback \
    && cd / \
    && chmod -R a+rX /usr/share/nuget-fallback \
    && printf '%s\n' '<?xml version="1.0" encoding="utf-8"?>' '<configuration>' '  <config>' \
         '    <add key="globalPackagesFolder" value="/workspace/.nuget/packages" />' '  </config>' \
         '  <fallbackPackageFolders>' '    <add key="image" value="/usr/share/nuget-fallback" />' '  </fallbackPackageFolders>' \
         '</configuration>' > /etc/opt/NuGet/Config/workspace-packages.config \
    && test -d /usr/share/nuget-fallback/microsoft.data.sqlite/8.0.11 \
    && test -d /usr/share/nuget-fallback/microsoft.entityframeworkcore.sqlite/8.0.11 \
    && rm -rf /tmp/* /tmp/.[!.]* /root/.dotnet /root/.nuget /root/.local
WORKDIR /workspace
USER 1000:1000
CMD ["python", "app.py"]

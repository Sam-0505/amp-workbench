#!/usr/bin/env bash
set -euo pipefail
obs_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
obs_home="$HOME/.local/share/amp-workbench/observability"
obs_version=2.23.0
case "$(uname -m)" in
  x86_64) obs_arch=amd64; obs_checksum=4b7bd152ed31d2205e4e73b873d289c61cd3fabaecc86443070143448d40b753 ;;
  aarch64) obs_arch=arm64; obs_checksum=cae0446021462a6da5e1dc2663d047450cb5974e4e398886d2adcaca05d26ab7 ;;
  *) echo 'The local viewer supports Linux x86_64 and aarch64.' >&2; exit 1 ;;
esac
obs_package="jaeger-$obs_version-linux-$obs_arch"
obs_binary="$obs_home/$obs_package/jaeger"
obs_action="${1:-start}"
case "$obs_action" in
  setup|start)
    if [[ ! -x "$obs_binary" ]]; then
      mkdir -p "$obs_home"
      obs_archive="$(mktemp "$obs_home/download.XXXXXX.tar.gz")"
      trap 'rm -f -- "$obs_archive"' EXIT
      curl --fail --location --retry 3 --connect-timeout 10 --max-time 180 \
        "https://github.com/jaegertracing/jaeger/releases/download/v$obs_version/$obs_package.tar.gz" \
        --output "$obs_archive"
      printf '%s  %s\n' "$obs_checksum" "$obs_archive" | sha256sum --check --status
      # Hashes above are pinned from the official v2.23.0 release SHA256 manifest.
      tar --extract --gzip --file "$obs_archive" --directory "$obs_home" "$obs_package/jaeger"
      chmod 755 "$obs_binary"
      rm -f -- "$obs_archive"
      trap - EXIT
    fi
    if [[ "$obs_action" == setup ]]; then "$obs_binary" version; exit 0; fi
    ;;
  stop|status) ;;
  *) echo 'Usage: bash scripts/observability.sh setup|start|stop|status' >&2; exit 2 ;;
esac
exec python3 "$obs_root/workbench/observability/processes.py" "$obs_action" "$obs_root" "$obs_binary"

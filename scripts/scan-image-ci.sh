#!/usr/bin/env bash
# Scan the already-built release candidate; do not rebuild it for scanning.
set -euo pipefail
image="${1:?image required}"
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
asset=trivy_0.77.0_Linux-64bit.tar.gz
curl --fail --silent --show-error --location --retry 2 \
  "https://github.com/aquasecurity/trivy/releases/download/v0.77.0/$asset" -o "$temp/$asset"
(
  cd "$temp"
  echo "c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6  $asset" | sha256sum --check
  tar -xzf "$asset" trivy
)
"$temp/trivy" image --image-src docker --scanners vuln --severity HIGH,CRITICAL \
  --ignore-unfixed --exit-code 1 --timeout 5m "$image"

#!/usr/bin/env bash
# Shared by branch checks and the tag release workflow (Linux AMD64).
set -euo pipefail
bin="$RUNNER_TEMP/kind-bin"
mkdir -p "$bin"
cd "$bin"
curl --fail --silent --show-error --location --retry 2 \
  https://github.com/kubernetes-sigs/kind/releases/download/v0.33.0/kind-linux-amd64 -o kind
curl --fail --silent --show-error --location --retry 2 \
  https://dl.k8s.io/release/v1.36.4/bin/linux/amd64/kubectl -o kubectl
echo "aee6151561422756b764a4ae28e7f44cda5af5a9eead3cc9985112b1de8d8e0d  kind" | sha256sum --check
echo "8b8f088da2dab964f853b38464033b1be15ede2839eca751482357c45abdd05a  kubectl" | sha256sum --check
chmod +x kind kubectl
echo "$bin" >> "$GITHUB_PATH"

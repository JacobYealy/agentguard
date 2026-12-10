#!/usr/bin/env bash
# Docker reports the registry manifest digest, not the local image config ID.
set -euo pipefail
target="${1:?image tag required}"
log=$(mktemp)
trap 'rm -f "$log"' EXIT
docker push "$target" | tee "$log" >&2
digest=$(awk '$2 == "digest:" && $4 == "size:" {print $3}' "$log")
if [[ ! $digest =~ ^sha256:[0-9a-f]{64}$ ]]; then
  echo "Docker did not report one valid manifest digest" >&2
  exit 1
fi
printf '%s\n' "$digest"

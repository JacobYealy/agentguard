#!/usr/bin/env bash
# A version may already exist after a completed attempt. Never move it.
set -euo pipefail
source="${1:?source digest reference required}"
target="${2:?version tag required}"
expected="${source##*@}"
if [[ ! $expected =~ ^sha256:[0-9a-f]{64}$ ]]; then
  echo "Promotion requires a SHA-256 manifest digest" >&2
  exit 1
fi

read_digest() {
  awk '$1 == "Digest:" && !seen++ {print $2}'
}

if result=$(docker buildx imagetools inspect "$target" 2>&1); then
  current=$(read_digest <<< "$result")
  if [[ $current != "$expected" ]]; then
    echo "Refusing to replace existing version $target ($current)" >&2
    exit 1
  fi
else
  # Missing manifests are expected on the first release. Fail closed on
  # access errors, network errors, and other unexpected registry responses.
  if ! grep -Eqi '(manifest unknown|(^|: )name unknown|: not found$)' <<< "$result"; then
    printf '%s\n' "$result" >&2
    exit 1
  fi
  docker buildx imagetools create --prefer-index=false --tag "$target" "$source"
fi

result=$(docker buildx imagetools inspect "$target")
current=$(read_digest <<< "$result")
if [[ $current != "$expected" ]]; then
  echo "Version digest differs from the tested digest" >&2
  exit 1
fi
printf '%s resolves to %s\n' "$target" "$expected"

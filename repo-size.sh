#!/usr/bin/env bash
# Print the size of the published rpm-repo image (sum of its compressed layer
# sizes, read from the registry manifest; nothing is pulled), and add it to the
# GitHub Actions run summary when there is one. The repo image is what every
# host's mirror pulls, so its size is worth seeing on every publish.
#
# Optional by design: callers run it with `|| true`, so a registry hiccup here
# never fails a publish.
#
# Usage: ./repo-size.sh [tag]   (default: $PUBLISH_TAG, else latest)
set -euo pipefail

IMAGE="${RPM_REPO_IMAGE:-ghcr.io/gemini-rtsw/rpm-repo}"
TAG="${1:-${PUBLISH_TAG:-latest}}"

bytes=$(docker manifest inspect -v "$IMAGE:$TAG" \
  | jq '[ (if type == "array" then .[0] else . end)
          | (.OCIManifest // .SchemaV2Manifest).layers[].size ] | add')

gb=$(awk -v b="$bytes" 'BEGIN { printf "%.2f", b / 1e9 }')
line="rpm-repo:$TAG size: $gb GB ($bytes bytes, compressed layers) on $(date -u +%F)"
echo "$line"

if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  { echo "### rpm-repo size"; echo; echo "$line"; } >> "$GITHUB_STEP_SUMMARY"
fi

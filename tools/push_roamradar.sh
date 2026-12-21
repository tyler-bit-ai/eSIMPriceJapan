#!/usr/bin/env bash
# Push a RoamRadar bundle (track B) into tyler-bit-ai/roamradar public/data/<source>/.
#
#   ROAMRADAR_PUSH_TOKEN=... tools/push_roamradar.sh <bundle_dir> <source> [commit message]
#
# Only public/data/<source>/ is replaced, so the four collectors never touch each other's files.
# Concurrent pushes are retried with a rebase. Same script in eSIMPriceJapan, eSIMPriceUSA,
# eSIMPriceCollectorDomestic and kresident.
set -euo pipefail

bundle=$(cd "${1:?bundle dir}" && pwd)
source=${2:?source name (jp|us|domestic|arrivals)}
message=${3:-"data(${source}): update from ${GITHUB_REPOSITORY:-local}"}
repo=${ROAMRADAR_REPO:-tyler-bit-ai/roamradar}
branch=${ROAMRADAR_BRANCH:-main}

[ -f "$bundle/manifest.json" ] || { echo "no manifest.json in $bundle" >&2; exit 1; }
if [ -z "${ROAMRADAR_PUSH_TOKEN:-}" ]; then echo "::warning::ROAMRADAR_PUSH_TOKEN is not set; skipping roamradar push"; exit 0; fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
url="https://x-access-token:${ROAMRADAR_PUSH_TOKEN}@github.com/${repo}.git"

git clone --quiet --depth 1 --branch "$branch" "$url" "$work/rr"
cd "$work/rr"
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

dest="public/data/${source}"
rm -rf "$dest"
mkdir -p "$dest"
cp -R "$bundle"/. "$dest"/
git add -A "$dest"
if git diff --cached --quiet; then
  echo "roamradar: ${source} unchanged"
  exit 0
fi
git commit --quiet -m "$message"

for attempt in 1 2 3; do
  if git push --quiet origin "HEAD:${branch}"; then
    echo "roamradar: pushed ${source} ($(git rev-parse --short HEAD))"
    exit 0
  fi
  echo "roamradar: push rejected (attempt ${attempt}), rebasing" >&2
  git fetch --quiet --depth 20 origin "$branch"
  git rebase --quiet "origin/${branch}"
  sleep $((attempt * 5))
done
echo "roamradar: push failed after 3 attempts" >&2
exit 1

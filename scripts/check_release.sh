#!/usr/bin/env bash
# Read-only preflight for a maintainer and the release job.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
commit=$(git rev-parse HEAD)
tag=v$(python3 -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')
repo=${GITHUB_REPOSITORY:-labodj/labo-smart-home}

if [[ ${GITHUB_REF_TYPE:-} == tag ]]; then
  [[ "$GITHUB_REF_NAME" == "$tag" && "$(git rev-parse "refs/tags/$tag^{commit}")" == "$commit" ]] || {
    echo "Expected $tag at $commit." >&2
    exit 1
  }
else
  [[ -z "$(git status --porcelain)" ]] || { echo "Commit pending changes first." >&2; exit 1; }
  if git show-ref --verify --quiet "refs/tags/$tag"; then
    echo "$tag already exists locally. Never move a published tag." >&2
    exit 1
  fi
  remote=$(git ls-remote --tags origin "refs/tags/$tag")
  [[ -z "$remote" ]] || { echo "$tag already exists on origin." >&2; exit 1; }
fi

# A successful run for another commit, a PR or the tag itself cannot qualify.
result=$(gh run list --repo "$repo" --workflow ci.yml --branch main --event push \
  --commit "$commit" --limit 1 --json headSha,conclusion --jq '.[0] | [.headSha,.conclusion] | join(" ")')
[[ "$result" == "$commit success" ]] || {
  echo "Wait for a successful main push run at $commit before tagging $tag." >&2
  exit 1
}
echo "Verified $tag at $commit."

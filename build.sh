#!/bin/bash
#
# Packages every chart into build/ (a checkout of gh-pages) and rebuilds its index.
# GITHUB_PUSH=true commits and pushes the result to gh-pages.
# Any failed step stops the script with a non-zero status, so the release job fails instead of publishing
# an index without the new chart versions.

set -euo pipefail

GITHUB_PUSH=${GITHUB_PUSH:-false}

SHELL_DIR=$(dirname "$0")

USERNAME=${CIRCLE_PROJECT_USERNAME:-opspresso}
REPONAME=${CIRCLE_PROJECT_REPONAME:-helm-charts}

GIT_USERNAME="nalbam-bot"
GIT_USEREMAIL="bot@nalbam.com"

# Add only the repositories that chart dependencies use (helm dependency build resolves them by URL).
# repos.txt is a list for people; an outage of a repository that no chart uses must not stop a release.
index=0
for url in $(sed -n 's/^ *repository: *"*\([^"]*\)"*$/\1/p' "${SHELL_DIR}"/charts/*/Chart.yaml | sort -u); do
  index=$((index + 1))
  helm repo add "dependency-${index}" "${url}"
done

for dir in $(find "${SHELL_DIR}/charts" -mindepth 1 -maxdepth 1 -type d); do
  echo
  echo "Processing $dir"

  rm -rf "$dir/charts"

  if [ "$(helm dep list "$dir" 2>/dev/null | wc -l)" -gt 1 ]; then
    echo "Processing chart dependencies"
    helm --debug dep build "$dir"
  fi

  helm --debug package "$dir"
done

cp README.md "${SHELL_DIR}/build/"
mv -f ./*.tgz "${SHELL_DIR}/build/"

echo
pushd "${SHELL_DIR}/build"

helm repo index .

if [ "${GITHUB_PUSH}" == "true" ]; then
  echo
  echo "Pushing to GitHub..."

  git config --global user.name "${GIT_USERNAME}"
  git config --global user.email "${GIT_USEREMAIL}"

  git add .

  if git diff --cached --quiet; then
    echo "Nothing to publish."
  else
    git commit -m "Publish charts"
    git push -q "https://${GITHUB_TOKEN}@github.com/${USERNAME}/${REPONAME}.git" gh-pages
  fi
fi

popd

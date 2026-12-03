#!/bin/bash
# tools/release.sh
#
# ==============================================================================
# GIT RELEASE SCRIPT
# Automates the Git workflow (add, commit, optional tag, push) on the active branch.
#
# Usage (without tag):
#   ./tools/release.sh "feat: release message"
#
# Usage (with tag):
#   ./tools/release.sh "chore: tag baseline" v1
# ==============================================================================

set -euo pipefail

commitMsg=${1:-}
tagName=${2:-}

if [ -z "$commitMsg" ]; then
    read -r -p "Enter commit message: " commitMsg
    if [ -z "$tagName" ]; then
        read -r -p "Enter tag name (optional, leave empty to skip): " tagName
    fi
fi

if [ -z "$commitMsg" ]; then
    echo -e "\e[33mCommit message is required. Aborting.\e[0m"
    exit 1
fi

currentBranch=$(git rev-parse --abbrev-ref HEAD)
if [ -z "$currentBranch" ] || [ "$currentBranch" = "HEAD" ]; then
    echo -e "\e[31mUnable to determine active Git branch (detached HEAD). Aborting.\e[0m"
    exit 1
fi

echo -e "\e[36mActive branch detected: ${currentBranch}\e[0m"

echo -e "\e[36mStaging and committing...\e[0m"
git add .
git commit -m "$commitMsg"

if [ -n "$tagName" ]; then
    echo -e "\e[36mCreating tag ${tagName}...\e[0m"
    git tag "$tagName"
    echo -e "\e[36mPushing ${currentBranch} and tag ${tagName} to origin...\e[0m"
    git push origin "$currentBranch" "$tagName"
else
    echo -e "\e[36mPushing ${currentBranch} to origin (without tag)...\e[0m"
    git push origin "$currentBranch"
fi

echo -e "\e[32mRelease completed successfully on ${currentBranch}!\e[0m"

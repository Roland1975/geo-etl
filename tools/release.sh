#!/bin/bash
# tools/release.sh
#
# ==============================================================================
# SCRIPT DE PUBLICATION (GIT RELEASE)
# Automatise le flux de travail Git (add, commit, tag optionnel, push) sur la branche active.
#
# Utilisation (Sans tag) :
#   ./tools/release.sh "Mon message de commit"
#
# Utilisation (Avec tag) :
#   ./tools/release.sh "Mon message de commit" vX.XX
# ==============================================================================

set -euo pipefail

commitMsg=${1:-}
tagName=${2:-}

if [ -z "$commitMsg" ]; then
    read -p "Entrez le message de commit : " commitMsg
    if [ -z "$tagName" ]; then
        read -p "Entrez le nom du tag (optionnel, laisser vide pour ignorer) : " tagName
    fi
fi

if [ -z "$commitMsg" ]; then
    echo -e "\e[33mLe message de commit est obligatoire. Annulation.\e[0m"
    exit 1
fi

currentBranch=$(git rev-parse --abbrev-ref HEAD)
if [ -z "$currentBranch" ]; then
    echo -e "\e[31mImpossible de déterminer la branche Git active. Annulation.\e[0m"
    exit 1
fi

echo -e "\e[36mBranche active détectée : ${currentBranch}\e[0m"

echo -e "\e[36mAjout et Commit...\e[0m"
git add .
git commit -m "$commitMsg"

if [ -n "$tagName" ]; then
    echo -e "\e[36mCréation du tag ${tagName}...\e[0m"
    git tag "$tagName"
    echo -e "\e[36mPush de ${currentBranch} et du tag ${tagName} vers origin...\e[0m"
    git push origin "$currentBranch" "$tagName"
else
    echo -e "\e[36mPush de ${currentBranch} vers origin (sans tag)...\e[0m"
    git push origin "$currentBranch"
fi

echo -e "\e[32mTerminé avec succès sur ${currentBranch} !\e[0m"
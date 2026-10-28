#!/bin/bash
# tools/release.sh
# VERSION ID: 02
#
# ==============================================================================
# SCRIPT DE PUBLICATION (GIT RELEASE)
# Automatise le flux de travail Git (add, commit, tag, push) sur la branche active.
#
# Rendre exécutable (une seule fois) :
#   chmod +x tools/release.sh
#
# Utilisation (Mode interactif) :
#   ./tools/release.sh
#
# Utilisation (Mode direct) :
#   ./tools/release.sh "Mon message de commit" vX.XX
# ==============================================================================

commitMsg=$1
tagName=$2

if [ -z "$commitMsg" ]; then
    read -p "Entrez le message de commit : " commitMsg
fi

if [ -z "$tagName" ]; then
    read -p "Entrez le nom du tag (ex: vX.XX) : " tagName
fi

if [ -z "$commitMsg" ] || [ -z "$tagName" ]; then
    echo -e "\e[33mLe message et le tag sont obligatoires. Annulation.\e[0m"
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

echo -e "\e[36mCréation du tag ${tagName}...\e[0m"
git tag "$tagName"

echo -e "\e[36mPush de ${currentBranch} et du tag ${tagName} vers origin...\e[0m"
git push origin "$currentBranch" "$tagName"

echo -e "\e[32mTerminé avec succès sur ${currentBranch} !\e[0m"
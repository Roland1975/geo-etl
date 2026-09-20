#!/bin/bash

# Demande des saisies utilisateur
read -p "Entrez le message de commit : " commitMsg
read -p "Entrez le nom du tag (ex: v0.03) : " tagName

# Vérification que les chaînes ne sont pas vides
if [ -z "$commitMsg" ] || [ -z "$tagName" ]; then
    echo -e "\e[33mLe message et le tag sont obligatoires. Annulation.\e[0m"
    exit 1
fi

echo -e "\e[36mBasculement sur main...\e[0m"
git checkout main

echo -e "\e[36mAjout et Commit...\e[0m"
git add .
git commit -m "$commitMsg"

echo -e "\e[36mCréation du tag...\e[0m"
git tag "$tagName"

echo -e "\e[36mPush de main et du tag vers origin...\e[0m"
git push origin main "$tagName"

echo -e "\e[32mTerminé !\e[0m"

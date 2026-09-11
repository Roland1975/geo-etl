# release.ps1

$commitMsg = Read-Host "Entrez le message de commit"
$tagName = Read-Host "Entrez le nom du tag (ex: v0.22)"

if ([string]::IsNullOrWhiteSpace($commitMsg) -or [string]::IsNullOrWhiteSpace($tagName)) {
    Write-Warning "Le message et le tag sont obligatoires. Annulation."
    exit
}

Write-Host "Basculement sur main..." -ForegroundColor Cyan
git checkout main

Write-Host "Ajout et Commit..." -ForegroundColor Cyan
git add .
git commit -m $commitMsg

Write-Host "Création du tag..." -ForegroundColor Cyan
git tag $tagName

Write-Host "Push de main et du tag vers origin..." -ForegroundColor Cyan
git push origin main $tagName

Write-Host "Terminé !" -ForegroundColor Green
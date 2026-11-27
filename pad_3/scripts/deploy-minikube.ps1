# Builds the images, loads them into Minikube, creates the Secret and applies all Kubernetes manifests.
# Run from any folder after "minikube start":   .\scripts\deploy-minikube.ps1
param([switch]$SkipBuild)

$ErrorActionPreference = "Stop"
$lab3 = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $lab3

$images = "gateway", "auth-service", "user-service", "course-service", "enrollment-service",
          "progress-service", "notification-service", "frontend"

if (-not $SkipBuild) {
    Write-Host "==> Building images (docker compose build)" -ForegroundColor Cyan
    docker compose build
    if ($LASTEXITCODE -ne 0) { throw "docker compose build failed" }
}

Write-Host "==> Loading images into Minikube" -ForegroundColor Cyan
foreach ($name in $images) {
    Write-Host "    learn-platform/${name}:1.0"
    minikube image load "learn-platform/${name}:1.0" --overwrite=true
    if ($LASTEXITCODE -ne 0) { throw "minikube image load failed for $name" }
}

Write-Host "==> Creating the Secret from .env" -ForegroundColor Cyan
& (Join-Path $PSScriptRoot "create-secret.ps1")

Write-Host "==> Applying manifests" -ForegroundColor Cyan
kubectl apply -f k8s/namespace.yaml
kubectl apply -R -f k8s/
if ($LASTEXITCODE -ne 0) { throw "kubectl apply failed" }

Write-Host "==> Waiting for the Deployments to become available" -ForegroundColor Cyan
kubectl -n learn-platform rollout status statefulset/rabbitmq --timeout=300s
foreach ($name in $images) {
    kubectl -n learn-platform rollout status "deployment/$name" --timeout=300s
}
kubectl -n learn-platform get pods -o wide

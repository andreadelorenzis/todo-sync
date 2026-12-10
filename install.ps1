# Installa (o aggiorna) todo-planner su Windows e aggiunge il comando `todo` al PATH.
# Uso:  irm https://raw.githubusercontent.com/andreadelorenzis/todo-planner/main/install.ps1 | iex
$ErrorActionPreference = 'Stop'
$repo = 'git+https://github.com/andreadelorenzis/todo-planner'

if (Get-Command python -ErrorAction SilentlyContinue) { $py = @('python') }
elseif (Get-Command py -ErrorAction SilentlyContinue) { $py = @('py', '-3') }
else { throw 'Python non trovato: installalo da https://www.python.org/downloads/ e riprova.' }

$exe = $py[0]
$pyArgs = @($py | Select-Object -Skip 1)

Write-Host 'Installo todo-planner...'
# il vecchio nome del pacchetto installava lo stesso comando `todo`
try { & $exe @pyArgs -m pip uninstall --yes --quiet --disable-pip-version-check todo-sync 2>&1 | Out-Null } catch { }
& $exe @pyArgs -m pip install --user --upgrade --force-reinstall --no-warn-script-location --disable-pip-version-check --quiet $repo
if ($LASTEXITCODE -ne 0) { throw 'pip install non riuscito.' }

$scripts = (& $exe @pyArgs -c "import sysconfig; print(sysconfig.get_path('scripts', 'nt_user'))").Trim()

$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (-not $userPath) { $userPath = '' }
$parts = $userPath -split ';' | Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') }
if ($parts -notcontains $scripts.TrimEnd('\')) {
    $newPath = (@($userPath.TrimEnd(';')) + $scripts | Where-Object { $_ }) -join ';'
    [Environment]::SetEnvironmentVariable('Path', $newPath, 'User')
    Write-Host "Aggiunto al PATH: $scripts"
}
# rende `todo` disponibile subito anche in questa finestra
if (($env:Path -split ';') -notcontains $scripts) { $env:Path = "$env:Path;$scripts" }

Write-Host "Fatto! Prova:  todo add prova"

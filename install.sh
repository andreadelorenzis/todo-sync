#!/bin/sh
# Installa (o aggiorna) todo-planner su Linux / macOS / Termux e mette `todo` nel PATH.
# Uso:  curl -fsSL https://raw.githubusercontent.com/andreadelorenzis/todo-planner/main/install.sh | sh
set -e
REPO="git+https://github.com/andreadelorenzis/todo-planner"

if command -v python3 >/dev/null 2>&1; then PY=python3
elif command -v python >/dev/null 2>&1; then PY=python
else echo "Python non trovato: installalo (es. 'pkg install python' su Termux) e riprova." >&2; exit 1
fi

echo "Installo todo-planner..."
# il vecchio nome del pacchetto installava lo stesso comando `todo`
if command -v pipx >/dev/null 2>&1; then pipx uninstall todo-sync >/dev/null 2>&1 || true; fi
$PY -m pip uninstall --yes --quiet todo-sync >/dev/null 2>&1 || true
if command -v pipx >/dev/null 2>&1; then
    pipx install --force "$REPO"
    BIN="$(pipx environment --value PIPX_BIN_DIR 2>/dev/null || echo "$HOME/.local/bin")"
elif [ -n "$PREFIX" ] && [ -d "$PREFIX/bin" ] && echo "$PREFIX" | grep -q termux; then
    # Termux: pip installa direttamente in $PREFIX/bin, che è già nel PATH
    $PY -m pip install --disable-pip-version-check --upgrade --force-reinstall --quiet "$REPO"
    BIN="$PREFIX/bin"
else
    # --break-system-packages serve sulle distro recenti (Debian/Raspberry Pi OS);
    # è innocuo qui: installazione --user e nessuna dipendenza.
    $PY -m pip install --disable-pip-version-check --user --upgrade --force-reinstall --quiet "$REPO" 2>/dev/null \
        || $PY -m pip install --disable-pip-version-check --user --upgrade --force-reinstall --quiet --break-system-packages "$REPO"
    BIN="$($PY -c "import sysconfig, os; print(sysconfig.get_path('scripts', os.name + '_user'))")"
fi

case ":$PATH:" in
    *":$BIN:"*) ;;
    *)
        LINE="export PATH=\"$BIN:\$PATH\""
        for rc in "$HOME/.profile" "$HOME/.bashrc" "$HOME/.zshrc"; do
            if [ -f "$rc" ] || [ "$rc" = "$HOME/.profile" ]; then
                grep -qsF "$LINE" "$rc" || printf '\n# todo-planner\n%s\n' "$LINE" >> "$rc"
            fi
        done
        echo "Aggiunto $BIN al PATH: apri un nuovo terminale (o esegui: $LINE)"
        ;;
esac

echo "Fatto! Prova:  todo add prova"

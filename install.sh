#!/bin/sh
# Linnex Agent — установщик одной строкой:
#   curl -fsSL https://linnex.io/install.sh | sh
#
# Почему curl, а не браузер: браузеры помечают скачанное атрибутом quarantine,
# и macOS Gatekeeper блокирует любой неподписанный нотаризованный бинарь.
# curl этого атрибута не ставит — так устроены rustup, deno, uv и весь
# современный CLI-мир. Бинарь при этом тот же самый, байт в байт.
set -eu

REPO="zamb124/agent-lab"
BIN_DIR="${LINNEX_BIN_DIR:-$HOME/.local/bin}"
BIN="$BIN_DIR/linnex-agent"

main() {
    os="$(uname -s)"
    arch="$(uname -m)"
    case "$os" in
        Darwin) target_os="apple-darwin" ;;
        Linux) target_os="unknown-linux-gnu" ;;
        *) echo "ошибка: $os не поддерживается этим установщиком (Windows: скачайте zip со страницы релизов)" >&2; exit 1 ;;
    esac
    case "$arch" in
        arm64|aarch64) target_arch="aarch64" ;;
        x86_64|amd64) target_arch="x86_64" ;;
        *) echo "ошибка: архитектура $arch не поддерживается" >&2; exit 1 ;;
    esac

    asset="linnex-agent-${target_arch}-${target_os}.tar.gz"
    url="https://github.com/${REPO}/releases/latest/download/${asset}"
    echo "Linnex Agent: скачиваю ${asset}…"

    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    curl -fsSL "$url" -o "$tmp/agent.tar.gz"
    tar xzf "$tmp/agent.tar.gz" -C "$tmp"

    mkdir -p "$BIN_DIR"
    mv "$tmp/linnex-agent" "$BIN"
    chmod +x "$BIN"
    # Страховка на случай ручного скачивания архива браузером ранее.
    if [ "$os" = "Darwin" ]; then
        xattr -cr "$BIN" 2>/dev/null || true
    fi
    echo "установлен: $BIN"

    # Регистрация в Zed: insertion-only правка settings.json с бэкапом.
    # Бинарь уже в стабильном пути, поэтому регистрация не устареет.
    if "$BIN" install 2>/dev/null; then
        echo "зарегистрирован в Zed — перезапустите редактор"
    fi

    case ":$PATH:" in
        *":$BIN_DIR:"*) ;;
        *) echo "внимание: $BIN_DIR не в PATH — добавьте: export PATH=\"$BIN_DIR:\$PATH\"" ;;
    esac

    echo ""
    echo "Дальше: $BIN login — вход через браузер, и агент готов к работе."
    echo "Документация: https://linnex.io/docs/desktop/linnex-agent"
}

main

#!/bin/sh
set -eu
here=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd -P)
for app in "$here/FormaLex.app" "/Applications/FormaLex.app" "$HOME/Applications/FormaLex.app"; do
    if [ -x "$app/Contents/MacOS/FormaLex" ]; then
        exec "$app/Contents/MacOS/FormaLex" --stop "$@"
    fi
done
printf '%s\n' '未找到 FormaLex.app。请将此脚本放在应用旁，或在终端运行该应用内的 Contents/MacOS/FormaLex --stop。' >&2
exit 1

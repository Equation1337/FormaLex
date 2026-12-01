#!/bin/sh
set -eu

here=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd -P)
if [ -f "$here/../Resources/app/tools/portable_launcher.py" ]; then
    base=$(CDPATH= cd -P -- "$here/../Resources" && pwd -P)
    FORMALEX_LAUNCH_DIR=$(CDPATH= cd -P -- "$here/../../.." && pwd -P)
else
    base=$here
    FORMALEX_LAUNCH_DIR=$here
fi
export FORMALEX_LAUNCH_DIR
python="$base/runtime/bin/python3"
launcher="$base/app/tools/portable_launcher.py"

# Prefer the machine's installed trust store, including its enterprise certificates.
if [ -z "${SSL_CERT_FILE+x}" ] && [ -z "${SSL_CERT_DIR+x}" ]; then
    for bundle in /etc/ssl/cert.pem /etc/ssl/certs/ca-certificates.crt \
        /etc/pki/tls/certs/ca-bundle.crt /etc/ssl/ca-bundle.pem \
        /etc/ca-certificates/extracted/tls-ca-bundle.pem; do
        if [ -r "$bundle" ]; then
            SSL_CERT_FILE=$bundle
            export SSL_CERT_FILE
            break
        fi
    done
    if [ -z "${SSL_CERT_FILE+x}" ] && [ ! -d /etc/ssl/certs ]; then
        for bundle in "$base"/runtime/lib/python*/site-packages/pip/_vendor/certifi/cacert.pem; do
            if [ -r "$bundle" ]; then
                SSL_CERT_FILE=$bundle
                export SSL_CERT_FILE
            fi
        done
    fi
fi

if [ "$#" -eq 0 ] && [ -x /usr/bin/osascript ] && [ ! -t 2 ]; then
    if message=$("$python" -I -B -X utf8 "$launcher" 2>&1); then
        exit 0
    else
        code=$?
        /usr/bin/osascript - "$message" <<'APPLESCRIPT'
on run argv
    display alert "FormaLex 无法启动" message (item 1 of argv) as critical
end run
APPLESCRIPT
        exit "$code"
    fi
fi
exec "$python" -I -B -X utf8 "$launcher" "$@"

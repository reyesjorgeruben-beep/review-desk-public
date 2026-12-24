#!/bin/zsh
cd -- "${0:A:h}" || exit 1
umask 077

for runtime in python3 python3.15 python3.14 python3.13 python3.12 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    if "$runtime" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
        exec "$runtime" -m desk.macos
    fi
done
echo "Review Desk requires Python 3.12 or newer. Check your Terminal PATH."
exit 1

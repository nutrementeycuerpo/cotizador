#!/bin/sh
# Sube a nutrementeycuerpo/cotizador (publico, lo que usa Render) la version actual sin las notas internas.
set -e
cd "$(dirname "$0")/.."
export GIT_INDEX_FILE=$(mktemp -u)
git read-tree HEAD
git rm -q --cached CLAUDE.md LEEME.md
git rm -q -r --cached --ignore-unmatch .github ios
ARBOL=$(git write-tree)
unset GIT_INDEX_FILE
git fetch -q render main
C=$(git commit-tree "$ARBOL" -p FETCH_HEAD -m "$(git log -1 --format=%s)")
export GH_TOKEN=$(gh auth token -u nutrementeycuerpo)
git -c credential.helper= -c "credential.helper=!f() { echo username=x-access-token; echo password=\$GH_TOKEN; }; f" push -q render "$C:refs/heads/main"
echo "publicado $C"

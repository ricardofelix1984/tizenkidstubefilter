#!/usr/bin/env bash
# Publica a main no GitHub público (de onde o TizenBrew carrega o módulo pelo jsDelivr).
#
# Privacidade: o GitHub recebe só uma FOTO da árvore atual, em um commit novo cujo pai é
# o último commit publicado. O histórico do GitLab (com e-mail pessoal e notas antigas)
# não vai junto. O autor é o endereço noreply do GitHub.
# O token vem do .secrets.env (GITHUB_USER, GITHUB_MIRROR_TOKEN) e vai só no cabeçalho
# destas chamadas: não fica gravado no .git/config.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
set -a; . ./.secrets.env; set +a
GITHUB_REPO="${GITHUB_REPO:-tizenkidstubefilter}"
REMOTE="https://github.com/$GITHUB_USER/$GITHUB_REPO.git"
AUTH=$(printf 'x-access-token:%s' "$GITHUB_MIRROR_TOKEN" | base64 -w0)
gitgh() { git -c "http.https://github.com/.extraHeader=Authorization: Basic $AUTH" "$@"; }

# Bloqueia a publicação se algo pessoal reaparecer na árvore.
if git grep -qIiE "gabriel|milena|575791944|jobs\.ricardo|ytmoderator" main -- . ':!scripts/publicar-github.sh'; then
  echo "✗ dados pessoais na árvore da main; publicação cancelada" >&2
  git grep -nIiE "gabriel|milena|575791944|jobs\.ricardo|ytmoderator" main -- . ':!scripts/publicar-github.sh' >&2
  exit 1
fi

SRC=$(git rev-parse --short main)
# Monta a foto num repositório temporário e limpo, sem o histórico do GitLab.
# O repositório do GitHub foi criado em SHA-256 (hash de 64 caracteres) e este em SHA-1:
# por isso o push direto falhava com "does not support this repository's hash algorithm".
REMOTE_HEAD=$(gitgh ls-remote "$REMOTE" refs/heads/main | cut -f1)
if [ ${#REMOTE_HEAD} -eq 64 ]; then FORMAT=sha256; else FORMAT=sha1; fi
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
git archive main | tar -x -C "$TMP"
# Os workflows de CI do TizenTube original não servem ao espelho (e o token não tem o escopo "workflow").
rm -rf "$TMP/.github"
cd "$TMP"
git init -q -b main --object-format="$FORMAT"
export GIT_AUTHOR_NAME="$GITHUB_USER" GIT_AUTHOR_EMAIL="$GITHUB_USER@users.noreply.github.com"
export GIT_COMMITTER_NAME="$GITHUB_USER" GIT_COMMITTER_EMAIL="$GITHUB_USER@users.noreply.github.com"
if [ -n "$REMOTE_HEAD" ]; then
  gitgh fetch -q "$REMOTE" main
  git reset -q --soft FETCH_HEAD   # o commit anterior publicado vira o pai
fi
git add -A
if git rev-parse -q --verify HEAD >/dev/null && git diff --cached --quiet; then
  echo "nada novo para publicar"
else
  git commit -qm "Publicação $(date +%F) (fonte $SRC)"
  gitgh push -q "$REMOTE" main:main
fi
# Tag com a versão do package.json: com tags, o jsDelivr (gh/usuario/repo sem versão, como o TizenBrew usa)
# serve a tag semver mais alta; só pelo branch ele pode ficar horas preso num commit antigo.
VERSION=$(sed -n 's/^ *"version": *"\([0-9.]*\)".*/\1/p' package.json | head -1)
if [ -n "$VERSION" ] && ! gitgh ls-remote --exit-code --tags "$REMOTE" "refs/tags/v$VERSION" >/dev/null 2>&1; then
  gitgh push -q "$REMOTE" "HEAD:refs/tags/v$VERSION"
  echo "tag v$VERSION criada"
elif [ -n "$VERSION" ]; then
  echo "tag v$VERSION já existe (suba a versão no package.json para a TV pegar a mudança)"
fi
cd - >/dev/null

# Limpa o cache do jsDelivr para a TV pegar a versão nova logo.
for f in package.json dist/userScript.js dist/service.js; do
  for ref in "" "@latest" "@main"; do
    curl -4s -m20 -o /dev/null "https://purge.jsdelivr.net/gh/$GITHUB_USER/$GITHUB_REPO$ref/$f" || true
  done
done
echo "✓ publicado $SRC ($FORMAT) em https://github.com/$GITHUB_USER/$GITHUB_REPO (jsDelivr purgado)"

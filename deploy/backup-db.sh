#!/usr/bin/env bash
set -euo pipefail
umask 077

project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
compose=(docker compose --env-file "$project_dir/backend/.env" -f "$project_dir/docker-compose.yml")
backup_dir="$project_dir/backups"
timestamp=$(date -u +%Y%m%dT%H%M%SZ)

mkdir -p -- "$backup_dir"
if [[ -L "$backup_dir" || ! -O "$backup_dir" ]]; then
    printf 'Каталог резервных копий должен принадлежать текущему пользователю: %s\n' "$backup_dir" >&2
    exit 1
fi
chmod 700 -- "$backup_dir"

temporary=$(mktemp "$backup_dir/.maison-db-$timestamp-XXXXXXXX")
trap 'rm -f -- "$temporary"' EXIT
archive="$backup_dir/${temporary##*/.}.dump"

printf '[%s] Создание резервной копии PostgreSQL\n' "$timestamp"
if ! "${compose[@]}" exec -T db sh -eu -c '
    export PGPASSWORD="$POSTGRES_PASSWORD" PGCONNECT_TIMEOUT=5
    exec pg_dump --no-password --host=127.0.0.1 --username="$POSTGRES_USER" \
        --dbname="$POSTGRES_DB" --format=custom
' </dev/null >"$temporary" ||
    [[ ! -s "$temporary" ]] ||
    ! "${compose[@]}" exec -T db pg_restore --format=custom --file=/dev/null <"$temporary"; then
    printf 'Резервная копия не прошла проверку. Ротация пропущена.\n' >&2
    exit 1
fi

# Publish the completed file atomically, without replacing an existing backup.
ln -T -- "$temporary" "$archive"
printf '[%s] Готово: %s (%s байт)\n' "$(date -u +%Y%m%dT%H%M%SZ)" "$archive" "$(stat -c %s -- "$archive")"

find "$backup_dir" -maxdepth 1 -type f -regextype posix-extended \
    -regex '.*/maison-db-[0-9]{8}T[0-9]{6}Z-[A-Za-z0-9]{8}\.dump' -mtime +6 -delete -print

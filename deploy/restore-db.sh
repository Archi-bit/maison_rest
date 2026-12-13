#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
    printf 'Использование: %s ПУТЬ_К_РЕЗЕРВНОЙ_КОПИИ\n' "$0" >&2
    exit 2
fi
archive=$1
if [[ ! -f "$archive" || ! -r "$archive" ]]; then
    printf 'Файл резервной копии отсутствует или недоступен: %s\n' "$archive" >&2
    exit 1
fi

project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
compose=(docker compose --env-file "$project_dir/backend/.env" -f "$project_dir/docker-compose.yml")
test_db="maison_restore_$(date -u +%Y%m%d_%H%M%S)_$$"

if ! "${compose[@]}" exec -T db sh -eu -c '
    exec pg_isready --host=127.0.0.1 --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"
' </dev/null; then
    printf 'PostgreSQL недоступен.\n' >&2
    exit 1
fi
if ! "${compose[@]}" exec -T db pg_restore --format=custom --list <"$archive" >/dev/null; then
    printf 'Не удалось прочитать оглавление архива PostgreSQL custom.\n' >&2
    exit 1
fi

"${compose[@]}" exec -T db sh -eu -c '
    test_db=$1
    if [ "$test_db" = "$POSTGRES_DB" ]; then
        printf "Имя тестовой базы совпало с именем действующей базы.\n" >&2
        exit 1
    fi

    export PGHOST=127.0.0.1 PGUSER="$POSTGRES_USER" PGPASSWORD="$POSTGRES_PASSWORD" PGCONNECT_TIMEOUT=5
    createdb --no-password --maintenance-db="$POSTGRES_DB" --template=template0 -- "$test_db"
    if ! pg_restore --no-password --format=custom --single-transaction --dbname="$test_db"; then
        printf "Восстановление прервано. Созданная тестовая база: %s\n" "$test_db" >&2
        exit 1
    fi
' sh "$test_db" <"$archive"

printf 'Резервная копия восстановлена в тестовую базу %s\n' "$test_db"

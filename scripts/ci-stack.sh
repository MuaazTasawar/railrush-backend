#!/usr/bin/env bash
# Builds the image and runs the real stack once: migrations, a full purchase through nginx, a backup and its restore.
# Everything is throwaway: its own Compose project, random secrets, and all volumes removed at the end.
# Usage:  ./scripts/ci-stack.sh      (Linux, needs Docker Compose and python3)
set -euo pipefail
cd "$(dirname "$0")/.."

work="$(mktemp -d)"
env_file="$work/stack.env"
port="${CI_STACK_PORT:-18090}"
hex() { python3 -c 'import secrets; print(secrets.token_hex(32))'; }
{
    echo "POSTGRES_USER=railrush"
    echo "POSTGRES_DB=railrush"
    for name in POSTGRES_PASSWORD POSTGRES_APP_PASSWORD REDIS_PASSWORD DJANGO_SECRET_KEY PAYMENT_WEBHOOK_SECRET; do
        echo "$name=$(hex)"
    done
    echo "RAILRUSH_IMAGE=${CI_STACK_IMAGE:-railrush-ci}"
    echo "NGINX_HOST_PORT=$port"
    echo "BACKUP_DIR=$work/backups"
} > "$env_file"
mkdir "$work/backups"

compose() { docker compose -p railrush-ci-stack --env-file "$env_file" -f docker-compose.yml "$@"; }
finish() {
    code=$?
    if [ "$code" -ne 0 ]; then
        compose ps -a || true
        compose logs --no-color --tail 60 || true
    fi
    compose --profile backup down --volumes --remove-orphans > /dev/null 2>&1 || true
    # The backup container writes as root.
    docker run --rm -v "$work:/work" --entrypoint sh postgres:16-alpine -c 'rm -rf /work/backups' || true
    rm -rf "$work"
    exit "$code"
}
trap finish EXIT

compose build web
compose up -d
for service in web worker beat nginx; do
    for _ in $(seq 60); do
        state="$(docker inspect -f '{{.State.Health.Status}}' "$(compose ps -q "$service")")"
        [ "$state" = healthy ] && break
        sleep 3
    done
    echo "$service: $state"
    [ "$state" = healthy ]
done

compose exec -T web python manage.py check --deploy --fail-level ERROR
compose exec -T web python manage.py seed_demo --days 5
python3 scripts/stack_smoke.py "http://127.0.0.1:$port" --env-file "$env_file"
compose --profile backup run --rm backup
compose --profile backup run --rm restore-check
echo "Stack check passed."

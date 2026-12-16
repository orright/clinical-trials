#!/usr/bin/env bash
set -Eeuo pipefail

# ==============================================================================
# CRA-ssistant 生产幂等发布脚本
#
# 用法：
#   ./infra/deploy.sh
#
# 可选环境变量：
#   DEPLOY_BRANCH=main            拉取的目标分支（默认 main）
#   SKIP_GIT_PULL=0               设为 1 时跳过 git pull（适用于手工检出特定 tag/commit 回滚）
#   SKIP_MIGRATE=0                设为 1 时跳过 alembic upgrade head
#   HEALTH_TIMEOUT_SECONDS=120    健康检查等待超时秒数（默认 120）
#   ENV_FILE=...                  生产 env 文件路径（默认 <repo>/infra/.env.prod）
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
COMPOSE_FILE="${APP_DIR}/infra/docker-compose.prod.yml"
ENV_FILE="${ENV_FILE:-${APP_DIR}/infra/.env.prod}"

DEPLOY_BRANCH="${DEPLOY_BRANCH:-main}"
SKIP_GIT_PULL="${SKIP_GIT_PULL:-0}"
SKIP_MIGRATE="${SKIP_MIGRATE:-0}"
HEALTH_TIMEOUT_SECONDS="${HEALTH_TIMEOUT_SECONDS:-120}"

log() {
  printf '[%s] [deploy] %s\n' "$(date -u +'%Y-%m-%dT%H:%M:%SZ')" "$*"
}

fail() {
  printf '[%s] [deploy] ERROR: %s\n' "$(date -u +'%Y-%m-%dT%H:%M:%SZ')" "$*" >&2
  exit 1
}

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || fail "Missing required command: $1"
}

read_env_value() {
  local key="$1"
  local line
  line="$(grep -E "^[[:space:]]*${key}=" "${ENV_FILE}" | tail -n 1 || true)"
  line="${line#*=}"
  line="${line%\"}"
  line="${line#\"}"
  line="${line%\'}"
  line="${line#\'}"
  printf '%s' "${line}"
}

validate_env_file() {
  [[ -f "${ENV_FILE}" ]] || fail "Env file not found: ${ENV_FILE}. Copy infra/.env.prod.example first."

  local required_keys=("DATABASE_URL" "JWT_SECRET_KEY" "PII_ENCRYPTION_KEY")
  local key val
  for key in "${required_keys[@]}"; do
    val="$(read_env_value "${key}")"
    if [[ -z "${val}" || "${val}" == REPLACE_WITH_* || "${val}" == dev-only* ]]; then
      fail "Required production variable ${key} is unset or still using a placeholder in ${ENV_FILE}"
    fi
  done

  local storage_provider
  storage_provider="$(read_env_value "STORAGE_PROVIDER")"
  if [[ -z "${storage_provider}" || "${storage_provider}" == "cos" ]]; then
    for key in COS_BUCKET COS_SECRET_ID COS_SECRET_KEY; do
      val="$(read_env_value "${key}")"
      if [[ -z "${val}" || "${val}" == REPLACE_WITH_* ]]; then
        fail "Required Tencent COS variable ${key} is unset or using a placeholder in ${ENV_FILE}"
      fi
    done
  fi
}

wait_http_ok() {
  local name="$1"
  local url="$2"
  local deadline=$((SECONDS + HEALTH_TIMEOUT_SECONDS))

  log "Waiting for ${name} (${url})..."
  while (( SECONDS < deadline )); do
    if curl -fsS --max-time 5 "${url}" >/dev/null 2>&1; then
      log "${name} is healthy."
      return 0
    fi
    sleep 2
  done
  return 1
}

print_diagnostics() {
  log "Deployment health check failed; dumping container status and recent logs..."
  docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" ps || true
  docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" logs --tail=60 backend worker frontend caddy || true
}

main() {
  require_cmd docker
  require_cmd curl
  docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 plugin is required"

  cd "${APP_DIR}"
  validate_env_file

  local prev_sha="unknown"
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    prev_sha="$(git rev-parse --short HEAD)"
  fi

  if [[ "${SKIP_GIT_PULL}" != "1" ]]; then
    require_cmd git
    log "Updating repository from origin/${DEPLOY_BRANCH} (previous HEAD: ${prev_sha})..."
    git fetch --prune origin
    git checkout "${DEPLOY_BRANCH}"
    git pull --ff-only origin "${DEPLOY_BRANCH}"
  else
    log "SKIP_GIT_PULL=1; deploying current working tree (HEAD: ${prev_sha})."
  fi

  local deploy_sha="latest"
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    deploy_sha="$(git rev-parse --short HEAD)"
  fi
  export IMAGE_TAG="${deploy_sha}"
  log "Deploying revision: ${IMAGE_TAG}"

  local compose_cmd=(docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}")

  log "Building production container images (backend, worker, frontend)..."
  "${compose_cmd[@]}" build --pull backend worker frontend

  log "Ensuring internal Redis service is running..."
  "${compose_cmd[@]}" up -d redis

  if [[ "${SKIP_MIGRATE}" != "1" ]]; then
    log "Running Alembic database migrations against Neon Postgres..."
    "${compose_cmd[@]}" run --rm --no-deps backend alembic upgrade head
  else
    log "SKIP_MIGRATE=1; skipping Alembic migrations."
  fi

  log "Rolling update for backend, worker, frontend, and caddy..."
  "${compose_cmd[@]}" up -d --remove-orphans backend worker frontend caddy

  local backend_port frontend_port
  backend_port="$(read_env_value "BACKEND_LOCAL_PORT")"
  backend_port="${backend_port:-8000}"
  frontend_port="$(read_env_value "FRONTEND_LOCAL_PORT")"
  frontend_port="${frontend_port:-3000}"

  if ! wait_http_ok "backend /api/v1/health" "http://127.0.0.1:${backend_port}/api/v1/health"; then
    print_diagnostics
    fail "Backend liveness check timed out after ${HEALTH_TIMEOUT_SECONDS}s"
  fi

  if ! wait_http_ok "backend /api/v1/ready (Neon Postgres + Redis)" "http://127.0.0.1:${backend_port}/api/v1/ready"; then
    print_diagnostics
    fail "Backend readiness check failed (check Neon DATABASE_URL and Redis connectivity)"
  fi

  if ! wait_http_ok "frontend /login" "http://127.0.0.1:${frontend_port}/login"; then
    print_diagnostics
    fail "Frontend health check timed out after ${HEALTH_TIMEOUT_SECONDS}s"
  fi

  log "Verifying running containers..."
  "${compose_cmd[@]}" ps

  # Clean up old dangling images (older than 7 days) while keeping recent rollback layers
  docker image prune -f --filter "until=168h" >/dev/null 2>&1 || true

  log "Deployment of revision ${IMAGE_TAG} succeeded! (previous: ${prev_sha})"
}

main "$@"

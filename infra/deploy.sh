#!/usr/bin/env bash
set -Eeuo pipefail

# ==============================================================================
# CRA-ssistant 生产幂等发布脚本（含迁移前 Neon 快照钩子与失败自动回滚）
#
# 用法：
#   ./infra/deploy.sh
#
# 可选环境变量：
#   DEPLOY_BRANCH=main            拉取的目标分支（默认 main）
#   SKIP_GIT_PULL=0               设为 1 时跳过 git pull（适用于手工检出特定 tag/commit）
#   SKIP_MIGRATE=0                设为 1 时跳过 alembic upgrade head
#   SKIP_NEON_SNAPSHOT=0          设为 1 时跳过迁移前 Neon 分支/快照钩子
#   NEON_SNAPSHOT_ENABLED=1       设为 0/false 时关闭迁移前 Neon 快照（无凭据时也会自动跳过并提示）
#   SKIP_HEALTHCHECK=0            设为 1 时跳过发布后 /ready 验收（仅紧急排障使用）
#   SKIP_ROLLBACK=0               设为 1 时健康检查失败不自动回滚上一镜像标签
#   HEALTH_TIMEOUT_SECONDS=120    健康检查等待超时秒数（默认 120）
#   ENV_FILE=...                  生产 env 文件路径（默认 <repo>/infra/.env.prod）
#   LAST_GOOD_TAG_FILE=...        上一健康镜像标签记录文件（默认 <repo>/infra/.last_good_image_tag）
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
COMPOSE_FILE="${APP_DIR}/infra/docker-compose.prod.yml"
ENV_FILE="${ENV_FILE:-${APP_DIR}/infra/.env.prod}"
LAST_GOOD_TAG_FILE="${LAST_GOOD_TAG_FILE:-${APP_DIR}/infra/.last_good_image_tag}"

DEPLOY_BRANCH="${DEPLOY_BRANCH:-main}"
SKIP_GIT_PULL="${SKIP_GIT_PULL:-0}"
SKIP_MIGRATE="${SKIP_MIGRATE:-0}"
SKIP_NEON_SNAPSHOT="${SKIP_NEON_SNAPSHOT:-0}"
SKIP_HEALTHCHECK="${SKIP_HEALTHCHECK:-0}"
SKIP_ROLLBACK="${SKIP_ROLLBACK:-0}"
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

resolve_setting() {
  local key="$1"
  local default_val="${2:-}"
  local val="${!key:-}"
  if [[ -z "${val}" && -f "${ENV_FILE}" ]]; then
    val="$(read_env_value "${key}")"
  fi
  if [[ -z "${val}" ]]; then
    val="${default_val}"
  fi
  printf '%s' "${val}"
}

is_placeholder_value() {
  local val="$1"
  [[ -z "${val}" || "${val}" == *REPLACE_WITH_* || "${val}" == *dev-only* ]]
}

validate_env_file() {
  [[ -f "${ENV_FILE}" ]] || fail "Env file not found: ${ENV_FILE}. Copy infra/.env.prod.example first."

  local required_keys=("DATABASE_URL" "JWT_SECRET_KEY")
  local key val
  for key in "${required_keys[@]}"; do
    val="$(read_env_value "${key}")"
    if is_placeholder_value "${val}"; then
      fail "Required production variable ${key} is unset or still using a placeholder in ${ENV_FILE}"
    fi
  done

  local pii_keys pii_single
  pii_keys="$(read_env_value "PII_ENCRYPTION_KEYS")"
  pii_single="$(read_env_value "PII_ENCRYPTION_KEY")"
  if is_placeholder_value "${pii_keys}" && is_placeholder_value "${pii_single}"; then
    fail "Either PII_ENCRYPTION_KEYS or PII_ENCRYPTION_KEY must be configured with a non-placeholder value in ${ENV_FILE}"
  fi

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

detect_previous_image_tag() {
  local tag=""
  # Prefer persisted LAST_GOOD_TAG_FILE so a failed container left running under SKIP_ROLLBACK=1
  # is never mistaken for a known-good rollback target.
  if [[ -f "${LAST_GOOD_TAG_FILE}" ]]; then
    tag="$(tr -d '[:space:]' < "${LAST_GOOD_TAG_FILE}")"
  fi
  if [[ -n "${tag}" ]]; then
    printf '%s' "${tag}"
    return 0
  fi

  local container_id health_status image_ref
  container_id="$(docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" ps -q backend 2>/dev/null | head -n 1 || true)"
  if [[ -n "${container_id}" ]]; then
    health_status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "${container_id}" 2>/dev/null || true)"
    if [[ "${health_status}" != "unhealthy" ]]; then
      image_ref="$(docker inspect --format '{{.Config.Image}}' "${container_id}" 2>/dev/null || true)"
      if [[ "${image_ref}" == *:* ]]; then
        tag="${image_ref##*:}"
      fi
    fi
  fi
  printf '%s' "${tag}"
}

create_neon_pre_migrate_snapshot() {
  local deploy_sha="$1"

  if [[ "${SKIP_NEON_SNAPSHOT}" == "1" ]]; then
    log "SKIP_NEON_SNAPSHOT=1; skipping pre-migration Neon branch snapshot."
    return 0
  fi

  local enabled
  enabled="$(resolve_setting "NEON_SNAPSHOT_ENABLED" "1")"
  if [[ "${enabled}" == "0" || "${enabled}" == "false" || "${enabled}" == "FALSE" ]]; then
    log "NEON_SNAPSHOT_ENABLED=${enabled}; skipping pre-migration Neon branch snapshot."
    return 0
  fi

  local api_key project_id parent_branch_id api_base
  api_key="$(resolve_setting "NEON_API_KEY" "")"
  project_id="$(resolve_setting "NEON_PROJECT_ID" "")"
  parent_branch_id="$(resolve_setting "NEON_PARENT_BRANCH_ID" "")"
  api_base="$(resolve_setting "NEON_API_BASE_URL" "https://console.neon.tech/api/v2")"

  if is_placeholder_value "${api_key}" || is_placeholder_value "${project_id}"; then
    log "Notice: NEON_API_KEY or NEON_PROJECT_ID not configured; skipping pre-migration Neon branch snapshot."
    return 0
  fi

  local branch_name payload resp_file http_code
  branch_name="pre-migrate-${deploy_sha}-$(date -u +'%Y%m%d%H%M%S')"
  if [[ -n "${parent_branch_id}" ]]; then
    payload="$(printf '{"branch":{"name":"%s","parent_id":"%s"},"endpoints":[]}' "${branch_name}" "${parent_branch_id}")"
  else
    payload="$(printf '{"branch":{"name":"%s"},"endpoints":[]}' "${branch_name}")"
  fi

  log "Creating pre-migration Neon backup branch '${branch_name}' in project '${project_id}'..."
  resp_file="$(mktemp)"
  http_code="$(
    printf 'header = "Authorization: Bearer %s"\n' "${api_key}" | \
      curl -sS -K - -o "${resp_file}" -w '%{http_code}' \
        --max-time 20 \
        -X POST "${api_base%/}/projects/${project_id}/branches" \
        -H "Content-Type: application/json" \
        -d "${payload}" || true
  )"
  http_code="${http_code:-000}"

  if [[ "${http_code}" =~ ^2[0-9][0-9]$ ]]; then
    log "Pre-migration Neon backup branch '${branch_name}' created successfully (HTTP ${http_code})."
    rm -f "${resp_file}"
    return 0
  fi

  rm -f "${resp_file}"
  fail "Failed to create pre-migration Neon backup branch (HTTP ${http_code}). Set SKIP_NEON_SNAPSHOT=1 to bypass."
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
  local backend_port="$1"
  log "Deployment readiness check failed; dumping /api/v1/ready response, container status, and recent logs..."
  curl -sS --max-time 5 "http://127.0.0.1:${backend_port}/api/v1/ready" || true
  printf '\n'
  docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" ps || true
  docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" logs --tail=60 backend worker frontend caddy || true
}

verify_deployment_ready() {
  local backend_port="$1"
  local frontend_port="$2"

  if ! wait_http_ok \
    "backend /api/v1/ready (Postgres + Redis + Storage + Worker + Queue)" \
    "http://127.0.0.1:${backend_port}/api/v1/ready"; then
    return 1
  fi

  if ! wait_http_ok "frontend /login" "http://127.0.0.1:${frontend_port}/login"; then
    return 1
  fi

  return 0
}

rollback_to_previous_tag() {
  local prev_tag="$1"
  local failed_tag="$2"
  local backend_port="$3"
  local frontend_port="$4"

  if [[ "${SKIP_ROLLBACK}" == "1" ]]; then
    log "SKIP_ROLLBACK=1; skipping automatic rollback after failed deployment of ${failed_tag}."
    return 1
  fi

  if [[ -z "${prev_tag}" || "${prev_tag}" == "${failed_tag}" ]]; then
    log "No distinct previous image tag available for automatic rollback (previous='${prev_tag}', failed='${failed_tag}')."
    return 1
  fi

  local img missing_imgs=()
  for img in \
    "cra-ssistant-backend:${prev_tag}" \
    "cra-ssistant-worker:${prev_tag}" \
    "cra-ssistant-frontend:${prev_tag}"; do
    if ! docker image inspect "${img}" >/dev/null 2>&1; then
      missing_imgs+=("${img}")
    fi
  done
  if (( ${#missing_imgs[@]} > 0 )); then
    log "Previous local images missing (${missing_imgs[*]}); cannot auto-rollback."
    return 1
  fi

  log "Initiating automatic rollback from '${failed_tag}' to previous image tag '${prev_tag}'..."
  if ! IMAGE_TAG="${prev_tag}" docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" \
    up -d --no-build --remove-orphans backend worker frontend caddy; then
    log "WARNING: docker compose up -d failed while rolling back to '${prev_tag}'."
    return 1
  fi

  if verify_deployment_ready "${backend_port}" "${frontend_port}"; then
    log "Rollback to '${prev_tag}' succeeded and passed /api/v1/ready. Note: DB migrations (if applied) were not auto-downgraded."
    return 0
  fi

  log "WARNING: Rollback to '${prev_tag}' also failed readiness verification; manual intervention required."
  return 1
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

  local prev_image_tag
  prev_image_tag="$(detect_previous_image_tag)"
  if [[ -n "${prev_image_tag}" ]]; then
    log "Detected previous deployed image tag: ${prev_image_tag}"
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
    create_neon_pre_migrate_snapshot "${deploy_sha}"
    log "Running Alembic database migrations against Neon Postgres..."
    "${compose_cmd[@]}" run --rm --no-deps backend alembic upgrade head
  else
    log "SKIP_MIGRATE=1; skipping pre-migration snapshot and Alembic migrations."
  fi

  local backend_port frontend_port
  backend_port="$(read_env_value "BACKEND_LOCAL_PORT")"
  backend_port="${backend_port:-8000}"
  frontend_port="$(read_env_value "FRONTEND_LOCAL_PORT")"
  frontend_port="${frontend_port:-3000}"

  log "Rolling update for backend, worker, frontend, and caddy..."
  if ! "${compose_cmd[@]}" up -d --remove-orphans backend worker frontend caddy; then
    log "ERROR: docker compose up -d failed for revision ${IMAGE_TAG}."
    print_diagnostics "${backend_port}"
    rollback_to_previous_tag "${prev_image_tag}" "${IMAGE_TAG}" "${backend_port}" "${frontend_port}" || true
    fail "Deployment of revision ${IMAGE_TAG} failed during container rollout"
  fi

  if [[ "${SKIP_HEALTHCHECK}" != "1" ]]; then
    if ! verify_deployment_ready "${backend_port}" "${frontend_port}"; then
      print_diagnostics "${backend_port}"
      rollback_to_previous_tag "${prev_image_tag}" "${IMAGE_TAG}" "${backend_port}" "${frontend_port}" || true
      fail "Deployment of revision ${IMAGE_TAG} failed /api/v1/ready acceptance check"
    fi
  else
    log "SKIP_HEALTHCHECK=1; skipping post-deploy readiness verification."
  fi

  printf '%s\n' "${IMAGE_TAG}" > "${LAST_GOOD_TAG_FILE}"

  log "Verifying running containers..."
  "${compose_cmd[@]}" ps

  # Clean up old dangling images (older than 7 days) while keeping recent rollback layers
  docker image prune -f --filter "until=168h" >/dev/null 2>&1 || true

  log "Deployment of revision ${IMAGE_TAG} succeeded! (previous: ${prev_image_tag:-${prev_sha}})"
}

main "$@"

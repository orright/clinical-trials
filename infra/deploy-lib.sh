#!/usr/bin/env bash
# Shared helper library sourced by infra/deploy.sh (env/sudo/docker wrappers, validation, Neon snapshot, readiness & rollback).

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

to_abs_path() {
  local raw="$1"
  if [[ "${raw}" == /* ]]; then
    printf '%s' "${raw}"
    return 0
  fi
  if [[ -e "${CALLER_PWD}/${raw}" ]]; then
    printf '%s/%s' "${CALLER_PWD}" "${raw#./}"
  else
    printf '%s/%s' "${APP_DIR}" "${raw#./}"
  fi
}

env_file_exists() {
  local path="$1"
  [[ -f "${path}" ]] || (command -v sudo >/dev/null 2>&1 && sudo -n test -f "${path}" 2>/dev/null)
}

resolve_env_file() {
  if [[ -n "${ENV_FILE}" ]]; then
    ENV_FILE="$(to_abs_path "${ENV_FILE}")"
  elif env_file_exists "${APP_DIR}/.env"; then
    ENV_FILE="${APP_DIR}/.env"
  elif env_file_exists "${APP_DIR}/infra/.env.prod"; then
    ENV_FILE="${APP_DIR}/infra/.env.prod"
  else
    ENV_FILE="${APP_DIR}/.env"
  fi
  export ENV_FILE
}

detect_docker_access() {
  if [[ -r "${ENV_FILE}" ]] && docker info >/dev/null 2>&1; then
    USE_SUDO_DOCKER=0
    return 0
  fi
  if command -v sudo >/dev/null 2>&1 && sudo -n docker info >/dev/null 2>&1; then
    USE_SUDO_DOCKER=1
    log "Using passwordless sudo for docker/env access."
    return 0
  fi
  if docker info >/dev/null 2>&1; then
    USE_SUDO_DOCKER=0
    return 0
  fi
  fail "Cannot access Docker daemon (neither direct docker nor passwordless sudo docker succeeded)"
}

run_docker() {
  if [[ "${USE_SUDO_DOCKER}" == "1" ]]; then
    sudo -n env "ENV_FILE=${ENV_FILE}" "IMAGE_TAG=${IMAGE_TAG}" docker "$@"
  else
    ENV_FILE="${ENV_FILE}" IMAGE_TAG="${IMAGE_TAG}" docker "$@"
  fi
}

run_compose() {
  run_docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" "$@"
}

run_git() {
  if [[ -d "${APP_DIR}/.git" && ! -w "${APP_DIR}/.git" ]] && command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
    sudo -n git -c "safe.directory=${APP_DIR}" "$@"
  else
    git -c "safe.directory=${APP_DIR}" "$@"
  fi
}

safe_git_head_short() {
  local default_val="${1-unknown}"
  if ! command -v git >/dev/null 2>&1; then
    printf '%s' "${default_val}"
    return 0
  fi
  local sha=""
  sha="$(run_git rev-parse --short --verify HEAD 2>/dev/null || true)"
  if [[ -n "${sha}" ]]; then
    printf '%s' "${sha}"
  else
    printf '%s' "${default_val}"
  fi
}

read_env_value() {
  local key="$1"
  local line=""
  if [[ -r "${ENV_FILE}" ]]; then
    line="$(grep -E "^[[:space:]]*${key}=" "${ENV_FILE}" | tail -n 1 || true)"
  elif command -v sudo >/dev/null 2>&1 && sudo -n test -r "${ENV_FILE}" 2>/dev/null; then
    line="$(sudo -n grep -E "^[[:space:]]*${key}=" "${ENV_FILE}" | tail -n 1 || true)"
  else
    fail "Env file is not readable: ${ENV_FILE} (check permissions or sudo access)"
  fi
  line="${line#*=}"
  line="${line%$'\r'}"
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
  if [[ -z "${val}" ]] && env_file_exists "${ENV_FILE}"; then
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
  env_file_exists "${ENV_FILE}" || fail \
    "Env file not found: ${ENV_FILE} (checked ${APP_DIR}/.env and ${APP_DIR}/infra/.env.prod; copy infra/.env.prod.example first)."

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
  if [[ -n "${pii_keys}" ]]; then
    if is_placeholder_value "${pii_keys}"; then
      fail "PII_ENCRYPTION_KEYS contains a placeholder value in ${ENV_FILE}"
    fi
  elif is_placeholder_value "${pii_single}"; then
    fail "Either PII_ENCRYPTION_KEYS or PII_ENCRYPTION_KEY must be configured with a non-placeholder value in ${ENV_FILE}"
  fi

  local storage_provider
  storage_provider="$(read_env_value "STORAGE_PROVIDER")"
  if [[ -z "${storage_provider}" || "${storage_provider}" == "cos" ]]; then
    for key in COS_BUCKET COS_SECRET_ID COS_SECRET_KEY; do
      val="$(read_env_value "${key}")"
      if is_placeholder_value "${val}"; then
        fail "Required Tencent COS variable ${key} is unset or using a placeholder in ${ENV_FILE}"
      fi
    done
  fi

  if [[ "${SKIP_CLOUDFLARED}" != "1" ]]; then
    local tunnel_token
    tunnel_token="$(read_env_value "CLOUDFLARE_TUNNEL_TOKEN")"
    if is_placeholder_value "${tunnel_token}"; then
      fail "Required CLOUDFLARE_TUNNEL_TOKEN is unset or using a placeholder in ${ENV_FILE} (set SKIP_CLOUDFLARED=1 only for non-tunnel troubleshooting)"
    fi
  fi

  local api_base_url
  api_base_url="$(read_env_value "NEXT_PUBLIC_API_BASE_URL")"
  if [[ -n "${api_base_url}" && ( "${api_base_url}" == *localhost* || "${api_base_url}" == *127.0.0.1* ) ]]; then
    fail "NEXT_PUBLIC_API_BASE_URL must not point to localhost/127.0.0.1 in production (got '${api_base_url}', recommended '/api/v1')"
  fi
}

detect_previous_image_tag() {
  local tag=""
  # Prefer persisted LAST_GOOD_TAG_FILE so a failed container left running under SKIP_ROLLBACK=1
  # is never mistaken for a known-good rollback target.
  if [[ -r "${LAST_GOOD_TAG_FILE}" ]]; then
    tag="$(tr -d '[:space:]' < "${LAST_GOOD_TAG_FILE}")"
  elif command -v sudo >/dev/null 2>&1 && sudo -n test -r "${LAST_GOOD_TAG_FILE}" 2>/dev/null; then
    tag="$(sudo -n cat "${LAST_GOOD_TAG_FILE}" | tr -d '[:space:]')"
  fi
  if [[ -n "${tag}" ]]; then
    printf '%s' "${tag}"
    return 0
  fi

  local container_id health_status image_ref
  container_id="$(run_compose ps -q api 2>/dev/null | head -n 1 || true)"
  if [[ -n "${container_id}" ]]; then
    health_status="$(run_docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "${container_id}" 2>/dev/null || true)"
    if [[ "${health_status}" != "unhealthy" ]]; then
      image_ref="$(run_docker inspect --format '{{.Config.Image}}' "${container_id}" 2>/dev/null || true)"
      if [[ "${image_ref}" == *:* ]]; then
        tag="${image_ref##*:}"
      elif [[ -n "${image_ref}" ]]; then
        tag="latest"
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

verify_cloudflared_running() {
  if [[ "${SKIP_CLOUDFLARED}" == "1" ]]; then
    return 0
  fi

  local deadline=$((SECONDS + HEALTH_TIMEOUT_SECONDS))
  log "Verifying cloudflared tunnel container is running..."
  while (( SECONDS < deadline )); do
    local cid state
    cid="$(run_compose ps -q cloudflared 2>/dev/null | head -n 1 || true)"
    if [[ -n "${cid}" ]]; then
      state="$(run_docker inspect --format '{{.State.Running}}|{{.State.Restarting}}' "${cid}" 2>/dev/null || true)"
      if [[ "${state}" == "true|false" ]]; then
        log "cloudflared tunnel container is running."
        return 0
      fi
    fi
    sleep 2
  done
  log "cloudflared tunnel container failed to stay running."
  return 1
}

print_diagnostics() {
  local backend_port="$1"
  local services=(api worker web nginx)
  if [[ "${SKIP_CLOUDFLARED}" != "1" ]]; then
    services+=(cloudflared)
  fi

  log "Deployment readiness check failed; dumping /api/v1/ready response, container status, and recent logs..."
  curl -sS --max-time 5 "http://127.0.0.1:${backend_port}/api/v1/ready" || true
  printf '\n'
  run_compose ps || true
  run_compose logs --tail=60 "${services[@]}" || true
}

verify_deployment_ready() {
  local backend_port="$1"
  local frontend_port="$2"
  local nginx_host="$3"
  local http_port="$4"

  if ! wait_http_ok \
    "api /api/v1/ready (Postgres + Redis + Storage + Worker + Queue)" \
    "http://127.0.0.1:${backend_port}/api/v1/ready"; then
    return 1
  fi

  if ! wait_http_ok "web /login" "http://127.0.0.1:${frontend_port}/login"; then
    return 1
  fi

  if ! wait_http_ok "nginx -> api /api/v1/health" "http://${nginx_host}:${http_port}/api/v1/health"; then
    return 1
  fi

  if ! wait_http_ok "nginx -> web /login" "http://${nginx_host}:${http_port}/login"; then
    return 1
  fi

  if ! verify_cloudflared_running; then
    return 1
  fi

  return 0
}

write_last_good_tag() {
  local tag="$1"
  local target_dir
  target_dir="$(dirname "${LAST_GOOD_TAG_FILE}")"
  if [[ -w "${LAST_GOOD_TAG_FILE}" ]] || [[ ! -e "${LAST_GOOD_TAG_FILE}" && -w "${target_dir}" ]]; then
    printf '%s\n' "${tag}" > "${LAST_GOOD_TAG_FILE}"
  elif command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
    printf '%s\n' "${tag}" | sudo -n tee "${LAST_GOOD_TAG_FILE}" >/dev/null
  else
    fail "Cannot write LAST_GOOD_TAG_FILE: ${LAST_GOOD_TAG_FILE}"
  fi
}

rollback_to_previous_tag() {
  local prev_tag="$1"
  local failed_tag="$2"
  local backend_port="$3"
  local frontend_port="$4"
  local nginx_host="$5"
  local http_port="$6"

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
    "cra-ssistant-api:${prev_tag}" \
    "cra-ssistant-worker:${prev_tag}" \
    "cra-ssistant-web:${prev_tag}"; do
    if ! run_docker image inspect "${img}" >/dev/null 2>&1; then
      missing_imgs+=("${img}")
    fi
  done
  if (( ${#missing_imgs[@]} > 0 )); then
    log "Previous local images missing (${missing_imgs[*]}); cannot auto-rollback."
    return 1
  fi

  local rollback_services=(api worker web nginx)
  if [[ "${SKIP_CLOUDFLARED}" != "1" ]]; then
    rollback_services+=(cloudflared)
  fi

  log "Initiating automatic rollback from '${failed_tag}' to previous image tag '${prev_tag}'..."
  local saved_tag="${IMAGE_TAG}"
  IMAGE_TAG="${prev_tag}"
  if ! run_compose up -d --no-build "${rollback_services[@]}"; then
    IMAGE_TAG="${saved_tag}"
    log "WARNING: docker compose up -d failed while rolling back to '${prev_tag}'."
    return 1
  fi
  run_compose exec -T nginx nginx -s reload >/dev/null 2>&1 || true
  IMAGE_TAG="${saved_tag}"

  if verify_deployment_ready "${backend_port}" "${frontend_port}" "${nginx_host}" "${http_port}"; then
    log "Rollback to '${prev_tag}' succeeded and passed /api/v1/ready. Note: DB migrations (if applied) were not auto-downgraded."
    return 0
  fi

  log "WARNING: Rollback to '${prev_tag}' also failed readiness verification; manual intervention required."
  return 1
}

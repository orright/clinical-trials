#!/usr/bin/env bash
set -Eeuo pipefail

# ==============================================================================
# CRA-ssistant 生产幂等发布脚本（对齐现网 nginx + cloudflared + /opt/cra-ssistant/.env）
# 含迁移前 Neon 快照钩子、/api/v1/ready 全链路探活与失败自动回滚
#
# 用法：
#   ./infra/deploy.sh [--env-file /opt/cra-ssistant/.env] [--branch main] [--skip-migrate]
#
# 可选环境变量：
#   ENV_FILE=...                  生产 env 文件路径（默认优先 <repo>/.env，回退 <repo>/infra/.env.prod）
#   COMPOSE_FILE=...              生产 compose 文件路径（默认 <repo>/infra/docker-compose.prod.yml）
#   DEPLOY_BRANCH=main            拉取的目标分支（默认 main）
#   DEPLOY_SHA=...                发布版本 SHA/标签（CI 通过 SSH 同步代码且目标目录非 Git 仓库时传入，优先用作 IMAGE_TAG）
#   SKIP_GIT_PULL=0               设为 1 时跳过 git pull（适用于 CI 同步代码或手工检出特定 tag/commit）
#   SKIP_MIGRATE=0                设为 1 时跳过 alembic upgrade head
#   SKIP_NEON_SNAPSHOT=0          设为 1 时跳过迁移前 Neon 分支/快照钩子
#   NEON_SNAPSHOT_ENABLED=1       设为 0/false 时关闭迁移前 Neon 快照（无凭据时也会自动跳过并提示）
#   SKIP_HEALTHCHECK=0            设为 1 时跳过发布后 /ready 验收（仅紧急排障使用）
#   SKIP_ROLLBACK=0               设为 1 时健康检查失败不自动回滚上一镜像标签
#   SKIP_CLOUDFLARED=0            设为 1 时跳过 cloudflared 启动与校验（仅无隧道预发排障使用）
#   REMOVE_ORPHANS=0              设为 1 时在 docker compose up 附加 --remove-orphans（默认 0 以免误删旧容器）
#   HEALTH_TIMEOUT_SECONDS=120    健康检查等待超时秒数（默认 120）
#   LAST_GOOD_TAG_FILE=...        上一健康镜像标签记录文件（默认 <repo>/infra/.last_good_image_tag）
# ==============================================================================

CALLER_PWD="$(pwd)"
ORIG_ARGS=("$@")
SCRIPT_PATH="${BASH_SOURCE[0]}"
SCRIPT_DIR="$(cd "$(dirname "${SCRIPT_PATH}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
LIB_PATH="${SCRIPT_DIR}/deploy-lib.sh"

# shellcheck source=infra/deploy-lib.sh
source "${LIB_PATH}"

COMPOSE_FILE="${COMPOSE_FILE:-${APP_DIR}/infra/docker-compose.prod.yml}"
ENV_FILE="${ENV_FILE:-}"
LAST_GOOD_TAG_FILE="${LAST_GOOD_TAG_FILE:-${APP_DIR}/infra/.last_good_image_tag}"

DEPLOY_BRANCH="${DEPLOY_BRANCH:-main}"
DEPLOY_SHA="${DEPLOY_SHA:-}"
SKIP_GIT_PULL="${SKIP_GIT_PULL:-0}"
SKIP_MIGRATE="${SKIP_MIGRATE:-0}"
SKIP_NEON_SNAPSHOT="${SKIP_NEON_SNAPSHOT:-0}"
SKIP_HEALTHCHECK="${SKIP_HEALTHCHECK:-0}"
SKIP_ROLLBACK="${SKIP_ROLLBACK:-0}"
SKIP_CLOUDFLARED="${SKIP_CLOUDFLARED:-0}"
REMOVE_ORPHANS="${REMOVE_ORPHANS:-0}"
HEALTH_TIMEOUT_SECONDS="${HEALTH_TIMEOUT_SECONDS:-120}"
PREV_GIT_SHA="${PREV_GIT_SHA:-}"
DEPLOY_REEXECED="${DEPLOY_REEXECED:-0}"

USE_SUDO_DOCKER=0
IMAGE_TAG="${IMAGE_TAG:-latest}"

usage() {
  cat <<'EOF'
Usage: ./infra/deploy.sh [options]

Options:
  --env-file <path>      Path to production env file (default: <repo>/.env, fallback: <repo>/infra/.env.prod)
  --compose-file <path>  Path to Docker Compose file (default: <repo>/infra/docker-compose.prod.yml)
  --branch <name>        Git branch to deploy (default: main)
  --skip-git-pull        Skip git fetch/checkout/pull
  --skip-migrate         Skip pre-migration Neon snapshot and Alembic migrations
  --skip-healthcheck     Skip post-deploy readiness checks
  --skip-rollback        Disable automatic rollback on failed deploy
  -h, --help             Show this help message
EOF
}

parse_args() {
  while (( $# > 0 )); do
    case "$1" in
      --env-file)
        [[ $# -ge 2 ]] || fail "--env-file requires a path argument"
        ENV_FILE="$2"
        shift 2
        ;;
      --env-file=*)
        ENV_FILE="${1#*=}"
        shift
        ;;
      --compose-file)
        [[ $# -ge 2 ]] || fail "--compose-file requires a path argument"
        COMPOSE_FILE="$2"
        shift 2
        ;;
      --compose-file=*)
        COMPOSE_FILE="${1#*=}"
        shift
        ;;
      --branch)
        [[ $# -ge 2 ]] || fail "--branch requires a branch name"
        DEPLOY_BRANCH="$2"
        shift 2
        ;;
      --branch=*)
        DEPLOY_BRANCH="${1#*=}"
        shift
        ;;
      --skip-git-pull)
        SKIP_GIT_PULL=1
        shift
        ;;
      --skip-migrate)
        SKIP_MIGRATE=1
        shift
        ;;
      --skip-healthcheck)
        SKIP_HEALTHCHECK=1
        shift
        ;;
      --skip-rollback)
        SKIP_ROLLBACK=1
        shift
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        fail "Unknown argument: $1 (use --help for usage)"
        ;;
    esac
  done
}

scripts_checksum() {
  cksum "${SCRIPT_PATH}" "${LIB_PATH}" | awk '{print $1 ":" $2}' | tr '\n' ','
}

main() {
  parse_args "$@"
  require_cmd docker
  require_cmd curl

  COMPOSE_FILE="$(to_abs_path "${COMPOSE_FILE}")"
  cd "${APP_DIR}"

  local prev_sha="${PREV_GIT_SHA:-unknown}"
  if [[ "${prev_sha}" == "unknown" ]] && command -v git >/dev/null 2>&1 && run_git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    prev_sha="$(run_git rev-parse --short HEAD)"
  fi

  if [[ "${SKIP_GIT_PULL}" != "1" ]]; then
    require_cmd git
    local cksum_before="" cksum_after=""
    cksum_before="$(scripts_checksum)"
    log "Updating repository from origin/${DEPLOY_BRANCH} (previous HEAD: ${prev_sha})..."
    run_git fetch --prune origin
    run_git checkout "${DEPLOY_BRANCH}"
    run_git pull --ff-only origin "${DEPLOY_BRANCH}"
    cksum_after="$(scripts_checksum)"
    if [[ "${DEPLOY_REEXECED}" != "1" && "${cksum_before}" != "${cksum_after}" ]]; then
      log "Deploy scripts updated by git pull; re-executing updated script..."
      exec env \
        DEPLOY_REEXECED=1 \
        SKIP_GIT_PULL=1 \
        PREV_GIT_SHA="${prev_sha}" \
        ENV_FILE="${ENV_FILE}" \
        COMPOSE_FILE="${COMPOSE_FILE}" \
        LAST_GOOD_TAG_FILE="${LAST_GOOD_TAG_FILE}" \
        DEPLOY_BRANCH="${DEPLOY_BRANCH}" \
        DEPLOY_SHA="${DEPLOY_SHA}" \
        SKIP_MIGRATE="${SKIP_MIGRATE}" \
        SKIP_NEON_SNAPSHOT="${SKIP_NEON_SNAPSHOT}" \
        SKIP_HEALTHCHECK="${SKIP_HEALTHCHECK}" \
        SKIP_ROLLBACK="${SKIP_ROLLBACK}" \
        SKIP_CLOUDFLARED="${SKIP_CLOUDFLARED}" \
        REMOVE_ORPHANS="${REMOVE_ORPHANS}" \
        HEALTH_TIMEOUT_SECONDS="${HEALTH_TIMEOUT_SECONDS}" \
        bash "${SCRIPT_PATH}" ${ORIG_ARGS[@]+"${ORIG_ARGS[@]}"}
    fi
  else
    log "SKIP_GIT_PULL=1; deploying current working tree (previous HEAD: ${prev_sha})."
  fi

  resolve_env_file
  log "Using env file: ${ENV_FILE}"
  log "Using compose file: ${COMPOSE_FILE}"
  validate_env_file
  detect_docker_access
  run_docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 plugin is required"

  local prev_image_tag
  prev_image_tag="$(detect_previous_image_tag)"
  if [[ -n "${prev_image_tag}" ]]; then
    log "Detected previous deployed image tag: ${prev_image_tag}"
  fi

  local deploy_sha=""
  if [[ -n "${DEPLOY_SHA}" ]]; then
    local clean_sha
    clean_sha="$(printf '%s' "${DEPLOY_SHA}" | tr -d '[:space:]')"
    if [[ "${clean_sha}" =~ ^[0-9a-fA-F]{8,40}$ ]]; then
      deploy_sha="${clean_sha:0:7}"
    elif [[ "${clean_sha}" =~ ^[A-Za-z0-9._-]+$ ]]; then
      deploy_sha="${clean_sha}"
    else
      fail "Invalid DEPLOY_SHA format: ${DEPLOY_SHA}"
    fi
  elif command -v git >/dev/null 2>&1 && run_git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    deploy_sha="$(run_git rev-parse --short HEAD)"
  else
    deploy_sha="latest"
    log "Notice: DEPLOY_SHA not provided and ${APP_DIR} is not a git worktree; falling back to IMAGE_TAG=latest."
  fi
  IMAGE_TAG="${deploy_sha}"
  export IMAGE_TAG
  log "Deploying revision: ${IMAGE_TAG}"

  log "Building production container images (api, worker, web)..."
  run_compose build --pull api worker web

  log "Ensuring internal Redis service is running..."
  run_compose up -d redis

  if [[ "${SKIP_MIGRATE}" != "1" ]]; then
    create_neon_pre_migrate_snapshot "${deploy_sha}"
    log "Running Alembic database migrations against Neon Postgres..."
    run_compose run --rm --no-deps api alembic upgrade head
  else
    log "SKIP_MIGRATE=1; skipping pre-migration snapshot and Alembic migrations."
  fi

  local backend_port frontend_port http_bind_addr http_port nginx_host
  backend_port="$(read_env_value "BACKEND_LOCAL_PORT")"
  backend_port="${backend_port:-8000}"
  frontend_port="$(read_env_value "FRONTEND_LOCAL_PORT")"
  frontend_port="${frontend_port:-3000}"
  http_bind_addr="$(read_env_value "HTTP_BIND_ADDR")"
  http_port="$(read_env_value "HTTP_PORT")"
  http_port="${http_port:-8080}"
  if [[ -z "${http_bind_addr}" || "${http_bind_addr}" == "0.0.0.0" ]]; then
    nginx_host="127.0.0.1"
  else
    nginx_host="${http_bind_addr}"
  fi

  local app_services=(api worker web nginx)
  if [[ "${SKIP_CLOUDFLARED}" != "1" ]]; then
    app_services+=(cloudflared)
  fi

  local up_flags=(-d)
  if [[ "${REMOVE_ORPHANS}" == "1" ]]; then
    up_flags+=(--remove-orphans)
  fi

  log "Rolling update for ${app_services[*]}..."
  if ! run_compose up "${up_flags[@]}" "${app_services[@]}"; then
    log "ERROR: docker compose up -d failed for revision ${IMAGE_TAG}."
    print_diagnostics "${backend_port}"
    rollback_to_previous_tag "${prev_image_tag}" "${IMAGE_TAG}" "${backend_port}" "${frontend_port}" "${nginx_host}" "${http_port}" || true
    fail "Deployment of revision ${IMAGE_TAG} failed during container rollout"
  fi

  # Reload Nginx to refresh upstream DNS resolution immediately after api/web recreation
  run_compose exec -T nginx nginx -s reload >/dev/null 2>&1 || true

  if [[ "${SKIP_HEALTHCHECK}" != "1" ]]; then
    if ! verify_deployment_ready "${backend_port}" "${frontend_port}" "${nginx_host}" "${http_port}"; then
      print_diagnostics "${backend_port}"
      rollback_to_previous_tag "${prev_image_tag}" "${IMAGE_TAG}" "${backend_port}" "${frontend_port}" "${nginx_host}" "${http_port}" || true
      fail "Deployment of revision ${IMAGE_TAG} failed /api/v1/ready acceptance check"
    fi
  else
    log "SKIP_HEALTHCHECK=1; skipping post-deploy readiness verification."
  fi

  write_last_good_tag "${IMAGE_TAG}"

  log "Verifying running containers..."
  run_compose ps

  # Clean up old dangling images (older than 7 days) while keeping recent rollback layers
  run_docker image prune -f --filter "until=168h" >/dev/null 2>&1 || true

  log "Deployment of revision ${IMAGE_TAG} succeeded! (previous: ${prev_image_tag:-${prev_sha}})"
}

main "$@"

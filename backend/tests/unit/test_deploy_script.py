import os
import shutil
import stat
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEPLOY_SCRIPT = REPO_ROOT / "infra" / "deploy.sh"
DEPLOY_LIB = REPO_ROOT / "infra" / "deploy-lib.sh"
COMPOSE_PROD = REPO_ROOT / "infra" / "docker-compose.prod.yml"


def _run_deploy(
    env: dict[str, str],
    *,
    args: tuple[str, ...] = (),
    cwd: Path = REPO_ROOT,
    script: Path = DEPLOY_SCRIPT,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(script), *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _make_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _write_valid_env(
    env_file: Path,
    *,
    use_multiversion_keys: bool = True,
    extra_lines: list[str] | None = None,
) -> None:
    pii_line = (
        "PII_ENCRYPTION_KEYS=1:synthetic_v1_key_value_123456,2:synthetic_v2_key_value_123456"
        if use_multiversion_keys
        else "PII_ENCRYPTION_KEY=synthetic_single_key_value_123456"
    )
    lines = [
        "DATABASE_URL=postgresql://u:p@ep-test.aws.neon.tech/neondb?sslmode=require",
        "JWT_SECRET_KEY=synthetic-jwt-secret-value-at-least-32-chars-long",
        pii_line,
        "STORAGE_PROVIDER=s3",
        "CLOUDFLARE_TUNNEL_TOKEN=synthetic-cloudflare-tunnel-token-value",
        "NEXT_PUBLIC_API_BASE_URL=/api/v1",
        "BACKEND_LOCAL_PORT=18000",
        "FRONTEND_LOCAL_PORT=13000",
        "HTTP_PORT=18080",
    ]
    if extra_lines:
        lines.extend(extra_lines)
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _base_env(stub_bin: Path, env_file: Path, last_good: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = f"{stub_bin}:{env['PATH']}"
    env["ENV_FILE"] = str(env_file)
    env["LAST_GOOD_TAG_FILE"] = str(last_good)
    env["SKIP_GIT_PULL"] = "1"
    env["HEALTH_TIMEOUT_SECONDS"] = "3"
    env.pop("NEON_API_KEY", None)
    env.pop("NEON_PROJECT_ID", None)
    return env


def test_deploy_script_skips_neon_snapshot_and_exports_env_file(tmp_path: Path) -> None:
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    last_good = tmp_path / ".last_good_image_tag"
    env_file = tmp_path / ".env"
    _write_valid_env(env_file, use_multiversion_keys=True)

    _make_executable(
        stub_bin / "docker",
        f"""#!/usr/bin/env bash
echo "ENV_FILE=${{ENV_FILE:-}} IMAGE_TAG=${{IMAGE_TAG:-}} $*" >> "{docker_log}"
if [[ "$1" == "compose" && "$*" == *"ps -q api"* ]]; then
  exit 0
fi
if [[ "$1" == "compose" && "$*" == *"ps -q cloudflared"* ]]; then
  echo "cf_container_ok"
  exit 0
fi
if [[ "$1" == "inspect" && "$*" == *"cf_container_ok"* ]]; then
  echo "true|false"
  exit 0
fi
exit 0
""",
    )
    _make_executable(
        stub_bin / "curl",
        """#!/usr/bin/env bash
if [[ "$*" == *"/api/v1/ready"* || "$*" == *"/api/v1/health"* || "$*" == *"/login"* ]]; then
  echo '{"status":"ready"}'
  exit 0
fi
exit 0
""",
    )

    env = _base_env(stub_bin, env_file, last_good)
    env.pop("ENV_FILE", None)
    env["DEPLOY_SHA"] = "7e03bfd4c81234567890abcdef1234567890abcd"

    # Verify --env-file CLI override, absolute ENV_FILE export, and DEPLOY_SHA image tagging
    proc = _run_deploy(env, args=("--env-file", str(env_file)))
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert "skipping pre-migration Neon branch snapshot" in proc.stdout
    assert last_good.read_text(encoding="utf-8").strip() == "7e03bfd"
    log_text = docker_log.read_text(encoding="utf-8")
    assert f"ENV_FILE={env_file}" in log_text
    assert "IMAGE_TAG=7e03bfd" in log_text
    assert "run --rm --no-deps api alembic upgrade head" in log_text
    assert "up -d api worker web nginx cloudflared" in log_text
    assert "exec -T nginx nginx -s reload" in log_text


def test_deploy_script_auto_rollbacks_to_previous_tag_on_ready_failure(tmp_path: Path) -> None:
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    state_file = tmp_path / "active_tag"
    last_good = tmp_path / ".last_good_image_tag"
    env_file = tmp_path / ".env"
    _write_valid_env(env_file, use_multiversion_keys=False)
    last_good.write_text("prevgood1\n", encoding="utf-8")

    _make_executable(
        stub_bin / "docker",
        f"""#!/usr/bin/env bash
echo "IMAGE_TAG=${{IMAGE_TAG:-}} $*" >> "{docker_log}"
if [[ "$*" == *"up -d"*"api worker web nginx cloudflared"* ]]; then
  printf '%s' "${{IMAGE_TAG:-}}" > "{state_file}"
fi
if [[ "$1" == "image" && "$2" == "inspect" && "$3" == *":prevgood1" ]]; then
  exit 0
fi
if [[ "$1" == "compose" && "$*" == *"ps -q api"* ]]; then
  exit 0
fi
if [[ "$1" == "compose" && "$*" == *"ps -q cloudflared"* ]]; then
  echo "cf_container_1"
  exit 0
fi
if [[ "$1" == "inspect" && "$*" == *"cf_container_1"* ]]; then
  echo "true|false"
  exit 0
fi
exit 0
""",
    )
    _make_executable(
        stub_bin / "curl",
        f"""#!/usr/bin/env bash
active="$(cat "{state_file}" 2>/dev/null || true)"
if [[ "$*" == *"/api/v1/ready"* ]]; then
  if [[ "${{active}}" == "prevgood1" ]]; then
    echo '{{"status":"ready"}}'
    exit 0
  fi
  echo '{{"status":"degraded","failed_dependencies":["worker"]}}'
  exit 22
fi
exit 0
""",
    )

    env = _base_env(stub_bin, env_file, last_good)
    env["SKIP_MIGRATE"] = "1"
    env["HEALTH_TIMEOUT_SECONDS"] = "2"

    proc = _run_deploy(env)
    assert proc.returncode != 0
    assert "Initiating automatic rollback" in proc.stdout
    assert "Rollback to 'prevgood1' succeeded" in proc.stdout
    assert state_file.read_text(encoding="utf-8") == "prevgood1"
    assert last_good.read_text(encoding="utf-8").strip() == "prevgood1"


def test_deploy_script_creates_neon_snapshot_and_honors_skip_rollback(tmp_path: Path) -> None:
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    curl_log = tmp_path / "curl.log"
    docker_log = tmp_path / "docker.log"
    last_good = tmp_path / ".last_good_image_tag"
    env_file = tmp_path / ".env"
    _write_valid_env(env_file, use_multiversion_keys=True)
    last_good.write_text("prevgood2\n", encoding="utf-8")

    _make_executable(
        stub_bin / "docker",
        f"""#!/usr/bin/env bash
echo "IMAGE_TAG=${{IMAGE_TAG:-}} $*" >> "{docker_log}"
exit 0
""",
    )
    _make_executable(
        stub_bin / "curl",
        f"""#!/usr/bin/env bash
echo "$*" >> "{curl_log}"
if [[ "$*" == *"/projects/proj-test-123/branches"* ]]; then
  printf '201'
  exit 0
fi
if [[ "$*" == *"/api/v1/ready"* ]]; then
  echo '{{"status":"degraded","failed_dependencies":["storage"]}}'
  exit 22
fi
exit 0
""",
    )

    env = _base_env(stub_bin, env_file, last_good)
    env["SKIP_ROLLBACK"] = "1"
    env["HEALTH_TIMEOUT_SECONDS"] = "2"
    env["NEON_API_KEY"] = "synthetic_neon_api_secret_token"
    env["NEON_PROJECT_ID"] = "proj-test-123"

    proc = _run_deploy(env)
    assert proc.returncode != 0
    assert "created successfully (HTTP 201)" in proc.stdout
    assert "SKIP_ROLLBACK=1; skipping automatic rollback" in proc.stdout
    assert "synthetic_neon_api_secret_token" not in proc.stdout
    assert "synthetic_neon_api_secret_token" not in proc.stderr
    curl_args = curl_log.read_text(encoding="utf-8")
    assert "/projects/proj-test-123/branches" in curl_args
    assert "synthetic_neon_api_secret_token" not in curl_args
    assert "-K -" in curl_args


def test_deploy_script_triggers_rollback_when_compose_up_or_cloudflared_fails(
    tmp_path: Path,
) -> None:
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    state_file = tmp_path / "active_tag"
    last_good = tmp_path / ".last_good_image_tag"
    env_file = tmp_path / ".env"
    _write_valid_env(env_file, use_multiversion_keys=True)
    last_good.write_text("prevgood3\n", encoding="utf-8")

    # Simulate compose up -d failing on new revision, but succeeding on rollback prevgood3
    _make_executable(
        stub_bin / "docker",
        f"""#!/usr/bin/env bash
if [[ "$*" == *"up -d"*"api worker web nginx cloudflared"* ]]; then
  printf '%s' "${{IMAGE_TAG:-}}" > "{state_file}"
  if [[ "${{IMAGE_TAG:-}}" != "prevgood3" ]]; then
    echo "dependency failed to start: container api is unhealthy" >&2
    exit 1
  fi
  exit 0
fi
if [[ "$1" == "image" && "$2" == "inspect" && "$3" == *":prevgood3" ]]; then
  exit 0
fi
if [[ "$1" == "compose" && "$*" == *"ps -q api"* ]]; then
  echo "bad_running_container"
  exit 0
fi
if [[ "$1" == "compose" && "$*" == *"ps -q cloudflared"* ]]; then
  echo "cf_container_3"
  exit 0
fi
if [[ "$1" == "inspect" && "$*" == *"cf_container_3"* ]]; then
  echo "true|false"
  exit 0
fi
if [[ "$1" == "inspect" ]]; then
  echo "cra-ssistant-api:failedtag9"
  exit 0
fi
exit 0
""",
    )
    _make_executable(
        stub_bin / "curl",
        """#!/usr/bin/env bash
echo '{"status":"ready"}'
exit 0
""",
    )

    env = _base_env(stub_bin, env_file, last_good)
    env["SKIP_MIGRATE"] = "1"
    env["HEALTH_TIMEOUT_SECONDS"] = "2"

    proc = _run_deploy(env)
    assert proc.returncode != 0
    assert "Initiating automatic rollback" in proc.stdout
    assert "Rollback to 'prevgood3' succeeded" in proc.stdout
    assert state_file.read_text(encoding="utf-8") == "prevgood3"


def test_deploy_script_aborts_rollback_if_worker_or_web_old_image_missing(
    tmp_path: Path,
) -> None:
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    last_good = tmp_path / ".last_good_image_tag"
    env_file = tmp_path / ".env"
    _write_valid_env(env_file, use_multiversion_keys=True)
    last_good.write_text("prevgood4\n", encoding="utf-8")

    # api image exists, but worker image is missing locally
    _make_executable(
        stub_bin / "docker",
        f"""#!/usr/bin/env bash
echo "IMAGE_TAG=${{IMAGE_TAG:-}} $*" >> "{docker_log}"
if [[ "$1" == "image" && "$2" == "inspect" ]]; then
  if [[ "$3" == "cra-ssistant-api:prevgood4" ]]; then
    exit 0
  fi
  exit 1
fi
exit 0
""",
    )
    _make_executable(stub_bin / "curl", "#!/usr/bin/env bash\nexit 22\n")

    env = _base_env(stub_bin, env_file, last_good)
    env["SKIP_MIGRATE"] = "1"
    env["HEALTH_TIMEOUT_SECONDS"] = "2"

    proc = _run_deploy(env)
    assert proc.returncode != 0
    assert "cra-ssistant-worker:prevgood4" in proc.stdout
    assert "cannot auto-rollback" in proc.stdout
    assert "--no-build" not in docker_log.read_text(encoding="utf-8")


def test_deploy_script_validates_env_and_aborts_before_migrate_on_snapshot_failure(
    tmp_path: Path,
) -> None:
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    last_good = tmp_path / ".last_good_image_tag"
    env_file = tmp_path / ".env"

    _make_executable(
        stub_bin / "docker",
        f"""#!/usr/bin/env bash
echo "$*" >> "{docker_log}"
exit 0
""",
    )
    _make_executable(stub_bin / "curl", "#!/usr/bin/env bash\nprintf '000'\nexit 7\n")

    env = _base_env(stub_bin, env_file, last_good)
    env["HEALTH_TIMEOUT_SECONDS"] = "2"

    # 1. Placeholder inside multi-version PII_ENCRYPTION_KEYS must be rejected up front
    env_file.write_text(
        "\n".join(
            [
                "DATABASE_URL=postgresql://u:p@ep-test.aws.neon.tech/neondb?sslmode=require",
                "JWT_SECRET_KEY=synthetic-jwt-secret-value-at-least-32-chars-long",
                "PII_ENCRYPTION_KEYS=1:REPLACE_WITH_V1_KEY,2:synthetic_v2_key_value_123456",
                "STORAGE_PROVIDER=s3",
                "CLOUDFLARE_TUNNEL_TOKEN=synthetic-token",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    bad_pii = _run_deploy(env)
    assert bad_pii.returncode != 0
    assert "PII_ENCRYPTION_KEYS" in bad_pii.stderr

    # 2. Missing CLOUDFLARE_TUNNEL_TOKEN must be rejected up front
    env_file.write_text(
        "\n".join(
            [
                "DATABASE_URL=postgresql://u:p@ep-test.aws.neon.tech/neondb?sslmode=require",
                "JWT_SECRET_KEY=synthetic-jwt-secret-value-at-least-32-chars-long",
                "PII_ENCRYPTION_KEY=synthetic_single_key_value_123456",
                "STORAGE_PROVIDER=s3",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    missing_tunnel = _run_deploy(env)
    assert missing_tunnel.returncode != 0
    assert "CLOUDFLARE_TUNNEL_TOKEN" in missing_tunnel.stderr

    # 3. localhost NEXT_PUBLIC_API_BASE_URL must be rejected in production
    _write_valid_env(
        env_file,
        use_multiversion_keys=True,
        extra_lines=["NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1"],
    )
    bad_api_base = _run_deploy(env)
    assert bad_api_base.returncode != 0
    assert "NEXT_PUBLIC_API_BASE_URL" in bad_api_base.stderr

    # 4. Invalid DEPLOY_SHA must be rejected up front
    _write_valid_env(env_file, use_multiversion_keys=True)
    bad_sha_env = dict(env)
    bad_sha_env["DEPLOY_SHA"] = "bad/sha value"
    bad_sha_proc = _run_deploy(bad_sha_env)
    assert bad_sha_proc.returncode != 0
    assert "Invalid DEPLOY_SHA" in bad_sha_proc.stderr

    # 5. Valid env + Neon snapshot curl network failure -> HTTP 000 (NOT 000000), no alembic run
    env["NEON_API_KEY"] = "synthetic_neon_key_secret"
    env["NEON_PROJECT_ID"] = "proj-fail-999"

    snap_fail_proc = _run_deploy(env)
    assert snap_fail_proc.returncode != 0
    assert "HTTP 000" in snap_fail_proc.stderr
    assert "000000" not in snap_fail_proc.stderr
    assert "alembic upgrade head" not in docker_log.read_text(encoding="utf-8")


def test_deploy_script_handles_empty_git_init_non_git_and_git_errors(tmp_path: Path) -> None:
    app_dir = tmp_path / "app"
    infra_dir = app_dir / "infra"
    infra_dir.mkdir(parents=True)
    for src in (DEPLOY_SCRIPT, DEPLOY_LIB, COMPOSE_PROD):
        shutil.copy2(src, infra_dir / src.name)
    deploy_sh = infra_dir / "deploy.sh"
    env_file = app_dir / ".env"
    _write_valid_env(env_file, use_multiversion_keys=True)

    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    _make_executable(
        stub_bin / "docker",
        f"""#!/usr/bin/env bash
echo "IMAGE_TAG=${{IMAGE_TAG:-}} $*" >> "{docker_log}"
if [[ "$1" == "compose" && "$*" == *"ps -q cloudflared"* ]]; then echo "cf_ok"; fi
if [[ "$1" == "inspect" && "$*" == *"cf_ok"* ]]; then echo "true|false"; fi
exit 0
""",
    )
    _make_executable(stub_bin / "curl", "#!/usr/bin/env bash\necho '{\"status\":\"ready\"}'\n")

    last_good = infra_dir / ".last_good_image_tag"
    base = _base_env(stub_bin, env_file, last_good)
    base["SKIP_MIGRATE"] = "1"

    # 1. Non-git directory without DEPLOY_SHA falls back to latest cleanly
    non_git = _run_deploy(dict(base), cwd=app_dir, script=deploy_sh)
    assert non_git.returncode == 0, f"stdout:\n{non_git.stdout}\nstderr:\n{non_git.stderr}"
    assert last_good.read_text(encoding="utf-8").strip() == "latest"
    assert "Needed a single revision" not in non_git.stderr

    # 2. Empty `git init` (unborn HEAD) with DEPLOY_SHA succeeds and never fails with exit 128
    subprocess.run(["git", "init", "-q"], cwd=str(app_dir), check=True)
    with_sha = dict(base, DEPLOY_SHA="c99b46d")
    unborn_with_sha = _run_deploy(with_sha, cwd=app_dir, script=deploy_sh)
    assert unborn_with_sha.returncode == 0, (
        f"stdout:\n{unborn_with_sha.stdout}\nstderr:\n{unborn_with_sha.stderr}"
    )
    assert last_good.read_text(encoding="utf-8").strip() == "c99b46d"
    assert "Needed a single revision" not in unborn_with_sha.stderr

    # 3. Empty `git init` (unborn HEAD) without DEPLOY_SHA also falls back cleanly to latest
    unborn_no_sha = _run_deploy(dict(base), cwd=app_dir, script=deploy_sh)
    assert unborn_no_sha.returncode == 0, (
        f"stdout:\n{unborn_no_sha.stdout}\nstderr:\n{unborn_no_sha.stderr}"
    )
    assert last_good.read_text(encoding="utf-8").strip() == "latest"
    assert "Needed a single revision" not in unborn_no_sha.stderr

    # 4. Restricted / failing git (e.g. dubious ownership, exit 128) does not abort SKIP_GIT_PULL=1
    _make_executable(
        stub_bin / "git",
        "#!/usr/bin/env bash\n"
        "echo 'fatal: detected dubious ownership in repository' >&2\n"
        "exit 128\n",
    )
    dubious = _run_deploy(dict(base), cwd=app_dir, script=deploy_sh)
    assert dubious.returncode == 0, f"stdout:\n{dubious.stdout}\nstderr:\n{dubious.stderr}"
    assert "dubious ownership" not in dubious.stderr
    assert last_good.read_text(encoding="utf-8").strip() == "latest"

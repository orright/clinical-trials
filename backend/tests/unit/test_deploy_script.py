import os
import stat
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEPLOY_SCRIPT = REPO_ROOT / "infra" / "deploy.sh"


def _make_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _write_valid_env(env_file: Path, *, use_multiversion_keys: bool = True) -> None:
    pii_line = (
        "PII_ENCRYPTION_KEYS=1:synthetic_v1_key_value_123456,2:synthetic_v2_key_value_123456"
        if use_multiversion_keys
        else "PII_ENCRYPTION_KEY=synthetic_single_key_value_123456"
    )
    env_file.write_text(
        "\n".join(
            [
                "DATABASE_URL=postgresql://u:p@ep-test.aws.neon.tech/neondb?sslmode=require",
                "JWT_SECRET_KEY=synthetic-jwt-secret-value-at-least-32-chars-long",
                pii_line,
                "STORAGE_PROVIDER=s3",
                "BACKEND_LOCAL_PORT=18000",
                "FRONTEND_LOCAL_PORT=13000",
            ]
        )
        + "\n",
        encoding="utf-8",
    )


def test_deploy_script_skips_neon_snapshot_when_creds_missing_and_succeeds(tmp_path: Path) -> None:
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    last_good = tmp_path / ".last_good_image_tag"
    env_file = tmp_path / ".env.prod"
    _write_valid_env(env_file, use_multiversion_keys=True)

    _make_executable(
        stub_bin / "docker",
        f"""#!/usr/bin/env bash
echo "IMAGE_TAG=${{IMAGE_TAG:-}} $*" >> "{docker_log}"
if [[ "$1" == "compose" && "$*" == *"ps -q backend"* ]]; then
  exit 0
fi
exit 0
""",
    )
    _make_executable(
        stub_bin / "curl",
        """#!/usr/bin/env bash
if [[ "$*" == *"/api/v1/ready"* || "$*" == *"/login"* ]]; then
  echo '{"status":"ready"}'
  exit 0
fi
exit 0
""",
    )

    env = os.environ.copy()
    env["PATH"] = f"{stub_bin}:{env['PATH']}"
    env["ENV_FILE"] = str(env_file)
    env["LAST_GOOD_TAG_FILE"] = str(last_good)
    env["SKIP_GIT_PULL"] = "1"
    env["HEALTH_TIMEOUT_SECONDS"] = "5"
    env.pop("NEON_API_KEY", None)
    env.pop("NEON_PROJECT_ID", None)

    proc = subprocess.run(
        ["bash", str(DEPLOY_SCRIPT)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert "skipping pre-migration Neon branch snapshot" in proc.stdout
    assert last_good.exists() and len(last_good.read_text(encoding="utf-8").strip()) > 0
    assert "alembic upgrade head" in docker_log.read_text(encoding="utf-8")


def test_deploy_script_auto_rollbacks_to_previous_tag_on_ready_failure(tmp_path: Path) -> None:
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    state_file = tmp_path / "active_tag"
    last_good = tmp_path / ".last_good_image_tag"
    env_file = tmp_path / ".env.prod"
    _write_valid_env(env_file, use_multiversion_keys=False)
    last_good.write_text("prevgood1\n", encoding="utf-8")

    _make_executable(
        stub_bin / "docker",
        f"""#!/usr/bin/env bash
echo "IMAGE_TAG=${{IMAGE_TAG:-}} $*" >> "{docker_log}"
if [[ "$*" == *"up -d"*"backend worker frontend caddy"* ]]; then
  printf '%s' "${{IMAGE_TAG:-}}" > "{state_file}"
fi
if [[ "$1" == "image" && "$2" == "inspect" && "$3" == *":prevgood1" ]]; then
  exit 0
fi
if [[ "$1" == "compose" && "$*" == *"ps -q backend"* ]]; then
  exit 0
fi
exit 0
""",
    )
    # New revision fails /ready; rolled-back prevgood1 passes /ready & /login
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
if [[ "$*" == *"/login"* ]]; then
  exit 0
fi
exit 0
""",
    )

    env = os.environ.copy()
    env["PATH"] = f"{stub_bin}:{env['PATH']}"
    env["ENV_FILE"] = str(env_file)
    env["LAST_GOOD_TAG_FILE"] = str(last_good)
    env["SKIP_GIT_PULL"] = "1"
    env["SKIP_MIGRATE"] = "1"
    env["HEALTH_TIMEOUT_SECONDS"] = "2"

    proc = subprocess.run(
        ["bash", str(DEPLOY_SCRIPT)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    # Deployment must report failure while confirming rollback succeeded
    assert proc.returncode != 0
    assert "Initiating automatic rollback" in proc.stdout
    assert "Rollback to 'prevgood1' succeeded" in proc.stdout
    assert state_file.read_text(encoding="utf-8") == "prevgood1"
    # Previous known-good tag file must remain prevgood1
    assert last_good.read_text(encoding="utf-8").strip() == "prevgood1"


def test_deploy_script_creates_neon_snapshot_and_honors_skip_rollback(tmp_path: Path) -> None:
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    curl_log = tmp_path / "curl.log"
    docker_log = tmp_path / "docker.log"
    last_good = tmp_path / ".last_good_image_tag"
    env_file = tmp_path / ".env.prod"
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

    env = os.environ.copy()
    env["PATH"] = f"{stub_bin}:{env['PATH']}"
    env["ENV_FILE"] = str(env_file)
    env["LAST_GOOD_TAG_FILE"] = str(last_good)
    env["SKIP_GIT_PULL"] = "1"
    env["SKIP_ROLLBACK"] = "1"
    env["HEALTH_TIMEOUT_SECONDS"] = "2"
    env["NEON_API_KEY"] = "synthetic_neon_api_secret_token"
    env["NEON_PROJECT_ID"] = "proj-test-123"

    proc = subprocess.run(
        ["bash", str(DEPLOY_SCRIPT)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "created successfully (HTTP 201)" in proc.stdout
    assert "SKIP_ROLLBACK=1; skipping automatic rollback" in proc.stdout
    assert "synthetic_neon_api_secret_token" not in proc.stdout
    assert "synthetic_neon_api_secret_token" not in proc.stderr
    curl_args = curl_log.read_text(encoding="utf-8")
    assert "/projects/proj-test-123/branches" in curl_args
    # API key must NOT appear on curl command line argv (passed via -K - stdin instead)
    assert "synthetic_neon_api_secret_token" not in curl_args
    assert "-K -" in curl_args


def test_deploy_script_triggers_rollback_when_compose_up_fails(tmp_path: Path) -> None:
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    state_file = tmp_path / "active_tag"
    last_good = tmp_path / ".last_good_image_tag"
    env_file = tmp_path / ".env.prod"
    _write_valid_env(env_file, use_multiversion_keys=True)
    last_good.write_text("prevgood3\n", encoding="utf-8")

    # Simulate compose up -d failing on new revision, but succeeding on rollback prevgood3
    _make_executable(
        stub_bin / "docker",
        f"""#!/usr/bin/env bash
if [[ "$*" == *"up -d"*"backend worker frontend caddy"* ]]; then
  printf '%s' "${{IMAGE_TAG:-}}" > "{state_file}"
  if [[ "${{IMAGE_TAG:-}}" != "prevgood3" ]]; then
    echo "dependency failed to start: container backend is unhealthy" >&2
    exit 1
  fi
  exit 0
fi
if [[ "$1" == "image" && "$2" == "inspect" && "$3" == *":prevgood3" ]]; then
  exit 0
fi
if [[ "$1" == "compose" && "$*" == *"ps -q backend"* ]]; then
  echo "bad_running_container"
  exit 0
fi
if [[ "$1" == "inspect" ]]; then
  echo "cra-ssistant-backend:failedtag9"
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

    env = os.environ.copy()
    env["PATH"] = f"{stub_bin}:{env['PATH']}"
    env["ENV_FILE"] = str(env_file)
    env["LAST_GOOD_TAG_FILE"] = str(last_good)
    env["SKIP_GIT_PULL"] = "1"
    env["SKIP_MIGRATE"] = "1"
    env["HEALTH_TIMEOUT_SECONDS"] = "2"

    proc = subprocess.run(
        ["bash", str(DEPLOY_SCRIPT)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    # Must prefer LAST_GOOD_TAG_FILE (prevgood3) over bad running container (failedtag9)
    assert "Initiating automatic rollback" in proc.stdout
    assert "Rollback to 'prevgood3' succeeded" in proc.stdout
    assert state_file.read_text(encoding="utf-8") == "prevgood3"


def test_deploy_script_aborts_rollback_if_worker_or_frontend_old_image_missing(
    tmp_path: Path,
) -> None:
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    last_good = tmp_path / ".last_good_image_tag"
    env_file = tmp_path / ".env.prod"
    _write_valid_env(env_file, use_multiversion_keys=True)
    last_good.write_text("prevgood4\n", encoding="utf-8")

    # backend image exists, but worker image is missing locally
    _make_executable(
        stub_bin / "docker",
        f"""#!/usr/bin/env bash
echo "IMAGE_TAG=${{IMAGE_TAG:-}} $*" >> "{docker_log}"
if [[ "$1" == "image" && "$2" == "inspect" ]]; then
  if [[ "$3" == "cra-ssistant-backend:prevgood4" ]]; then
    exit 0
  fi
  exit 1
fi
exit 0
""",
    )
    _make_executable(
        stub_bin / "curl",
        """#!/usr/bin/env bash
exit 22
""",
    )

    env = os.environ.copy()
    env["PATH"] = f"{stub_bin}:{env['PATH']}"
    env["ENV_FILE"] = str(env_file)
    env["LAST_GOOD_TAG_FILE"] = str(last_good)
    env["SKIP_GIT_PULL"] = "1"
    env["SKIP_MIGRATE"] = "1"
    env["HEALTH_TIMEOUT_SECONDS"] = "2"

    proc = subprocess.run(
        ["bash", str(DEPLOY_SCRIPT)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "cra-ssistant-worker:prevgood4" in proc.stdout
    assert "cannot auto-rollback" in proc.stdout
    assert "--no-build" not in docker_log.read_text(encoding="utf-8")


def test_deploy_script_aborts_before_migrate_on_neon_snapshot_failure_and_blocks_placeholders(
    tmp_path: Path,
) -> None:
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    env_file = tmp_path / ".env.prod"

    _make_executable(
        stub_bin / "docker",
        f"""#!/usr/bin/env bash
echo "$*" >> "{docker_log}"
exit 0
""",
    )
    # Simulate curl network failure printing 000 and exiting 7
    _make_executable(
        stub_bin / "curl",
        """#!/usr/bin/env bash
printf '000'
exit 7
""",
    )

    # 1. Placeholder inside multi-version PII_ENCRYPTION_KEYS must be rejected up front
    env_file.write_text(
        "\n".join(
            [
                "DATABASE_URL=postgresql://u:p@ep-test.aws.neon.tech/neondb?sslmode=require",
                "JWT_SECRET_KEY=synthetic-jwt-secret-value-at-least-32-chars-long",
                "PII_ENCRYPTION_KEYS=1:REPLACE_WITH_V1_KEY,2:synthetic_v2_key_value_123456",
                "STORAGE_PROVIDER=s3",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PATH"] = f"{stub_bin}:{env['PATH']}"
    env["ENV_FILE"] = str(env_file)
    env["SKIP_GIT_PULL"] = "1"
    env["HEALTH_TIMEOUT_SECONDS"] = "2"

    bad_env_proc = subprocess.run(
        ["bash", str(DEPLOY_SCRIPT)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_env_proc.returncode != 0
    assert "PII_ENCRYPTION_KEYS" in bad_env_proc.stderr

    # 2. Valid env + Neon snapshot curl network failure -> HTTP 000 (NOT 000000), no alembic run
    _write_valid_env(env_file, use_multiversion_keys=True)
    env["NEON_API_KEY"] = "synthetic_neon_key_secret"
    env["NEON_PROJECT_ID"] = "proj-fail-999"

    snap_fail_proc = subprocess.run(
        ["bash", str(DEPLOY_SCRIPT)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert snap_fail_proc.returncode != 0
    assert "HTTP 000" in snap_fail_proc.stderr
    assert "000000" not in snap_fail_proc.stderr
    assert "alembic upgrade head" not in docker_log.read_text(encoding="utf-8")

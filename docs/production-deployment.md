# CRA-ssistant 生产环境部署与运维手册

本文档面向运维与研发人员，说明 **CRA-ssistant** 在单机 Linux 服务器 + **Neon Postgres 17** + **Cloudflare** 环境下的首次部署、日常发布、CI/CD 自动化与应急回滚流程。

---

## 1. 生产基线与网络拓扑

| 项目 | 生产配置 |
| --- | --- |
| 生产域名 | `https://crassistant.com`（Cloudflare Tunnel 公网入口） |
| 部署服务器 | `175.24.205.54`（Linux，Docker Engine + Docker Compose v2） |
| 服务器部署目录 | `/opt/cra-ssistant` |
| 生产编排文件 | `infra/docker-compose.prod.yml`（项目名 `cra-ssistant`，6 容器栈） |
| 生产环境变量文件 | `/opt/cra-ssistant/.env`（**仅存于服务器，`chmod 600`，严禁提交 Git**；`deploy.sh` 默认优先读取 `<repo>/.env`，兼容回退 `infra/.env.prod`） |
| 托管数据库 | **Neon Postgres 17**（外部托管，强制 TLS） |
| 对象存储 | 腾讯云 COS（`STORAGE_PROVIDER=cos`） |
| 异步队列与 SSE | 容器内网 Redis 7（`redis:7-alpine`，不对外暴露端口） |

### 同域路由拓扑（Cloudflare Tunnel + Nginx 反向代理）

```text
Browser (HTTPS)
   │
   ▼
Cloudflare Edge (HTTPS TLS 终止)
   │ Cloudflare Tunnel (outbound QUIC/HTTP2)
   ▼
cloudflared (cra-ssistant-cloudflared-1)
   │ HTTP (Docker 内网)
   ▼
Nginx (infra/nginx/nginx.conf, cra-ssistant-nginx-1, 127.0.0.1:8080->80)
   ├── /api/v1/*/events  ──▶ api:8000 (SSE 零缓冲, proxy_buffering off, 3600s 超时)
   ├── /api/*            ──▶ api:8000 (FastAPI + Uvicorn, 180s 超时)
   ├── /nginx-health     ──▶ 仅 127.0.0.1 回环健康检查
   └── /*                ──▶ web:3000 (Next.js standalone)

Internal Docker Network (cra-ssistant_default):
   api / worker ──▶ redis:6379 (ARQ 任务队列 + SSE Pub/Sub)
   api / worker ──▶ Neon Postgres 17 (TLS 外部连接)
   api / worker ──▶ 腾讯云 COS / TextIn / 阿里云 DashScope (白名单出站)
```

> **为什么使用同域 `/api/v1`？**
> 前端生产镜像在构建时默认注入 `NEXT_PUBLIC_API_BASE_URL=/api/v1`，浏览器所有 API 与 SSE 请求均与页面同域（`https://crassistant.com/api/v1/...`），避免跨域预检开销，并确保后端颁发的 `HttpOnly; Secure; SameSite=Lax` Refresh Cookie 正常工作。

---

## 2. 服务器前置准备

1. **安装 Docker Engine 与 Docker Compose v2**（以及 `git`、`curl`、`openssl`）：
   ```bash
   docker --version
   docker compose version
   ```
2. **防火墙与安全组**（云服务器控制台 + `ufw`/`firewalld`）：
   - **放行**：SSH 端口（建议限制来源 IP 或仅密钥登录）；Cloudflare Tunnel 采用出站连接，宿主机**无需对外开放 80/443 入站端口**。
   - **禁止对外放行**：`3000`、`6379`、`8000`、`8080`、`5432`（`docker-compose.prod.yml` 中 `api`、`web`、`nginx` 仅绑定 `127.0.0.1` 供本机健康检查，`redis` 不映射到宿主机）。
3. **准备部署目录**（支持 CI 自动通过 SSH `rsync`/`tar` 同步，无需在生产服务器配置 GitHub 远端凭据）：
   ```bash
   sudo mkdir -p /opt/cra-ssistant
   ```
   > 如需在服务器上手动通过 Git 拉取发布，可配置免密 `origin` 后执行 `./infra/deploy.sh`；默认 CI 自动化发布由 GitHub Actions Runner 检出代码后直接经 SSH 同步至 `/opt/cra-ssistant`（严格排除 `.env`、`.env.*`、`*.bak*`、`.last_good_image_tag`、`.git` 等生产运行态文件）并传入 `SKIP_GIT_PULL=1` 与 `DEPLOY_SHA` 执行发布。

---

## 3. Neon Postgres 17 连接串格式与兼容说明

在 Neon 控制台获取连接串后，推荐同时配置 **Pooled** 与 **Direct** 两条连接串：

| 环境变量 | 用途 | 格式示例（不含真实凭证） |
| --- | --- | --- |
| `DATABASE_URL` | API 与 Worker 业务流量 | `postgresql://USER:PASSWORD@ep-xxx-pooler.REGION.aws.neon.tech/neondb?sslmode=require&channel_binding=require` |
| `DATABASE_URL_UNPOOLED` | Alembic 数据库结构迁移（直连，推荐） | `postgresql://USER:PASSWORD@ep-xxx.REGION.aws.neon.tech/neondb?sslmode=require&channel_binding=require` |

### 后端驱动自动适配行为（`app/core/database.py` & `alembic/env.py`）

- 自动将 `postgresql://` 或 `postgres://` 规范为 SQLAlchemy 异步驱动 `postgresql+asyncpg://`。
- 自动剥离 `asyncpg` 不直接识别的 libpq 查询参数（如 `sslmode`、`channel_binding`），并将其转换为原生 `ssl.SSLContext`（对 `*.neon.tech` 启用系统 CA 证书链与主机名校验）。
- 检测到 Neon PgBouncer 连接池域名（包含 `-pooler.`）时，自动设置 `statement_cache_size=0` 与 `prepared_statement_cache_size=0`，避免 PgBouncer transaction pooling 模式下出现 `DuplicatePreparedStatementError`。
- 启用 `pool_pre_ping=True` 与 `pool_recycle=300`，兼容 Neon 自动休眠（Scale-to-Zero）恢复场景。
- `alembic upgrade head` 优先使用 `DATABASE_URL_UNPOOLED`（若未配置则自动回退到 `DATABASE_URL`）。

---

## 4. Cloudflare Tunnel 与边缘缓存设置

### 4.1 Cloudflare Tunnel（现网标准方案）

生产入口通过 `cloudflared` 容器（`cra-ssistant-cloudflared-1`）出站连接 Cloudflare Zero Trust Tunnel：

1. 在 Cloudflare Zero Trust 控制台创建 Tunnel，获取 Token 并填入 `/opt/cra-ssistant/.env` 的 `CLOUDFLARE_TUNNEL_TOKEN`（容器通过 `TUNNEL_TOKEN` 环境变量注入，不暴露在进程命令行）。
2. 在 Tunnel 的 Public Hostname 中配置：
   - **Domain**：`crassistant.com`
   - **Service**：`http://nginx:80`（同一 Docker Compose 网络内直连 `nginx` 服务）
3. `infra/nginx/nginx.conf` 已配置 Docker 内置 DNS 动态解析（`resolver 127.0.0.11 valid=10s`），确保 `api`/`web` 滚动更新后不出现旧容器 IP 缓存导致的 502。

> 注：仓库仍保留 `infra/caddy/Caddyfile` 供未来如需切换直连 80/443 + Caddy TLS 时参考；当前生产发布统一以 `nginx + cloudflared` 为准。

### 4.2 SSE 与缓存建议

- Cloudflare 默认不缓存 HTML 与 `/api/*` 动态响应；建议在 **Caching -> Cache Rules** 显式为 `/api/*` 设置 **Bypass cache**，确保审核进度 SSE 流（`/api/v1/cases/*/events`）与登录鉴权接口不被边缘缓存。

---

## 5. 首次上线步骤

1. **生成生产环境变量文件**：
   ```bash
   cd /opt/cra-ssistant
   cp infra/.env.prod.example .env
   chmod 600 .env
   ```
2. **生成高强度随机密钥**并填入 `.env`：
   ```bash
   # 生成 JWT_SECRET_KEY
   openssl rand -base64 48

   # 生成 PII_ENCRYPTION_KEY（务必离线妥善备份；丢失将无法解密既有 PII 映射库）
   openssl rand -base64 32
   ```
3. **补全外部服务凭证**（`.env`）：
   - `CLOUDFLARE_TUNNEL_TOKEN`（Cloudflare Zero Trust Tunnel Token）
   - `DATABASE_URL` / `DATABASE_URL_UNPOOLED`（Neon Postgres 17）
   - `CORS_ORIGINS=https://crassistant.com`、`NEXT_PUBLIC_API_BASE_URL=/api/v1`
   - `COS_REGION`、`COS_BUCKET`、`COS_SECRET_ID`、`COS_SECRET_KEY`
   - `TEXTIN_APP_ID`、`TEXTIN_SECRET_CODE`
   - `LLM_API_KEY`、`VLM_API_KEY`
4. **执行幂等发布脚本**：
   ```bash
   ./infra/deploy.sh
   # 或显式指定 env 路径：
   # ./infra/deploy.sh --env-file /opt/cra-ssistant/.env
   ```
   脚本会自动完成：`git pull --ff-only`（含脚本自更新重入）→ 自动解析与校验 `.env` → 构建 `api`/`worker`/`web` 生产镜像 → 启动 `redis` →（可选）创建迁移前 Neon 备份分支 → 运行 `alembic upgrade head` → 滚动更新 `api`/`worker`/`web`/`nginx`/`cloudflared` 并重载 Nginx → 轮询验收本机 `/api/v1/ready`（Neon Postgres + Redis + COS + Worker 心跳 + 队列积压）、`/login`、Nginx 反代链路与 `cloudflared` 运行状态；若失败则自动回滚至上一已知健康镜像标签。
5. **验收上线状态**：
   ```bash
   curl -fsS https://crassistant.com/api/v1/health
   curl -fsS https://crassistant.com/api/v1/ready
   ```
   浏览器打开 `https://crassistant.com/login` 确认页面与品牌图标正常加载。

---

## 6. GitHub Actions CI/CD 与 Secrets 配置

仓库已内置两条工作流：

- **`.github/workflows/ci.yml`**：PR 与推送 `main` 时自动运行后端（`ruff`、`pyright`、`alembic upgrade head`、`pytest`）、前端（`pnpm typecheck`、`lint`、`build`）与基础设施配置校验。
- **`.github/workflows/deploy-prod.yml`**：支持手动 `workflow_dispatch`（可指定 `branch`/tag/commit、`skip_migrate`、`env_file`）并在推送 `main` 时自动部署：
  1. 在 GitHub Actions Runner 上使用 `actions/checkout@v4` 检出目标提交；
  2. 通过 SSH（优先 `rsync --delete`，远端无 `rsync` 时自动回退 `tar | ssh`，按需自动启用 `sudo -n`）将仓库代码同步至 `${PROD_APP_DIR:-/opt/cra-ssistant}`，**严格排除** `.env`、`.env.*`、`*.bak*`、`.last_good_image_tag`、`.git`、`infra/certs/` 等运行态文件，确保绝不覆盖或误删生产密钥；
  3. 同步完成后在远端执行 `SKIP_GIT_PULL=1 DEPLOY_SHA=<7位SHA> bash ./infra/deploy.sh` 完成镜像构建、Alembic 迁移、滚动更新、本机 `/api/v1/ready` 验收及失败自动回滚，最后校验公网 HTTPS 健康与就绪端点。
  （若尚未配置必填 SSH Secrets，推送 `main` 时会自动跳过部署而不阻断合并；手动触发时则会明确报错提示。）

### 需要配置的 GitHub Repository Secrets

进入 GitHub 仓库 -> **Settings -> Secrets and variables -> Actions**（或 `production` Environment Secrets）：

| Secret 名称 | 是否必填 | 说明 |
| --- | --- | --- |
| `PROD_SSH_HOST` | 必填 | 生产服务器公网 IP 或主机名，例如 `175.24.205.54` |
| `PROD_SSH_USER` | 必填 | 具备 Docker 权限的部署账号，例如 `deploy` 或 `ubuntu` |
| `PROD_SSH_KEY` | 必填 | 专用部署 SSH 私钥（PEM/OpenSSH 格式，对应公钥加入服务器 `~/.ssh/authorized_keys`） |
| `PROD_SSH_PORT` | 可选 | SSH 端口，默认 `22` |
| `PROD_APP_DIR` | 可选 | 服务器项目路径，默认 `/opt/cra-ssistant` |
| `PROD_ENV_FILE` | 可选 | 生产环境变量文件路径，留空时由 `deploy.sh` 自动探测 `/opt/cra-ssistant/.env`（回退 `infra/.env.prod`） |
| `PROD_SSH_KNOWN_HOSTS` | 可选 | 服务器 SSH 主机指纹（`ssh-keyscan -H 175.24.205.54` 输出），配置后严格防 MITM |
| `PROD_HEALTHCHECK_URL` | 可选 | 自定义公网验收 URL；留空时同时校验 `https://crassistant.com/api/v1/health` 与 `/api/v1/ready` |

---

## 7. 日常运维与回滚

### 查看服务状态与日志

```bash
cd /opt/cra-ssistant
ENV_FILE=/opt/cra-ssistant/.env docker compose --env-file .env -f infra/docker-compose.prod.yml ps
ENV_FILE=/opt/cra-ssistant/.env docker compose --env-file .env -f infra/docker-compose.prod.yml logs -f --tail=100 api worker web nginx cloudflared
```

### 应用代码快速回滚

每次运行 `./infra/deploy.sh` 时日志都会打印 `previous HEAD` 的 commit SHA，且健康发布后会记录 `infra/.last_good_image_tag`（发布失败时自动回滚至上一镜像标签）：

```bash
cd /opt/cra-ssistant
git log -n 5 --oneline

# 检出上一稳定版本并跳过 git pull / 数据库迁移重新构建启动
git checkout <PREVIOUS_COMMIT_SHA>
SKIP_GIT_PULL=1 SKIP_MIGRATE=1 ./infra/deploy.sh
```

回滚确认后，建议在 Git `main` 分支通过 `git revert` 生成正式回滚提交，然后切回 `git checkout main` 恢复自动发布。

### 数据库回滚（Neon Postgres 17）

- 若涉及不可逆结构变更，请先使用 Neon 控制台 **Instant Restore（时间点恢复）** 创建恢复分支验证数据，再切换或执行 `alembic downgrade -1`（务必先评估数据丢失风险）：
  ```bash
  ENV_FILE=/opt/cra-ssistant/.env docker compose --env-file .env -f infra/docker-compose.prod.yml \
    run --rm --no-deps api alembic downgrade -1
  ```

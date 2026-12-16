# CRA-ssistant 生产环境部署与运维手册

本文档面向运维与研发人员，说明 **CRA-ssistant** 在单机 Linux 服务器 + **Neon Postgres 17** + **Cloudflare** 环境下的首次部署、日常发布、CI/CD 自动化与应急回滚流程。

---

## 1. 生产基线与网络拓扑

| 项目 | 生产配置 |
| --- | --- |
| 生产域名 | `https://crassistant.com`（Cloudflare DNS + 代理） |
| 部署服务器 | `175.24.205.54`（Linux，Docker Engine + Docker Compose v2） |
| 服务器部署目录 | `/opt/cra-ssistant` |
| 生产编排文件 | `infra/docker-compose.prod.yml` |
| 生产环境变量文件 | `/opt/cra-ssistant/infra/.env.prod`（**仅存于服务器，严禁提交 Git**） |
| 托管数据库 | **Neon Postgres 17**（外部托管，强制 TLS） |
| 对象存储 | 腾讯云 COS（`STORAGE_PROVIDER=cos`） |
| 异步队列与 SSE | 容器内网 Redis 7（`redis:7-alpine`，不对外暴露端口） |

### 同域路由拓扑（Caddy 反向代理）

```text
Browser (HTTPS)
   │
   ▼
Cloudflare Edge (Proxied, SSL/TLS: Full (Strict))
   │ HTTPS (443)
   ▼
Caddy (infra/caddy/Caddyfile) on 175.24.205.54
   ├── /api/v1/*/events  ──▶ backend:8000 (SSE 零缓冲, flush_interval -1, 3600s 超时)
   ├── /api/*            ──▶ backend:8000 (FastAPI + Uvicorn, 180s 超时)
   └── /*                ──▶ frontend:3000 (Next.js standalone)

Internal Docker Network (app_net):
   backend / worker ──▶ redis:6379 (ARQ 任务队列 + SSE Pub/Sub)
   backend / worker ──▶ Neon Postgres 17 (TLS 外部连接)
   backend / worker ──▶ 腾讯云 COS / TextIn / 阿里云 DashScope (白名单出站)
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
   - **放行**：TCP `80`、TCP `443`、UDP `443`（HTTP/3 可选）、SSH 端口（建议限制来源 IP 或仅密钥登录）。
   - **禁止对外放行**：`3000`、`6379`、`8000`、`5432`（`docker-compose.prod.yml` 中 `backend` 和 `frontend` 仅绑定 `127.0.0.1` 供本机健康检查，`redis` 不映射到宿主机）。
3. **准备部署目录与免密 Git 拉取**：
   ```bash
   sudo mkdir -p /opt/cra-ssistant
   sudo chown -R "$USER":"$USER" /opt/cra-ssistant
   git clone <REPO_URL> /opt/cra-ssistant
   cd /opt/cra-ssistant
   git checkout main
   ```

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

## 4. Cloudflare DNS 与 SSL/TLS 设置

### 4.1 DNS 记录

在 Cloudflare 控制台 -> **DNS** -> **Records**：

| Type | Name | Content | Proxy status |
| --- | --- | --- | --- |
| `A` | `@` (`crassistant.com`) | `175.24.205.54` | Proxied（橙云） |
| `A`（可选） | `www` | `175.24.205.54` | Proxied（可配合 Redirect Rule 301 至主域） |

### 4.2 SSL/TLS（Full (Strict)）

进入 Cloudflare -> **SSL/TLS** -> **Overview**，将加密模式设为 **Full (Strict)**。源站证书提供两种方案（二选一）：

- **方案 A：Caddy 自动签发 Let's Encrypt 证书（默认，零手工配置）**
  - 确保 `infra/.env.prod` 中 `SITE_ADDRESS=crassistant.com` 与 `ACME_EMAIL` 已填写。
  - 确保服务器 80/443 端口可达；首次签发时如开启了 Cloudflare “Always Use HTTPS” 且遇到 HTTP-01 验证受阻，可临时关闭 “Always Use HTTPS” 或短暂切换为 DNS Only 完成首次签发后再开启 Proxied。
- **方案 B：Cloudflare Origin CA 证书（推荐用于长期稳定 Full (Strict)）**
  1. 在 Cloudflare -> **SSL/TLS** -> **Origin Server** 创建 Origin Certificate（有效期 15 年，覆盖 `crassistant.com` 与 `*.crassistant.com`）。
  2. 将证书与私钥写入服务器（**权限 600，已被 `.gitignore` 忽略**）：
     ```bash
     mkdir -p /opt/cra-ssistant/infra/certs
     chmod 700 /opt/cra-ssistant/infra/certs
     # 写入 origin.pem 与 origin.key，并设置 chmod 600
     ```
  3. 在 `infra/docker-compose.prod.yml` 的 `caddy.volumes` 中取消 `./certs:/etc/caddy/certs:ro` 注释，并在 `infra/caddy/Caddyfile` 中取消 `tls /etc/caddy/certs/origin.pem /etc/caddy/certs/origin.key` 注释，重启 Caddy：
     ```bash
     docker compose --env-file infra/.env.prod -f infra/docker-compose.prod.yml up -d caddy
     ```

### 4.3 SSE 与缓存建议

- Cloudflare 默认不缓存 HTML 与 `/api/*` 动态响应；建议在 **Caching -> Cache Rules** 显式为 `/api/*` 设置 **Bypass cache**，确保审核进度 SSE 流（`/api/v1/cases/*/events`）与登录鉴权接口不被边缘缓存。

---

## 5. 首次上线步骤

1. **生成生产环境变量文件**：
   ```bash
   cd /opt/cra-ssistant
   cp infra/.env.prod.example infra/.env.prod
   chmod 600 infra/.env.prod
   ```
2. **生成高强度随机密钥**并填入 `infra/.env.prod`：
   ```bash
   # 生成 JWT_SECRET_KEY
   openssl rand -base64 48

   # 生成 PII_ENCRYPTION_KEY（务必离线妥善备份；丢失将无法解密既有 PII 映射库）
   openssl rand -base64 32
   ```
3. **补全外部服务凭证**（`infra/.env.prod`）：
   - `DATABASE_URL` / `DATABASE_URL_UNPOOLED`（Neon Postgres 17）
   - `CORS_ORIGINS=https://crassistant.com`
   - `COS_REGION`、`COS_BUCKET`、`COS_SECRET_ID`、`COS_SECRET_KEY`
   - `TEXTIN_APP_ID`、`TEXTIN_SECRET_CODE`
   - `LLM_API_KEY`、`VLM_API_KEY`
4. **执行幂等发布脚本**：
   ```bash
   ./infra/deploy.sh
   ```
   脚本会自动完成：环境变量校验 → `git pull --ff-only` → 构建 `backend`/`worker`/`frontend` 生产镜像 → 启动 `redis` → 运行 `alembic upgrade head` → 滚动更新服务 → 轮询验收 `/api/v1/health`、`/api/v1/ready`（验证 Neon Postgres + Redis）与前端 `/login`。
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
- **`.github/workflows/deploy-prod.yml`**：支持手动 `workflow_dispatch` 触发，并在推送 `main` 时自动部署（若尚未配置必填 SSH Secrets，推送 `main` 时会自动跳过部署而不阻断合并；手动触发时则会明确报错提示）。

### 需要配置的 GitHub Repository Secrets

进入 GitHub 仓库 -> **Settings -> Secrets and variables -> Actions**（或 `production` Environment Secrets）：

| Secret 名称 | 是否必填 | 说明 |
| --- | --- | --- |
| `PROD_SSH_HOST` | 必填 | 生产服务器公网 IP 或主机名，例如 `175.24.205.54` |
| `PROD_SSH_USER` | 必填 | 具备 Docker 权限的部署账号，例如 `deploy` 或 `ubuntu` |
| `PROD_SSH_KEY` | 必填 | 专用部署 SSH 私钥（PEM/OpenSSH 格式，对应公钥加入服务器 `~/.ssh/authorized_keys`） |
| `PROD_SSH_PORT` | 可选 | SSH 端口，默认 `22` |
| `PROD_APP_DIR` | 可选 | 服务器项目路径，默认 `/opt/cra-ssistant` |
| `PROD_SSH_KNOWN_HOSTS` | 可选 | 服务器 SSH 主机指纹（`ssh-keyscan -H 175.24.205.54` 输出），配置后严格防 MITM |
| `PROD_HEALTHCHECK_URL` | 可选 | 发布后公网验收 URL，默认 `https://crassistant.com/api/v1/health` |

---

## 7. 日常运维与回滚

### 查看服务状态与日志

```bash
cd /opt/cra-ssistant
docker compose --env-file infra/.env.prod -f infra/docker-compose.prod.yml ps
docker compose --env-file infra/.env.prod -f infra/docker-compose.prod.yml logs -f --tail=100 backend worker frontend caddy
```

### 应用代码快速回滚

每次运行 `./infra/deploy.sh` 时日志都会打印 `previous HEAD` 的 commit SHA：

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
  docker compose --env-file infra/.env.prod -f infra/docker-compose.prod.yml \
    run --rm --no-deps backend alembic downgrade -1
  ```

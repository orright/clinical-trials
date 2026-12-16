# CRA-ssistant 生产备份、恢复、密钥与监控 Runbook（P0）

本文档面向运维与研发人员，记录截至 **2026-12-16** 的生产数据备份现状、数据库与应用机恢复步骤、密钥与配置管理原则、外部探活告警机制以及尚未完成的待办项。

> **安全提示**：本仓库为公开仓库，本文档不包含任何真实密钥、数据库连接串、密码、Token 或敏感主机凭据（仅记录对象存储桶名与路径规范以便运维与灾备切换）。文中使用 `<...>` 标注敏感凭据占位符，实际操作时请从受控路径读取。

---

## 1. 备份现状（截至 2026-12-16）

### 1.1 托管数据库（Neon Postgres）

- **部署区域**：新加坡（Singapore）。
- **套餐与 PITR 限制**：当前为 Neon 免费套餐，**PITR（时间点恢复）上限为 6 小时且无法延长**；超过 6 小时的中长期异地恢复依赖下文的生产机定时备份任务。

### 1.2 生产机定时备份（root crontab）

备份脚本统一存放在生产机 `/opt/cra-ssistant-backup/bin/`，由 `root` 用户的 crontab 调度并上传至腾讯云标准 COS 生产主桶 `cra-ssistant-1304918338`（`ap-shanghai`，自动跨地域复制至广州灾备桶 `cra-ssistant-dr-1304918338`）；备份脚本位置与上传/还原流程保持不变，桶名与保留规则以新桶配置为准：

| 调度周期 | 执行命令 | COS 目标路径（主桶 `cra-ssistant-1304918338`） | 保留周期（脚本 / COS 生命周期） | 用途说明 |
| --- | --- | --- | --- | --- |
| 每 10 分钟 | `/opt/cra-ssistant-backup/bin/backup-db.sh recent` | `backups/db/recent/cra-<UTC时间>.sql.gz.enc` | 脚本 3 天；桶当前版本 4 天 / 历史版本 2 天 | 高频数据库快照，弥补 Neon 6 小时 PITR 上限 |
| 每日 03:00（服务器本地时间 CST） | `/opt/cra-ssistant-backup/bin/backup-db.sh daily` | `backups/db/daily/cra-<UTC时间>.sql.gz.enc` | 脚本 30 天；桶当前版本 35 天 / 历史版本 2 天 | 每日数据库全量归档 |
| 每日 03:05（服务器本地时间 CST） | `/opt/cra-ssistant-backup/bin/backup-env.sh` | `backups/env/env-<UTC时间>.enc` | 脚本 30 天；桶当前版本 35 天 / 历史版本 2 天 | 生产环境配置与密钥加密归档 |

### 1.3 备份格式、加密与上传校验

- **数据库备份流水线**：
  `pg_dump --no-owner --no-privileges`（明文 SQL） → `gzip` 压缩 → `openssl enc -aes-256-cbc -pbkdf2 -salt` 对称加密。
- **加密口令文件（`backup.key`）保存位置**：
  1. 生产服务器：`/opt/cra-ssistant-backup/backup.key`（`root` 属主，权限 `600`）
  2. 主人本机：`~/.config/cra-ssistant/backup.key`（权限 `600`）
  > **关键告警**：两处口令文件均必须妥善保存；**若两处全部丢失，所有已加密的数据库与 `.env` 备份将永久无法解密**。
- **COS 凭据与完整性校验**：
  - 备份脚本从 `/opt/cra-ssistant/.env` 读取腾讯云 COS 凭据与 `COS_BUCKET`（当前指向 `cra-ssistant-1304918338`，不在脚本中硬编码）。
  - 每次上传至 COS 后，脚本均执行 `HeadObject` 校验远端对象字节数与本地加密文件一致，**校验通过后才清理本地临时文件**。

### 1.4 腾讯云 COS 存储桶配置清单（2026-12-16 已切换完成）

原桶 `lhcos-ce770-1304918338` 为轻量对象存储（LightCOS）桶，不支持版本控制、生命周期、跨地域复制与访问日志等高级桶能力。已新建标准 COS 桶并完成生产切换：生产机 `/opt/cra-ssistant/.env` 的 `COS_BUCKET` 已改为 `cra-ssistant-1304918338`（切换前原文件已备份至 `/opt/cra-ssistant/.env.bak-pre-cos-switch-20261216`），`api` 与 `worker` 容器已重建并处于 `healthy` 状态；旧 LightCOS 桶保留未删，用于紧急回滚。

#### 存储桶角色与基础属性

| 角色 | 存储桶名称 | 地域 | 类型与权限 | 关键能力配置 |
| --- | --- | --- | --- | --- |
| 生产主桶 | `cra-ssistant-1304918338` | `ap-shanghai` | 标准 COS，私有读写 | 版本控制 `Enabled`；已配置生命周期、跨地域复制与访问日志 |
| 跨地域复制目标桶（灾备） | `cra-ssistant-dr-1304918338` | `ap-guangzhou` | 标准 COS，私有读写 | 版本控制 `Enabled`；已配置与主桶一致的生命周期规则；存量对象已全量复制 |
| 访问日志桶 | `cra-ssistant-logs-1304918338` | `ap-shanghai` | 标准 COS，私有读写 | 同地域接收主桶投递至 `logs/` 前缀的访问日志，保留 **30 天** |
| 原生产旧桶（保留回滚） | `lhcos-ce770-1304918338` | — | 轻量对象存储（LightCOS） | 保留未删除，不再承接新写入，仅作紧急回滚兜底 |

#### 生命周期规则（主桶 `cra-ssistant-1304918338` 与灾备桶 `cra-ssistant-dr-1304918338` 一致）

| 对象前缀 / 规则范围 | 当前版本过期 | 历史版本过期 | 未完成分片清理 |
| --- | --- | --- | --- |
| `backups/db/recent/` | 4 天 | 2 天 | 1 天 |
| `backups/db/daily/` | 35 天 | 2 天 | 1 天 |
| `backups/env/` | 35 天 | 2 天 | 7 天 |
| `quarantine/` | 30 天 | 7 天 | 7 天 |
| `cases/` | 永久保留（不自动过期） | 30 天 | 7 天 |
| 其他前缀未完成分片（通用） | — | — | 7 天（`backups/db/` 下为 1 天） |

#### 访问日志与计费说明

- **访问日志与投递延迟**：源桶 `cra-ssistant-1304918338` 已开启访问日志并授权 CLS 服务，日志投递至同地域日志桶 `cra-ssistant-logs-1304918338` 的 `logs/` 前缀，日志桶配置 **30 天**保留周期。**访问日志投递存在一定异步延迟**，非实时落盘，排查线上访问记录或审计溯源时需预留延迟窗口。
- **计费说明**：标准 COS 采用**按量计费**（包含存储容量、API 请求次数及跨地域复制流量）。当前实际数据量与访问量很小、成本极低，但仍建议定期检查账单与生命周期过期清理情况。

---

## 2. 恢复步骤

### 2.1 下载并解密备份文件

执行解密前，先在受控工作目录设置 `umask 077`，避免明文 SQL 或 `.env` 被同机其他用户读取：

```bash
umask 077
```

**解密数据库备份（`.sql.gz.enc`）：**

```bash
# 方式 1：解密并解压为本地明文 SQL 文件
openssl enc -d -aes-256-cbc -pbkdf2 \
  -pass file:<path/to/backup.key> \
  -in <file>.sql.gz.enc \
  | gunzip > dump.sql

# 方式 2：管道直通导入（减少明文落盘）
openssl enc -d -aes-256-cbc -pbkdf2 \
  -pass file:<path/to/backup.key> \
  -in <file>.sql.gz.enc \
  | gunzip \
  | psql "postgresql://<USER>:<PASSWORD>@<NEON_DIRECT_HOST>/<TARGET_DB>?sslmode=require" -v ON_ERROR_STOP=1
```

**解密环境配置备份（`env-<UTC时间>.enc`）：**

```bash
openssl enc -d -aes-256-cbc -pbkdf2 \
  -pass file:<path/to/backup.key> \
  -in env-<UTC时间>.enc \
  -out .env.restored
chmod 600 .env.restored
```

### 2.2 数据库正式恢复（推荐 Neon 新建 Branch / 数据库）

> 备份导出时使用了 `--no-owner --no-privileges`，SQL 文件不包含角色创建与权限授予语句，可直接导入到新建的目标数据库并归属当前连接角色。

1. **在 Neon 控制台新建 Branch 或新建目标数据库**（保留原有异常库现场以便排障和事后核对，切勿直接清空或覆盖原生产库）。
2. **使用 Neon 直连（非 `-pooler`）连接串导入数据**：
   ```bash
   psql "postgresql://<USER>:<PASSWORD>@<NEON_DIRECT_HOST>/<NEW_DB>?sslmode=require" \
     -v ON_ERROR_STOP=1 \
     -f dump.sql
   # 或使用输入重定向：
   # psql "postgresql://<USER>:<PASSWORD>@<NEON_DIRECT_HOST>/<NEW_DB>?sslmode=require" -v ON_ERROR_STOP=1 < dump.sql
   ```
3. **切换数据库连接并重启应用服务**：
   - 将生产环境文件中的 `DATABASE_URL`（以及 `DATABASE_URL_UNPOOLED`，如有）指向新库连接串；
   - 重启 `backend`（`api`）与 `worker` 容器。
4. **恢复验收**：
   - 执行 `alembic current` 确认当前数据库迁移版本与上线代码一致；
   - 查询关键业务表行数（`alembic_version`、`tenants`、`users`、`studies`、`screening_cases`、`case_documents`、`assessment_runs`、`audit_logs`）核对完整性；
   - 验证 `https://crassistant.com/api/v1/ready` 返回 HTTP 200，并登录检查核心页面读取正常。
5. **清理现场临时文件**：确认验收通过后，删除本地临时明文 `dump.sql`（如 `rm -f dump.sql`）。

### 2.3 还原演练记录（2026-12-16 已执行）

> **演练性质说明**：本次为**简化演练**（在同服务器临时库执行，验证备份下载、AES-256-CBC 解密、SQL 导入与核心表行数一致性）。如遇真实故障需生产切换，请严格按上文 **2.2 节（Neon 新建 Branch/数据库）** 执行。

- **演练日期**：2026-12-16
- **演练流程**：
  1. 从腾讯云 COS `backups/db/daily/` 下载最新一份每日全量备份。
  2. 使用 `backup.key` 执行 `openssl enc -d -aes-256-cbc -pbkdf2` 解密并 `gunzip` 解压。
  3. 还原至临时数据库 `restore_drill`。
  4. 逐表核对以下 8 张核心表的记录行数，与生产库完全一致：
     - `alembic_version`
     - `tenants`
     - `users`
     - `studies`
     - `screening_cases`
     - `case_documents`
     - `assessment_runs`
     - `audit_logs`
  5. 核对通过后删除临时库 `restore_drill` 及本地解密临时文件。

### 2.4 应用机重建（整机故障 / 迁移）

1. **初始化新服务器**：
   - 安装 Docker Engine、Docker Compose v2、`git`、`curl`、`openssl`。
   - 配置安全组/防火墙（仅开放必要入口端口，禁止对外暴露内部数据库/Redis/应用端口）。
2. **拉取代码仓库**：
   ```bash
   sudo mkdir -p /opt/cra-ssistant
   git clone <REPO_URL> /opt/cra-ssistant
   cd /opt/cra-ssistant
   git checkout main
   ```
3. **恢复生产环境变量文件**：
   - 从 COS 主桶 `cra-ssistant-1304918338`（上海地域异常时可从广州灾备桶 `cra-ssistant-dr-1304918338` 获取）的 `backups/env/env-<UTC时间>.enc` 下载最新加密备份；
   - 使用 `backup.key` 解密恢复至目标编排所需的环境文件路径（标准部署路径为 `/opt/cra-ssistant/infra/.env.prod`，现网旧编排路径为 `/opt/cra-ssistant/.env`），并设置 `chmod 600`。
4. **部署启动与验收**：
   - 按 `README.md`、`docs/production-deployment.md` 与 `infra/deploy.sh` 执行部署，并使用 `https://crassistant.com/api/v1/ready`（要求 HTTP 200）及 `https://crassistant.com/login` 验收。
   - **重要现状差异提示**：现网生产机当前实际运行的是旧版 **`nginx + cloudflared`** Docker Compose 编排（容器包含 `cra-ssistant-api-1`、`cra-ssistant-worker-1`、`cra-ssistant-web-1`、`cra-ssistant-nginx-1`、`cra-ssistant-cloudflared-1`、`cra-ssistant-redis-1`、`cra-ssistant-postgres-1`），与仓库中的 `infra/docker-compose.prod.yml`（Caddy 反代方案）存在差异，待后续统一。**在尚未完成统一迁移前，重建应用机须按现网实际使用的 Compose 编排启动**。
5. **恢复定时备份任务**：
   - 重新部署 `/opt/cra-ssistant-backup/bin/` 脚本与 `/opt/cra-ssistant-backup/backup.key`（权限 `600`），配置 root crontab（`recent` / `daily` / `env`），并手动触发校验一次上传成功。

### 2.5 COS 存储桶紧急回滚（回退至旧 LightCOS 桶）

原轻量对象存储桶 `lhcos-ce770-1304918338` 仍完整保留未删除，切换前的环境配置已留存于 `/opt/cra-ssistant/.env.bak-pre-cos-switch-20261216`。如新标准 COS 桶 `cra-ssistant-1304918338` 出现异常需紧急回滚，仅需改回 `.env` 中的 `COS_BUCKET` 并重建 `api` / `worker`：

1. **修改生产环境变量**：
   - 编辑 `/opt/cra-ssistant/.env`（保持权限 `600`），将 `COS_BUCKET` 改回 `lhcos-ce770-1304918338`（可与 `/opt/cra-ssistant/.env.bak-pre-cos-switch-20261216` 对照确认其余配置不变）。
2. **重建 `api` 与 `worker` 容器**：
   - 按现网实际使用的 Compose 编排强制重建并重启 `api`、`worker` 容器（例如 `docker compose up -d --force-recreate api worker`），确认两者均恢复 `Up (healthy)`。
3. **回滚验收与注意事项**：
   - 验证 `https://crassistant.com/api/v1/ready` 返回 HTTP 200，抽检已有文件预览与下载正常；
   - 注意：切回旧桶后，切换窗口期间写入新桶 `cra-ssistant-1304918338` 的新增对象需单独评估补同步，且旧 LightCOS 桶不具备版本控制、跨地域复制与访问日志能力，仅作临时应急回退使用。

---

## 3. 密钥与配置备份、丢失处理与轮换

### 3.1 密钥与环境配置存放现状

- 生产机实际环境文件路径：`/opt/cra-ssistant/.env`（`root` 属主，权限 `600`），包含 `PII_ENCRYPTION_KEY`、`JWT_SECRET_KEY`、腾讯云 COS 凭据（`COS_BUCKET=cra-ssistant-1304918338`）、`DATABASE_URL` 等关键配置；COS 切换前留存备份 `/opt/cra-ssistant/.env.bak-pre-cos-switch-20261216`。
- 加密副本每日 03:05（CST）自动上传至 COS 主桶 `cra-ssistant-1304918338`（并跨地域复制至 `cra-ssistant-dr-1304918338`）的 `backups/env/env-<UTC时间>.enc`（脚本保留 30 天；桶生命周期当前版本 35 天、历史版本 2 天），解密依赖 `backup.key`。

### 3.2 密钥丢失或损坏应急原则

1. **先暂停服务并保留现场**：
   - 立即停止 `api` 与 `worker` 服务，保留当前数据库状态、现有容器配置与 COS 备份文件。
   - **严禁使用空值或新生成的随机密钥直接覆盖配置并重启写入**，以免出现新旧密钥混用导致的数据损坏。
2. **按密钥类型评估影响与处置**：
   - **`PII_ENCRYPTION_KEY`**：用于加解密 `pii_vault_entries` 中的受试者 PII 映射数据。**该密钥一旦彻底丢失（且所有 `.env` 备份或 `backup.key` 均无法恢复），历史 `pii_vault_entries` 数据将无法解密**。应优先从 COS `backups/env/` 结合 `backup.key` 恢复原密钥。
   - **`JWT_SECRET_KEY`**：仅用于签发和校验用户会话 JWT。丢失或更换后**只会导致现有在线登录态失效**（用户重新登录即可），不影响数据库持久化业务数据。
   - **COS 凭据 / `DATABASE_URL` / 第三方 API Key**：可在对应云平台控制台重新生成或轮换凭据，更新环境文件（保持 `chmod 600`）并重启服务后验证。
3. **后续轮换能力规划（P1-c）**：
   - 后续 P1-c 将引入 `PII_ENCRYPTION_KEYS` 多版本密钥支持与离线重加密轮换脚本，实现 `PII_ENCRYPTION_KEY` 的平滑无损轮换；上线后将同步更新本节操作步骤。

---

## 4. 外部探活与告警监控

生产可用性与主机健康监控由 GitHub Actions 工作流 `.github/workflows/uptime.yml` 承担：

- **执行频率**：`schedule` 每 **15 分钟**（`*/15 * * * *`）自动执行一次，同时支持在 GitHub Actions 页面手动触发 `workflow_dispatch`。
- **检查项（全部执行并统一汇总，不因单项失败跳过其余检查）**：
  1. **公网 HTTP 探活**：检查 `https://crassistant.com/login` 与 `https://crassistant.com/api/v1/ready`（`curl -fsS --max-time 15`，要求返回 HTTP 200）。
  2. **生产机 SSH 健康检查**：
     - SSH 连通性（连接失败视为异常）；
     - 根分区磁盘使用率（`df -P /`）≤ 85%；
     - 核心 Docker 容器状态（`sudo -n docker ps --format '{{.Names}}|{{.Status}}'`）：要求以下 7 个容器均存在、状态包含 `Up` 且不包含 `unhealthy`：
       - `cra-ssistant-api-1`
       - `cra-ssistant-worker-1`
       - `cra-ssistant-web-1`
       - `cra-ssistant-nginx-1`
       - `cra-ssistant-cloudflared-1`
       - `cra-ssistant-redis-1`
       - `cra-ssistant-postgres-1`
  3. **TLS 证书有效期**：检查 `crassistant.com:443` 服务端证书 `notAfter`，剩余有效期 **< 14 天**视为失败。
- **告警与恢复闭环**：
  - **触发告警**：任一检查失败时，工作流自动确保仓库标签 `ops-alert` 存在；若当前没有 open 状态的 `ops-alert` Issue，则自动创建标题为 `[prod-alert] crassistant.com 可用性/主机检查失败` 的 Issue（标签 `ops-alert`，指派 `orright`，触发 GitHub 邮件告警）；若已存在 open 的 `ops-alert` Issue，则在其下追加一条含 UTC 时间与各项 PASS/FAIL 摘要的评论（不泄露任何敏感信息）。工作流本身以失败状态结束。
  - **自动恢复关闭**：当全部检查项恢复通过且存在 open 状态的 `ops-alert` Issue 时，自动追加“已恢复（UTC 时间）+ 检查摘要”评论并关闭该 Issue。
- **所需仓库 Secrets**：
  - 必填（已配置）：`PROD_SSH_HOST`、`PROD_SSH_USER`、`PROD_SSH_KEY`
  - 可选：`PROD_SSH_PORT`（非默认 22 端口时配置）、`PROD_SSH_KNOWN_HOSTS`（固定主机公钥指纹，可选）
- **已知限制**：
  - GitHub Actions 定时任务（`schedule`）在平台高负载时段可能出现数分钟延迟，属于外部兜底探活，不等价于秒级 APM 监控。
  - SSH 主机检查依赖 GitHub Hosted Runner 能访问生产机 SSH 端口；如后续收紧防火墙白名单需同步调整探活方案。

---

## 5. 待办事项与完成状态

以下列出 P0 加固清单的当前状态（未勾选项目尚未落地，切勿视为已完成）：

- [x] **腾讯云 COS 存储桶合规与容灾加固**（2026-12-16 已完成标准 COS 切换与配置，详见 1.4 节）：
  - [x] 新建标准 COS 生产主桶 `cra-ssistant-1304918338`（`ap-shanghai`，私有读写）并开启版本控制（Versioning `Enabled`）；
  - [x] 配置生命周期规则（`backups/db/recent/` 当前 4 天/历史 2 天、`backups/db/daily/` 与 `backups/env/` 当前 35 天/历史 2 天、`quarantine/` 当前 30 天/历史 7 天、`cases/` 历史 30 天、未完成分片 7 天 / `backups/db/` 为 1 天）；
  - [x] 开启跨地域复制（CRR）至广州灾备桶 `cra-ssistant-dr-1304918338`（`ap-guangzhou`，版本控制 `Enabled`，相同生命周期规则，存量已全量复制）；
  - [x] 开启访问日志并授权 CLS 服务，投递至同地域日志桶 `cra-ssistant-logs-1304918338` 的 `logs/` 前缀（保留 30 天）。
- [ ] **Neon Postgres 延长 PITR 窗口**：当前免费套餐 PITR 上限 6 小时，延长需升级 Neon 付费套餐。
- [ ] **统一生产 Docker Compose 编排**：收口现网 `nginx + cloudflared` Compose 与仓库 `infra/docker-compose.prod.yml`（Caddy）之间的差异，并在统一后同步更新本 Runbook 及 `.github/workflows/uptime.yml` 的核心容器清单。
- [ ] **PII 主密钥多版本与轮换机制（P1-c）**：实现 `PII_ENCRYPTION_KEYS` 多版本支持与轮换脚本后补齐第 3 节轮换操作步骤。

# CRA-ssistant — 临床试验受试者入组审核系统

面向临床试验申办方、CRO 监查员（CRA）与研究中心协调员（CRC）的受试者入组审核与质控平台。支持扫描 PDF / 拍照化验单自动摄取、云端零留存 OCR/VLM 解析、PII 脱敏网关保护、确定性临床指标计算、两阶段入排审核、扫描原稿与 OCR 文本左右对照复核，以及 PDF / Markdown / JSON 正式归档报告导出。

## 核心架构

- **后端（`backend/`）**：Python 3.12 + FastAPI + SQLAlchemy (Async) + PostgreSQL 17 + Redis 7 + ARQ
  - `app/auth/`：JWT + Refresh Token 轮换、账号锁定、四级作用域（Org / Study / Site + `unredacted_pii_view`）鉴权、机构与成员管理
  - `app/projects/`：试验项目、参研中心、角色授权与不可变版本化入排标准（支持《入组审核评估表.json》导入）
  - `app/cases/`：隔离区上传校验、两阶段物理彻底删除、受控原件单页扫描渲染与 SSE 实时进度流
  - `app/ingestion/`：魔数校验、EXIF 剥离、废页/重复页过滤、翻拍滚动重叠去重、腾讯云 COS / S3 存储与 TextIn + VLM 容错流水线
  - `app/privacy/`：派生人口学提取、跨文档身份矛盾检测、PII 脱敏网关、AES-256-GCM 映射库与合规端点白名单
  - `app/workflow_engine/`：两阶段原生 Python 入排审核引擎、确定性医学计算器（精确年龄、时间窗、ULN、Bedside Schwartz eGFR、合并用药别名）、并发四路批次推理与 `Run v2` 人工改判智能继承
  - `app/reports/`：严格零 PHI 报告生成引擎（WeasyPrint + Noto CJK / ReportLab 中文 A4 PDF、Markdown、JSON）
  - `app/audit/`：数据库级触发器保护的只追加（Append-Only）审计日志
- **前端（`frontend/`）**：Next.js App Router + React 19 + TypeScript + Tailwind CSS v4
  - 机构管理（`/org`）、项目管理与标准版本（`/studies`）、受试者筛查矩阵（`/cases`）、原稿与文本对照复核工作台（`/cases/[caseId]`）、在线报告中心（`/reports`）、审计中心（`/audit`）
- **基础设施（`infra/`）**：Docker Compose（PostgreSQL / Redis / 本地 S3 / Nginx SSE 零缓冲配置）

## 快速启动（本地开发）

1. **配置环境变量**（切勿提交 `.env` 到 Git）：
   ```bash
   cp .env.example .env
   # 按需填写 COS / TextIn / 阿里云 Qwen API Key
   ```
2. **启动基础依赖**：
   ```bash
   docker compose -f infra/docker-compose.yml up -d postgres redis s3
   ```
3. **初始化数据库与后端服务**：
   ```bash
   cd backend
   uv sync
   uv run alembic upgrade head
   uv run python -m app.seed
   uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload --timeout-graceful-shutdown 3
   ```
4. **启动前端工作台**：
   ```bash
   cd frontend
   pnpm install
   pnpm dev --port 3000
   ```

访问 http://localhost:3000/login 即可进入系统（本地种子测试账号密码见后端 `app/seed.py`）。

## 质量门禁

```bash
# 后端
cd backend && uv run ruff format --check app tests && uv run ruff check app tests && uv run pyright && uv run pytest -v

# 前端
cd frontend && pnpm typecheck && pnpm lint && pnpm build

# 基础设施校验
docker compose -f infra/docker-compose.yml config -q
```

> **安全与合规提示**：本仓库严禁提交任何 `.env` 密钥或真实患者临床病历原件（所有测试均使用合成虚拟数据）。系统仅作临床资料核查辅助，最终受试者入组资格须由主要研究者（PI）确认并签批。

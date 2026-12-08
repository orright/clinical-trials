# CRA-ssistant 开发约定

本项目为临床试验受试者入组审核系统（Monorepo：Python 3.12 FastAPI + PostgreSQL + Redis + ARQ 后端 / Next.js React TypeScript 前端），主规格见 [docs/SPEC-001-enrollment-screening-system.md](docs/SPEC-001-enrollment-screening-system.md)，Dify 映射见 [docs/DIFY-MAPPING.md](docs/DIFY-MAPPING.md)。

## oil-dev 开发约定

### 仓库分层与目录边界
- `backend/app/auth/`：认证与四级作用域（Org/Study/Site + `unredacted_pii_view`）鉴权。
- `backend/app/projects/`：试验项目、研究中心与不可变版本化入排标准。
- `backend/app/cases/`：三层正交状态机（文档解析、审核轮次快照、案例复核流转）、隔离区上传与两阶段删除。
- `backend/app/ingestion/`：文件魔数校验、废页/重复页过滤、云端零留存 OCR/VLM 适配器与翻拍重叠去重。
- `backend/app/privacy/`：派生特征提取、PII 脱敏网关、AES-256-GCM 映射表与合规端点白名单。
- `backend/app/workflow_engine/`：原生 Python 两阶段审核引擎与确定性临床计算工具。
- `backend/app/reports/`：PDF（WeasyPrint + 内嵌中文字体）与 Markdown/JSON 报告渲染。
- `backend/app/audit/`：只追加（Append-Only）审计日志。
- `frontend/src/`：Next.js App Router 工作台前端。
- `infra/`：Docker Compose、PostgreSQL/Redis/MinIO 与 Nginx SSE 零缓冲配置。

### 高风险目录（改动须升级评估与独立审查）
- `backend/app/auth/`
- `backend/app/privacy/`
- `backend/app/cases/`
- `backend/app/audit/`
- `backend/alembic/versions/`
- `infra/`

### 禁改目录
- 无（自动化生成目录如 `frontend/.next/`、`backend/.venv/`、`node_modules/` 严禁提交）。

### 文件上限
- 单代码文件软上限：**500 行**。目标文件超过上限且新增独立逻辑时，优先拆出职责单一的子模块，不在巨文件末尾继续堆叠。

### 重构建触发目录
- `backend/Dockerfile`、`backend/pyproject.toml`、`backend/uv.lock`
- `frontend/Dockerfile`、`frontend/package.json`、`frontend/pnpm-lock.yaml`
- `infra/docker-compose.yml`

### 局部快测命令（实现子模块后秒级验证）
- 后端单测：`cd backend && uv run pytest {target}`
- 后端静态检查：`cd backend && uv run ruff check app tests && uv run pyright`
- 前端检查：`cd frontend && pnpm typecheck && pnpm lint`

### 合并前全量门禁命令（每阶段合并主干前统一跑一次）
- 后端全量：`cd backend && uv run ruff check app tests && uv run pyright && uv run pytest`
- 前端构建：`cd frontend && pnpm typecheck && pnpm lint && pnpm build`
- 基础设施校验：`docker compose -f infra/docker-compose.yml config -q`

### 安全、隐私与测试隔离红线
1. **零硬编码密钥**：数据库密码、JWT 密钥、PII 加密主密钥、S3/COS 凭证、OCR/LLM API Key 一律由环境变量注入。
2. **禁止打印 PHI/PII**：任何日志、报错堆栈、导出报告与提交到 Git 的测试夹具中严禁出现真实患者姓名、身份证号或真实病历原件（测试一律使用合成虚拟数据）。
3. **测试严格隔离**：单元测试禁止访问真实公网 API（TextIn/VLM/LLM/COS）、禁止读写用户真实配置目录。
4. **临床极性红线**：模型与工具只输出客观 `condition_match`，业务入组影响 `eligibility_impact` 必须由后端代码按 `criterion_type` 确定性映射。

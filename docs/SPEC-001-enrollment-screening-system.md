# 临床试验入组审核系统（CRA-ssistant）L3 里程碑设计规格

- **文档编号**：SPEC-001（已过独立只读内审，并已结合用户拍板决策、Dify 工作流与 3 份真实原始 PDF 完成定稿修订）
- **复杂度级别**：L3（0→1 多子系统架构、公网多租户安全、多模态文档解析与异步审核链路）
- **当前状态**：架构与路线已拍板，待用户确认后启动 M0 工程初始化
- **关联映射文档**：[DIFY-MAPPING.md](./DIFY-MAPPING.md)（已冻结 Dify 节点映射与 41 页真实病历适配规则；唯一待补充输入为 `入组审核评估表.json` 样本结构，不阻塞 M0–M2）

---

## 1. 产品目标与外部可见变化

本系统面向临床试验申办方、CRO 机构的监查员（CRA / 医学审阅）及研究中心协调员（CRC），用于将待入组受试者的混合临床资料（扫描 PDF、拍照化验单、影像/病理报告、出院小结、电子文档等）自动化解析、对照试验方案入排标准逐条核查、支持人工溯源复核，并输出可归档的《入组审核评估报告》。

### 1.1 角色与数据可见边界

数据库层严格按「组织（Org）→ 试验项目（Study）→ 研究中心（Site）→ 受试者筛查案例（Case）」四级强隔离，并单独设置 **`unredacted_pii_view`（查看未脱敏原件权限）**：

| 角色 | 能做什么 | 看不见/不能做什么 |
| --- | --- | --- |
| **系统/项目管理员（Admin / PM）** | 管理试验项目与研究中心、分配成员与权限、维护并发布试验方案入排标准版本、配置脱敏策略与案例更正审批 | 跨组织不可见；无显式授权不可解密患者 PII 原文 |
| **研究中心录入员（CRC）** | 在所属中心建档（仅以筛选号标识）、上传/补传患者资料、查看解析进度与补材待办、下载已定稿报告；默认拥有本中心 `unredacted_pii_view` | 看不到同项目其他中心任何受试者；不能定稿审核报告 |
| **临床监查员 / 医学审阅（CRA / Reviewer）** | 查看授权中心案例、在双栏工作台逐条复核与改判、写医学批注、退回补材、定稿与导出报告；远程审阅默认仅看脱敏文本，现场 CRA 按项目授权决定是否开通原件可见 | 不能修改已发布的入排标准；不能删除审计记录 |
| **只读审计员（Auditor）** | 浏览授权项目下的定稿评估报告、复核留痕与只追加审计日志 | 永久禁止 `unredacted_pii_view`；不能上传、改判或修改配置 |

### 1.2 端到端业务流程（用户可见体验）

1. **配置试验与锁定入排标准**：管理员创建试验项目与研究中心，录入或导入入选/排除标准（I/E Criteria，支持后续映射用户的 Dify 工作流规则），并为每条标准标注证据策略（如“必须有客观检验/影像报告”或“既往史未见阳性记录则待 PI 问诊确认”），校准后发布只读版本（如 `v1.0`）。
2. **建档与混合资料上传**：CRC 选择所属中心，填写受试者筛选号（Screening ID，如 `S01-0012`）、筛选基准日期（Screening Date）以及可选的知情同意签署日（`icf_date`）与预计首次给药日（`planned_dosing_date`），批量拖入扫描 PDF、拍照化验单或电子文档。前端直传对象存储隔离区，校验通过后入库并实时推送解析进度。
3. **自动解析、废页过滤、身份/矛盾核查与合规脱敏**：
   - 后台异步执行文档逐页质检，自动过滤误拍废页（如误拍键盘、纯白过曝糊片）与重复连拍页（前端折叠留痕可人工恢复）；通过**已签署零留存合规协议的云端 OCR（主通道 TextIn）+ 云端 VLM（心电图/流式图/低置信度与浮窗遮挡页兜底）**提取带页码的文本与双栏检验表格，并对医院 EMR/医嘱单翻拍造成的相邻页滚动重叠内容做去重拼接。
   - 自动抽取患者人口学特征、**知情同意（ICF）签署核验**、诊断、检验时间线、器械检查与**医嘱/合并用药时间线**；交叉比对各文档身份信息——区分“疑似混入他人病历（红色告警）”与“单页笔误/年龄口径差异（源文档矛盾提示，供 CRA 发 Query）”；按项目策略在送入主推理大模型前执行 PII 脱敏网关保护。
4. **逐条入排初审与无歧义结论输出**：系统先汇总患者的「结构化临床事实时间线」，再对照锁定版本的入排标准逐条评估。**系统严格区分“客观条文匹配”与“业务入组影响”**，前端与报告统一展示无歧义标签：
   - 入选标准：`符合入选` / `不符合入选` / `信息不足` / `待人工确认` / `不适用`
   - 排除标准：`未触发排除` / `触发排除` / `未见阳性记录（待 PI 问诊确认）` / `信息不足` / `待人工确认` / `不适用`
   - 每条客观判断均附带**原文摘录、来源文件名、页码及关键数值/时间窗计算明细**；需要客观报告的条目若缺少有效原文依据，自动降级为 `待人工确认`。
5. **双栏人工复核与多轮补材协作**：CRA 打开双栏工作台，点击右侧任一证据引用，左侧自动精准跳转到对应文档与页码（有 `bbox` 坐标时叠加高亮框；无原件查看权限时左侧展示对应页脱敏文本与摘录）。CRA 可逐条确认/改判、写批注或勾选缺项退回补材。CRC 补传新文件后发起新一轮审核（`Run v2`），系统仅在底层证据哈希与 AI 结论均未变动时才允许一键继承上一轮人工改判，凡底层事实变化强制标记“需重新复核”。
6. **评估报告定稿与导出**：CRA 定稿后一键导出《临床试验受试者入组审核评估报告》（首期支持 **PDF + Markdown/JSON**），严格仅使用受试者筛选号，包含：总体初筛结论（`初筛符合方案标准 / 存在疑似排除项 / 关键资料缺失（待补材）`）、入排逐条核对表、缺失材料与数值冲突清单、证据页码索引、复核签批与时间戳，以及 GCP 合规免责声明（“本报告仅供 CRA/CRC 资料核查辅助，最终入组资格须由主要研究者 PI 确认”）。已定稿案例不可原地修改，确需更正时走授权“修订重开（Amendment）”生成新版本并关联历史快照。

---

## 2. 系统架构、目录规划与 Dify 衔接方案

当前工作区 `/Users/yurong/Documents/projects/cra-ssistant` 为空目录，本机已核实具备 `uv`（Python 3.12）、`node`、`pnpm`、`docker`。结合已拍板的**方案 A（原生 Python 编排）**与**零留存云端 OCR/VLM API 路线**，首期无需自建重型 GPU OCR 容器，后端精简为轻量 `api` 与原生异步 `worker` 两个核心服务，解析与模型能力均通过可插拔适配器接入。

### 2.1 仓库目录与模块职责

- `backend/`（Python 3.12 + `uv` + FastAPI + SQLAlchemy 2.0 + Alembic + PostgreSQL + Redis + **ARQ** 异步队列）：
  - `backend/app/auth/`：Argon2id 密码哈希、短效 Access Token + HttpOnly Refresh Token、四级作用域（Org/Study/Site）与 `unredacted_pii_view` 权限守卫。
  - `backend/app/projects/`：组织、试验项目、研究中心、成员授权及版本化入排标准（`CriteriaVersion`；支持从 `入组审核评估表.json` 导入并兼容可选评分权重字段，首期采用 `code / type / text / evidence_policy / score_weight / sort_order / metadata_jsonb` 可扩展结构）。
  - `backend/app/cases/`：三层正交状态机（文档解析状态、审核轮次快照、案例复核与修订流转）、S3 兼容存储（腾讯云 COS / 阿里云 OSS / 本地 MinIO）隔离区预签名上传校验、SSE 实时进度推送与两阶段彻底删除。
  - `backend/app/ingestion/`：文件魔数/加密 PDF/页数校验、`pypdfium2` 逐页流式处理、**误拍废页与重复连拍页过滤器**、可插拔云端解析适配器（`textin` 主通道 + `vlm` 视觉兜底通道）、**翻拍相邻页滚动重叠去重器**与跨文档身份/源数据矛盾核查。
  - `backend/app/privacy/`：派生特征提取（精确年龄岁/月、性别、身份指纹）+ PII 脱敏网关（送主推理 LLM 前可按项目开关脱敏姓名/监护人/住院号/病案号，保留筛选号）+ 加密映射表（AES-256-GCM）+ 零留存合规端点白名单与审计记录。
  - `backend/app/workflow_engine/`：**原生 Python 审核引擎层**（按 [DIFY-MAPPING.md](./DIFY-MAPPING.md) 移植自 `临床入组审核专家-V2.1`），包含两阶段 Token 预算编排（先文档级临床事实+ICF+医嘱抽取，再分批调用 `qwen3.6-plus` 等兼容 OpenAI 接口模型评估标准）、确定性临床工具函数（时间窗日期差、精确年龄计算、ULN 倍数与常见单位换算）以及无证据降级后置校验器。
  - `backend/app/reports/`：报告渲染模块（单一 HTML 模板 + WeasyPrint 输出 PDF，内嵌开源中文字体；同步输出 Markdown/JSON，覆盖患者画像、ICF 核验、纳入/排除逐条核对与可选分值、源文档矛盾与缺失清单、GCP 免责声明）。
  - `backend/app/audit/`：只追加（Append-Only）审计日志，覆盖登录、文件读取/下载、标准发布、合规端点配置、模型运行、人工改判、定稿导出、修订重开与彻底删除回执。
- `frontend/`（Next.js App Router + React + TypeScript + `pnpm` + Tailwind CSS）：
  - `frontend/src/app/(auth)/`：登录、改密与会话续期。
  - `frontend/src/app/studies/`：单组织多项目多中心管理（底层保留多组织隔离）、入排标准版本编辑/JSON 导入与发布。
  - `frontend/src/app/cases/`：受试者筛选看板、隔离区拖拽上传、基于 `fetch` 流式读取的鉴权 SSE 解析/审核进度条（含过滤废页折叠提示）。
  - `frontend/src/components/review-workbench/`：双栏复核工作台（左侧文档+页码精准跳转查看器与权限感知脱敏文本视图；右侧无歧义入排结论、改判、批注、轮次对比与跨文档身份/源数据矛盾告警）。
  - `frontend/src/components/reports/`：在线报告预览、缺项清单与 PDF/Markdown 导出。
- `infra/`：Docker Compose（`api`、`worker`、`web`、`postgres`、`redis`、`minio` 本地开发存储）、Nginx/Caddy TLS 与 SSE 零缓冲配置、S3/COS 独立公网端点与 CORS 配置。
- `docs/`：设计规格、`DIFY-MAPPING.md` 与运维部署指南。

### 2.2 Dify 工作流衔接结论（已拍板：方案 A 原生 Python 移植）

- 已核对用户提供的 `临床入组审核专家-V2.1`（详见 [DIFY-MAPPING.md](./DIFY-MAPPING.md)）：原工作流无 RAG 知识库与 Code 沙箱依赖，仅使用腾讯云 COS + TextIn PDF 解析 + `qwen3.6-plus` 推理，极适合**方案 A 原生移植**。
- 相比原 Dify 流程，原生 Python 引擎直接消除了“用 DeepSeek-V3 解析 COS 返回 URL”“串行迭代遇单错全挂”“41 页未去重原文硬塞单次 Prompt”三处生产隐患，并补齐了废页过滤、翻拍重叠去重、确定性数值校验、客观匹配与极性解耦以及双栏页码溯源。
- **M0–M2 零阻塞开工**：在收到 `入组审核评估表.json` 样本结构前，M0 基座、M1 认证权限与极简标准管理、M2 隔离区直传与 TextIn/VLM 混合解析流水线均可直接落地；收到评估表 JSON 后立即完成导入解析器与 M3 审核引擎联调。

### 2.3 本期明确不做（Out of Scope，防首期范围膨胀）

- **不对接医院 HIS / EMR / EDC 系统 API**（仅文件上传与报告导出）。
- **不做临床医学诊断或替代研究者（PI）做最终入组决策**。
- **不自研或微调医学 OCR / 大模型**（通过独立服务适配器调用成熟开源或合规商业能力）。
- **不做一页多化验单的 CV 图像自动物理切片**（首期由 OCR 块文本 + LLM 按抬头与检验日期分组抽取，复杂拼拍图提示人工核对）。
- **不做强制像素级 `bbox` 框选与原件/像素打码图切换查看器**（首期必达“文档+页码精准跳转 + 原文摘录”，有 `bbox` 时渐进画框；无原件权限角色查看脱敏文本页）。
- **首期不做 Word（`.docx`）报告模板与重型多组织 SaaS 账单/配额管理 UI**（首期交付 PDF + Markdown/JSON 报告；底层保持四级强隔离，管理端先做单组织多项目多中心极简页，留存清理先提供定时任务与 CLI）。
- **不做通用临床规则 DSL 引擎**（首期只内置日期时间窗差、年龄计算、ULN 倍数与常见单位换算 3 类确定性 Python 工具函数）。
- **不做移动原生 App、司法级 CA 电子签名与跨试验患者自动匹配推荐**。

---

## 3. 核心数据契约、关键取舍与高风险边界

### 3.1 无歧义入排审核输出契约（消除排除标准极性歧义）

模型与确定性工具**只输出客观条文匹配 `condition_match`**，最终业务影响 `eligibility_impact` 由后端代码按 `criterion_type` 确定性计算，杜绝双重否定误判：

```json
{
  "criterion_id": "EXC-04",
  "criterion_type": "exclusion",
  "evidence_policy": "must_have_objective_record",
  "criterion_text": "筛选前14天内丙氨酸氨基转移酶(ALT) > 2.5 × ULN",
  "condition_match": "matched",
  "eligibility_impact": "excluded_fail",
  "impact_label_zh": "触发排除",
  "deterministic_check": {
    "rule_type": "lab_uln_window",
    "anchor_date_type": "screening_date",
    "lab_name": "ALT",
    "observed_latest": { "value": 98.0, "unit": "U/L", "ref_upper": 40.0, "uln_ratio": 2.45, "exam_date": "2026-12-05" },
    "observed_worst": { "value": 135.0, "unit": "U/L", "ref_upper": 40.0, "uln_ratio": 3.38, "exam_date": "2026-11-28" },
    "window_days": 14,
    "has_conflict_within_window": true
  },
  "evidences": [
    {
      "document_id": "doc_8821",
      "file_name": "肝功能生化报告.jpg",
      "page": 1,
      "quote": "谷丙转氨酶(ALT): 135 U/L (参考值 0-40) 检验日期: 2026-11-28",
      "bbox": null
    }
  ],
  "reasoning": "筛选前14天内出现2次ALT记录：11月28日为135 U/L（3.38×ULN，超限），12月5日复查为98 U/L（2.45×ULN）；按窗口内最差值判定触发排除标准，同时标注组内数值变动请CRA核对。",
  "human_verdict": null,
  "human_note": null
}
```

- **客观匹配 → 业务影响确定性映射表**：
  - `inclusion + matched` → `eligible_pass`（符合入选）；`inclusion + not_matched` → `ineligible_fail`（不符合入选）
  - `exclusion + matched` → `excluded_fail`（触发排除）；`exclusion + not_matched` → `exclusion_cleared`（未触发排除）
  - 针对 `evidence_policy = negative_if_unmentioned_pending_pi` 的排除项（如药物过敏史、既往临床试验史），病历未见阳性记载时输出 `no_positive_evidence_found`（未见阳性记录，待 PI 问诊确认），避免大面积误报 `uncertain`。

### 3.2 三层正交状态机、并发防重与失败恢复

彻底解耦文档上传解析、AI 审核轮次与案例复核状态，避免 CRC 补传资料打断 CRA 正在进行的复核：

1. **`Document.parse_status`**（单文件级）：`uploading → verifying → parsing → parsed | failed | cancelled`
2. **`AssessmentRun.status`**（不可变审核轮次，冻结 `document_ids` 与 `criteria_version_id` 快照）：`queued → running → completed | failed | cancelled`
3. **`Case.workflow_status`**（纯人工业务流转，带 `active_run_id` 与乐观锁 `version`）：`open → need_more_info → finalized → amended`

- **并发防重（真有效锁）**：发起审核前先在事务中行锁父表 `SELECT id FROM cases WHERE id = :id FOR UPDATE`，并配 PostgreSQL 部分唯一索引 `CREATE UNIQUE INDEX uq_active_run ON assessment_runs (case_id) WHERE status IN ('queued', 'running')`，从数据库层杜绝并发双击创建双任务。
- **多轮次人工改判防误覆盖**：CRC 补传文件触发 `Run v2` 时，仅当某条标准的“关联证据哈希 + AI 客观结论”与 `v1` 完全一致时，才允许一键继承 `v1` 的人工改判；凡底层事实变动，强制标为 `needs_re_review`，防止旧改判静默盖住新出现的排除项。
- **中途取消与看门狗恢复**：取消任务写 Redis 取消令牌，Worker 在每页解析/每批评估边界检查并安全退出，只变更对应 `Document` 或 `AssessmentRun` 状态，绝不覆盖 `Case.workflow_status`；Worker 异常宕机由心跳看门狗（5 分钟无心跳）自动标记 `failed` 并允许按页/按条局部重试。

### 3.3 公网安全、隐私硬隔离（PHI/PII）与合规边界

1. **零留存云端合规解析 + 文本脱敏双护栏（已拍板路线）**：
   - **合规端点白名单与风险审计**：文档图像/PDF 仅允许发送至管理员显式配置且签署零留存协议的云端 OCR/VLM 白名单端点（如 TextIn / 合规云端 VLM），所有外发前先剥离手机图片 EXIF（含 GPS/设备信息），并在审计日志记录端点配置与调用留痕；同时在适配器层保留私有化 OCR 扩展口，未来切换内网部署无需改业务代码。
   - **推理前文本脱敏（可配置开关）**：OCR/VLM 解析完成后，送入主医学推理大模型前默认经过 `privacy` 脱敏网关，替换患者真实姓名、监护人姓名、身份证号、手机号、住院号/病案号（保留受试者筛选号如 `S03008` 与派生年龄/性别），映射表采用 AES-256-GCM 加密存库；导出评估报告与系统日志永久禁止出现真实姓名与身份证号。
2. **身份一致性与源文档矛盾分层校验**：脱敏前先确定性抽取出生日期/年龄、性别与患者身份标识；严格区分“高危跨患者混传告警（如姓名/病案号完全不同，置顶红警）”与“单页医生笔误或年龄口径差异（如主病历为男童但某页误写女童、院内记 1 岁外送报告记 2 岁，记入源文档矛盾清单供 CRA 发 Query）”。
3. **隔离区直传与真实文件安全校验**：前端直传至对象存储 `quarantine/` 前缀 → 调用 `/complete` 触发后端校验文件真实魔数（PDF/JPG/PNG/WEBP/DOCX/TXT）、是否加密、总页数（默认 ≤ 150 页）、单文件大小（≤ 50MB）及 SHA-256 去重 → 校验通过后移入正式隔离桶并落库；定时 GC 清理未完成孤儿上传。
4. **受控文件读取与安全 SSE**：
   - 严禁将 JWT 放入 SSE URL 查询参数；前端使用 `fetch` + `ReadableStream` 携带 `Authorization` 请求头（或 30 秒一次性不透明 ticket）连接 SSE，支持 `Last-Event-ID` 断线重连。
   - 文件访问走后端鉴权与审计留痕（流式代理或受控自动续期签名链接 + 独立媒体域名 + `X-Content-Type-Options: nosniff` + 严格 CORS），杜绝预签名链接在长时复核中途过期或绕过审计。
5. **两阶段彻底删除（防僵尸回写与 S3 孤儿 PHI）**：删除案例时先置 `deleting` 墓碑态 → 下发取消令牌并拦截在途 Worker（Worker 写库前必检非 `deleting`）→ 批量物理清理对象存储原件/衍生件并确认清零 → 清理 Redis 缓存 → 删除数据库业务行，仅留存不含 PHI 的删除回执审计记录。

### 3.4 临床数值计算与防幻觉规则

- **多锚点日期与双指标展示**：同时支持 `screening_date`、`icf_date`、`planned_dosing_date`；时间窗内有多份检验报告时，同时提取并呈现**最新值**与**窗口内最差/异常值**，存在冲突时高亮提示 CRA 复核。
- **严禁估算缺失参考范围**：化验单未拍全参考范围时，严禁模型或代码套用教材默认 ULN，统一标 `missing_reference_range` 提示人工核对本中心实验室参考值表；内置常见临床单位换算表（如肌酐 `μmol/L ↔ mg/dL`、血红蛋白 `g/L ↔ g/dL`）。
- **无证据降级拦截**：对 `evidence_policy = must_have_objective_record` 的条目，若引擎给出 `matched / not_matched` 但 `evidences` 为空或文档/页码越界，后端强制降级为 `uncertain` 并注明“缺少有效原文定位”。

### 3.5 部署、原生依赖隔离与成本性能边界

- **容器与运行时解耦**：`api`（轻量 FastAPI）、`worker`（原生异步 ARQ + `pypdfium2` 逐页流式转图防 OOM + WeasyPrint 与内嵌开源中文字体 Noto Sans CJK SC），云端 OCR（TextIn）与 VLM/LLM 均通过异步 HTTP 连接池 + 超时/退避重试适配器调用，无重型本地深度学习镜像负担。
- **公网反代与对象存储硬配置**：`infra/` 内置 Nginx/Caddy 对 SSE 路由关闭缓冲（`proxy_buffering off`、`X-Accel-Buffering: no`、20 秒心跳、长读超时）；MinIO/S3 配置独立公网签名端点 `S3_PUBLIC_ENDPOINT` 与 CORS 白名单，避免 Docker 内网主机名导致 AWS SigV4 签名失效。
- **两阶段 Token 预算与并发控频**：Stage 1 按文档并发抽取紧凑结构化临床事实（带页/块索引）；Stage 2 将入排标准每 5–8 条分批并结合 Prompt Caching 评估，配 Redis 全局并发信号量与每项目 Token/页数成本记录，防止单案例 Token 乘法爆炸触发 429 限流。
- **密钥与升级兼容**：所有密钥（DB、JWT、PII 加密主密钥、S3、模型 API Key）均由环境变量注入并做启动强校验；对外接口统一 `/api/v1/` 前缀，Alembic 严格管理库表演进。

---

## 4. 分阶段里程碑（M0–M4）与分层验证标准

### 4.1 里程碑推进计划

| 阶段 | 核心交付物 | 验收退出条件 |
| --- | --- | --- |
| **M0 工程基座与规范初始化** | 初始化 Git、Monorepo、`AGENTS.md`（含开发约定/500行文件上限/门禁命令）、Docker Compose（Postgres/Redis/MinIO/Nginx SSE 配置）、CI 脚手架；固化 `SPEC-001` 与 `DIFY-MAPPING.md` | `docker compose up` 一键拉起基础设施；前后端健康检查与局部快测命令连通 |
| **M1 认证、四级 RBAC 与入排标准管理** | 登录认证、四级作用域与 `unredacted_pii_view` 守卫、单组织多项目多中心管理页、入排标准版本管理（含 JSON 导入入口与可选分值字段）、只追加审计日志 | 跨中心/跨组织越权回归 100% 返回 403/404；Auditor 无法触达 PII 原文；已发布标准只读不可篡改 |
| **M2 隔离区直传、废页过滤与云端混合解析** | S3/COS 兼容隔离区预签名直传与魔数/加密 PDF 校验、ARQ 流式分页预处理（废页/重复页过滤 + EXIF 剥离）、TextIn 主通道 + 零留存 VLM 兜底适配器、翻拍重叠去重、PII 脱敏网关、鉴权 SSE 进度 | 跑通 3 份真实样本结构（41 页混合病程/双栏化验单/心电图/医嘱单）：自动过滤误拍废页与重叠段；推理模型外发文本零 PII 泄漏；中途取消不污染案例状态 |
| **M3 逐条入排审核与双栏复核工作台** | 原生移植 `临床入组审核专家-V2.1` 两阶段编排（导入 `入组审核评估表.json` 格式）、ICF 核验与医嘱合并用药抽取、确定性时间窗/精确年龄/ULN 工具函数、客观匹配→入组影响确定性映射、双栏页级跳转复核台、源文档矛盾告警与 `Run v2` 差异继承 | 排除标准极性映射 100% 准确；识别单页笔误等源文档矛盾；点击依据精准跳转页码；并发双击只建 1 个 `AssessmentRun` |
| **M4 评估报告导出与公网生产验收** | PDF（内嵌中文字体）+ Markdown/JSON 报告导出、GCP 免责声明与筛选号脱敏校验、两阶段彻底删除、配额/限流与生产 Docker/HTTPS 验收 | 容器内导出 PDF 中文与跨页表格完好且不含患者真实姓名；全量安全、脱敏、并发与真实规模压测通过 |

### 4.2 分层验证标准

- **局部快测（秒级，实现每个子模块后运行）**：
  - 后端：`uv run pytest tests/unit/<模块>` + `uv run ruff check` + `uv run pyright`（纯隔离测试，不访问真实公网 API 或用户目录）。
  - 前端：`pnpm --filter web typecheck` + `pnpm --filter web lint` + 局部单测。
- **合并前全量门禁（每阶段合并主干前统一跑一次）**：
  - 后端全量单测 + 容器集成测试（PostgreSQL + Redis + MinIO）：覆盖四级越权负向测试、PII 文本+原图外发阻断测试、PostgreSQL 并发部分唯一索引防重测试、两阶段删除无残留测试、PDF 中文渲染回归。
  - 前端生产构建（`pnpm build`）+ 核心流程 Playwright E2E（登录 → 建档上传 → 双栏复核改判 → 导出 PDF 报告）。
  - 生产 Docker 镜像冷构建与冒烟启动。
- **过程不变量与真实负载预算**：
  - **隐私不变量**：对含合成 PII（姓名、监护人姓名、18 位身份证号、手机号、住院号、含 EXIF GPS 图片）的测试案例跑全流程，断言 ① 外发合规 OCR/VLM 的图片均已剥离 EXIF 且仅发往白名单端点；② 脱敏开启时主推理 LLM Mock 请求体中文本 PII 命中数为 `0`；③ 应用日志与导出报告中真实姓名出现次数为 `0`。
  - **并发与中断不变量**：对同一案例并发发起 5 次审核请求，数据库只生成 1 条活跃 `AssessmentRun`；解析中途取消或触发彻底删除，在途 Worker 不得产生僵尸回写。
  - **性能与内存预算**：`worker` 逐页流式处理 150 页 PDF 峰值内存 ≤ 1GB；参照真实样本规模（约 40 页混合翻拍 PDF、过滤废页后约 35 页有效页 + 25 条标准），并发 TextIn/VLM 解析 + 分批评估 P95 总耗时 ≤ 90 秒（外部 API 响应正常条件下）；SSE 首帧 < 1 秒，双栏翻页切换 < 300ms。

---

## 5. 决策归档与开工状态

- **已拍板**：
  1. Dify 审核引擎落地方式：**方案 A（原生 Python 异步编排移植）**。
  2. 文档解析与隐私路线：**已签署零留存合规协议的云端多模态 VLM/OCR API**（主通道 TextIn + 零留存 VLM 兜底 + 推理前文本 PII 脱敏网关）。
- **待补充输入（不阻塞 M0–M2，进入 M3 前提供即可）**：Dify 工作流引用的 `入组审核评估表.json` 样本文件（确认评估表字段结构及是否包含评分权重规则）。
- **下一步**：用户确认即可按里程碑顺序启动 **M0（工程基座初始化）**。

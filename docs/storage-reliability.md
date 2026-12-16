# 文档对象存储可靠性与运维策略（P1-b）

本文档说明 CRA-ssistant 在对象存储（腾讯云 COS / 本地 S3 兼容存储）上的完整性校验、软删除与保留期清理、对账报表、隔离区（`quarantine/`）生命周期策略，以及预览缓存的多副本限制。

---

## 1. 对象完整性校验（SHA-256）

- **配置开关**：`STORAGE_VERIFY_CHECKSUM`（默认 `true`），可在紧急排障时关闭兜底。
- **写入与转存校验**：
  - `S3StorageService.put_bytes` 与 `copy_object` 均采用 COS / S3 通用兼容的流式读后校验（streaming `get_object` 计算 SHA-256），不依赖厂商特有校验和扩展头。
  - `quarantine/ -> cases/` 转存（`verify_quarantine_and_promote`）在 `copy_object` 后立即校验目标对象 SHA-256；若复制、校验、清理隔离区或数据库提交任一步骤失败，都会回滚清理目标正式对象并保持 `case_documents.storage_key = NULL`，避免产生孤儿正式对象。
- **读取校验**：
  - 原件下载（`GET /cases/{id}/documents/{doc_id}/file`）、单页扫描渲染（`GET /cases/{id}/documents/{doc_id}/pages/{page}/image`）以及后台摄取流水线读取原件时，若 `case_documents.sha256_hash` 非空，会强制比对实际内容 SHA-256。
  - 一旦不一致，立即清除本地预览缓存、写入不可变审计事件 `DOCUMENT_INTEGRITY_FAILED`（不含任何患者 PHI），并返回明确的 HTTP 500 错误，**绝不返回损坏内容**。

---

## 2. 批量删除错误检查

- `S3StorageService.delete_objects` 与 `delete_prefix` 会严格检查 S3/COS `DeleteObjects` 返回体中的 `Errors` 字段。
- 出现任何部分失败时立即记录错误日志并抛出 `StorageDeleteError`，调用方（包括到期物理清理定时任务与项目删除接口）会立即中止，**不再继续删除数据库记录**，避免对象残留而数据库丢失索引。

---

## 3. 案例软删除、保留期与到期物理清理

- **软删除行为**：`DELETE /api/v1/cases/{case_id}` 不再立即物理抹除对象存储与数据库行，而是写入 `deleted_at`、`deleted_by`、`delete_reason`、`purge_after`，同时写入取消令牌并立即清理本地预览缓存，记录审计事件 `CASE_SOFT_DELETED`。
- **保留期配置**：`CASE_SOFT_DELETE_RETENTION_DAYS`（默认 `30` 天）。
  - 保留期内：案例在列表、详情、按筛选号查询、报告归档、工作流与统计口径中均不可见；对象存储与数据库行保持完整。
  - 管理员恢复：租户管理员（`require_tenant_admin`）可通过 `GET /api/v1/admin/cases/deleted` 查看回收站案例，并通过 `POST /api/v1/cases/{case_id}/restore` 在保留期内恢复（保持原 `workflow_status`，记录 `CASE_RESTORED`）。
- **到期异步物理清理**：ARQ Worker 每日 02:00 UTC 执行 `purge_expired_cases_cron`：
  1. 锁定已过 `purge_after` 的软删案例并置 `workflow_status = deleting`；
  2. 先删除 `quarantine/{tenant_id}/{case_id}/` 与 `cases/{tenant_id}/{case_id}/` 并校验无 `Errors`；若对象删除存在失败，则中止该案例清理并留待次日重试，**不删数据库行**；
  3. 对象清理成功后删除数据库记录，并追加 `CASE_PURGED` 审计回执。
- **审计日志不可变**：`audit_logs` 受 PostgreSQL `trg_audit_logs_append_only` 触发器保护，任何软删或物理清理均不会删除历史审计行。

---

## 4. 存储对账报表（只读）

- **每日定时任务**：ARQ Worker 每日 03:00 UTC 执行 `reconcile_storage_cron`，按租户只读扫描数据库与对象存储（仅限 `quarantine/` 与 `cases/` 前缀），将最新报表缓存至 Redis（48 小时 TTL），发现异常时写入非 PHI 审计事件 `STORAGE_RECONCILIATION_ANOMALIES`。
- **管理员只读接口**：`GET /api/v1/admin/storage/reconciliation`（权限 `require_tenant_admin`，支持 `?source=live|cached` 与 `?stale_hours=N`），列出三类异常：
  1. `db_missing_objects`：数据库有记录（如 `storage_key` 已设置或处于 `verifying`）但对象存储中缺失；
  2. `orphan_storage_objects`：`quarantine/` 或 `cases/` 前缀下存在对象但数据库无对应活跃引用；
  3. `stale_uploading_documents`：停留 `uploading` 状态超过 `RECONCILE_UPLOADING_STALE_HOURS`（默认 24 小时）的文档。
- **安全约束**：对账任务与接口**严格只读**，绝不自动删除任何对象或数据库记录；所有处置由运维/管理员核实后人工执行。

---

## 5. `quarantine/` 前缀清理策略（运维侧 COS 生命周期配置）

应用代码**不依赖**云厂商生命周期规则即可正常完成上传转存与失败清理；但为兜底客户端拿到预签名 PUT URL 后直接上传又放弃调用 `/complete`（或网络中断导致进程退出）所残留的临时隔离区对象，建议运维在腾讯云 COS（或 S3 兼容存储）为存储桶配置独立生命周期规则：

| 规则名称 | 匹配前缀 | 动作 | 建议周期 | 说明 |
| --- | --- | --- | --- | --- |
| `quarantine-expire-stale-uploads` | `quarantine/` | 过期自动删除当前版本对象 | **7 天** | 隔离区仅作上传与魔数/病毒校验中转，正常文件秒级转存至 `cases/` 并删除；超过 7 天仍留在 `quarantine/` 的对象属于废弃临时文件。 |
| `quarantine-abort-multipart` | `quarantine/` | 清理未完成的分片上传（AbortIncompleteMultipartUpload） | **1 天** | 防止大文件分片上传中断后长期占用存储空间。 |

> **禁止对 `cases/` 前缀配置自动过期删除规则**。正式归档对象的生命周期由业务软删除保留期与后台物理清理任务统一管控。

### 腾讯云 COS 控制台配置步骤（参考）

1. 登录腾讯云 COS 控制台，进入对应生产存储桶 -> **基础配置** -> **生命周期** -> **添加规则**。
2. 选择 **按前缀匹配**，填写前缀 `quarantine/`（注意尾部斜杠）。
3. 勾选 **当前版本过期删除**，设置为创建后 **7 天** 删除；勾选 **清除碎片**，设置为 **1 天**。
4. 确认规则仅命中 `quarantine/`，不包含 `cases/` 后保存生效。

---

## 6. 预览缓存的多副本限制说明

`backend/app/cases/document_helpers.py` 中的 `_PREVIEW_DOC_CACHE` 为**单进程内存缓存**（最长 TTL 90 秒、最多缓存 3 个文档字节流），用于降低用户在双栏工作台连续翻阅同一份多页 PDF 时的 COS 重复拉取开销。

- **单副本行为**：案例软删除、管理员恢复、到期物理清理以及 SHA-256 校验失败时，都会立即调用 `evict_preview_cache_prefix(...)` 清除本进程缓存。
- **多副本部署限制**：若后端 API 以多副本（多个 Uvicorn worker / 多个容器实例）运行，软删除或恢复操作仅能立即驱逐**处理该请求的那个副本**的进程内缓存；其他副本的缓存条目最长会在 **90 秒 TTL** 后自然过期。
- **安全兜底**：所有原件预览与下载接口在读取 `_PREVIEW_DOC_CACHE` **之前**都会执行数据库级 `load_active_case` 鉴权与 `deleted_at IS NULL` 校验，且缓存命中时也会核验 `expected_sha256`；因此即便其他副本内存中尚有未过期字节缓存，**已软删除的案例在任何副本上都会立即返回 404，不会被越权或错误读取**。

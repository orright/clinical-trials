"use client";

import { useRef, useState, type DragEvent } from "react";

import {
  CRITERIA_POLICY_LABELS,
  CriteriaDocxPreview,
} from "@/components/studies/criteria-docx-preview";
import { Button } from "@/components/ui/button";
import { UploadIcon } from "@/components/ui/icons";
import { InlineProgressTrack } from "@/components/ui/skeleton";
import {
  ApiError,
  importCriteriaDocxApi,
  importCriteriaJsonApi,
  parseCriteriaDocxApi,
  type ApiCriteriaDocxParseResult,
  type ApiCriteriaVersion,
} from "@/lib/api-client";

export { CRITERIA_POLICY_LABELS };

const MAX_DOCX_BYTES = 10 * 1024 * 1024;

const SAMPLE_IMPORT_JSON = JSON.stringify(
  {
    入选标准评估: [
      { 序号: "1", 评估内容: "年龄1~18岁（不含18岁）的儿童或青少年患者（签署知情同意书日起）；" },
    ],
    排除标准评估: [{ 序号: "1", 评估内容: "诊断为急性早幼粒细胞白血病患者；" }],
  },
  null,
  2,
);

type ImportMode = "docx" | "json";

export function CriteriaImportPanel({
  studyId,
  defaultVersionLabel,
  onImported,
  onClose,
  onError,
}: {
  studyId: string;
  defaultVersionLabel: string;
  onImported: (created: ApiCriteriaVersion, sourceLabel: string) => Promise<void>;
  onClose: () => void;
  onError: (msg: string) => void;
}) {
  const [mode, setMode] = useState<ImportMode>("docx");
  const [dragging, setDragging] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [parsing, setParsing] = useState(false);
  const [importing, setImporting] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [parsed, setParsed] = useState<ApiCriteriaDocxParseResult | null>(null);
  const [versionLabel, setVersionLabel] = useState(defaultVersionLabel);
  const [autoPublish, setAutoPublish] = useState(false);
  const [jsonText, setJsonText] = useState(SAMPLE_IMPORT_JSON);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const resetDocxState = () => {
    setSelectedFile(null);
    setParsed(null);
    setLocalError(null);
    setVersionLabel(defaultVersionLabel);
    setAutoPublish(false);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleFileSelected = async (file: File) => {
    setLocalError(null);
    const lowerName = file.name.trim().toLowerCase();

    if (lowerName.endsWith(".json")) {
      try {
        const text = await file.text();
        setJsonText(text);
        setMode("json");
        setSelectedFile(null);
        setParsed(null);
      } catch {
        setLocalError("读取 JSON 文件失败，请检查文件编码后重试");
      }
      return;
    }

    if (lowerName.endsWith(".doc")) {
      setLocalError("暂不支持旧版 .doc 格式，请在 Word 或 WPS 中另存为 .docx 后再上传");
      return;
    }
    if (!lowerName.endsWith(".docx")) {
      setLocalError("仅支持上传 .docx 格式的 Word 入组审核表（或 .json 兼容文件）");
      return;
    }
    if (file.size === 0) {
      setLocalError("所选 Word 文件为空，请重新选择");
      return;
    }
    if (file.size > MAX_DOCX_BYTES) {
      setLocalError("Word 文件超过 10 MB 上限，请精简后重试");
      return;
    }

    setSelectedFile(file);
    setParsed(null);
    setParsing(true);
    try {
      const result = await parseCriteriaDocxApi(studyId, file);
      setParsed(result);
      setVersionLabel(result.detected_version_label || defaultVersionLabel);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "解析 Word 文档失败，请检查文档格式";
      setLocalError(msg);
      onError(msg);
    } finally {
      setParsing(false);
    }
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file) {
      void handleFileSelected(file);
    }
  };

  const handleConfirmDocxImport = async () => {
    if (!selectedFile || !parsed) return;
    const trimmedLabel = versionLabel.trim();
    if (!trimmedLabel) {
      setLocalError("请先填写标准版本号（如 V2.1）");
      return;
    }
    setLocalError(null);
    setImporting(true);
    try {
      const created = await importCriteriaDocxApi(studyId, selectedFile, trimmedLabel, autoPublish);
      await onImported(created, `Word 文档《${parsed.filename}》`);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "导入 Word 入排标准失败";
      setLocalError(msg);
      onError(msg);
    } finally {
      setImporting(false);
    }
  };

  const handleConfirmJsonImport = async () => {
    const trimmedLabel = versionLabel.trim();
    if (!trimmedLabel) {
      setLocalError("请先填写标准版本号（如 V2.1）");
      return;
    }
    setLocalError(null);
    setImporting(true);
    try {
      const parsedJson = JSON.parse(jsonText) as Record<string, unknown>;
      const created = await importCriteriaJsonApi(studyId, trimmedLabel, parsedJson, autoPublish);
      await onImported(created, "评估表 JSON");
    } catch (err) {
      if (err instanceof SyntaxError) {
        const msg = "JSON 语法有误，请检查括号与引号";
        setLocalError(msg);
        onError(msg);
      } else {
        const msg = err instanceof ApiError ? err.message : "导入评估表 JSON 失败";
        setLocalError(msg);
        onError(msg);
      }
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="space-y-3 rounded-[var(--radius-md)] border border-[var(--brand)]/35 bg-[var(--bg-toolbar)]/70 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] font-bold text-[var(--ink-primary)]">导入入组审核标准</span>
          <div className="inline-flex rounded border border-[var(--border)] bg-white p-0.5 text-[11.5px]">
            <button
              type="button"
              onClick={() => {
                setMode("docx");
                setLocalError(null);
              }}
              className={`cursor-pointer rounded px-2.5 py-0.5 font-semibold ${
                mode === "docx"
                  ? "bg-[var(--brand)] text-white"
                  : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
              }`}
            >
              Word 审核表 (.docx)
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("json");
                setLocalError(null);
              }}
              className={`cursor-pointer rounded px-2.5 py-0.5 font-semibold ${
                mode === "json"
                  ? "bg-[var(--brand)] text-white"
                  : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
              }`}
            >
              JSON 导入（兼容）
            </button>
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="cursor-pointer text-[12px] text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
        >
          收起
        </button>
      </div>

      {localError && (
        <div className="rounded border border-[var(--fail-border)] bg-[var(--fail-bg)] px-3 py-2 text-[12px] font-medium text-[var(--fail-ink)]">
          {localError}
        </div>
      )}

      {mode === "docx" ? (
        <div className="space-y-3">
          <input
            ref={fileInputRef}
            type="file"
            accept=".docx,.json,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/json"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) void handleFileSelected(file);
            }}
            className="hidden"
          />

          {!parsed ? (
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={handleDrop}
              onClick={() => !parsing && fileInputRef.current?.click()}
              className={`flex cursor-pointer flex-col items-center justify-center rounded-[var(--radius-md)] border-2 border-dashed px-4 py-7 text-center transition-colors ${
                dragging
                  ? "border-[var(--brand)] bg-[var(--brand-soft)]/50"
                  : "border-[var(--border-strong)] bg-white hover:border-[var(--brand)]/70"
              }`}
            >
              <UploadIcon className="h-6 w-6 text-[var(--brand)]" />
              {parsing ? (
                <>
                  <p className="mt-2 text-[13px] font-semibold text-[var(--ink-primary)]">
                    正在校验并解析《{selectedFile?.name}》…
                  </p>
                  <p className="mt-1 text-[11.5px] text-[var(--ink-muted)]">
                    正在提取方案版本号、入选/排除标准条目及核查备注
                  </p>
                  <InlineProgressTrack className="mt-3 w-full max-w-[260px]" />
                </>
              ) : (
                <>
                  <p className="mt-2 text-[13px] font-semibold text-[var(--ink-primary)]">
                    点击选择或拖拽 Word 入组审核表（.docx）至此上传
                  </p>
                  <p className="mt-1 text-[11.5px] text-[var(--ink-muted)]">
                    自动识别合并单元格表格、入选/排除标准分段与方案版本号（如 V2.1），上限 10 MB；亦兼容拖入 .json 文件
                  </p>
                </>
              )}
            </div>
          ) : (
            <CriteriaDocxPreview
              parsed={parsed}
              versionLabel={versionLabel}
              autoPublish={autoPublish}
              importing={importing}
              onVersionLabelChange={setVersionLabel}
              onAutoPublishChange={setAutoPublish}
              onReselect={() => {
                resetDocxState();
                fileInputRef.current?.click();
              }}
              onCancel={onClose}
              onConfirm={() => void handleConfirmDocxImport()}
            />
          )}
        </div>
      ) : (
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[12px] text-[var(--ink-secondary)]">
              粘贴或通过上方 Word 区域拖入《入组审核评估表.json》创建新版本
            </span>
            <input
              type="text"
              value={versionLabel}
              onChange={(e) => setVersionLabel(e.target.value)}
              placeholder="版本号如 V2.2"
              className="font-mono-num h-8 w-32 rounded border border-[var(--border-strong)] bg-white px-2 text-[12px]"
            />
          </div>
          <textarea
            rows={7}
            value={jsonText}
            onChange={(e) => setJsonText(e.target.value)}
            className="font-mono-num w-full rounded border border-[var(--border-strong)] bg-white p-2.5 text-[11.5px]"
          />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="inline-flex cursor-pointer items-center gap-2 text-[12px] text-[var(--ink-secondary)]">
              <input
                type="checkbox"
                checked={autoPublish}
                onChange={(e) => setAutoPublish(e.target.checked)}
              />
              <span>导入后直接发布锁定</span>
            </label>
            <div className="flex items-center gap-2">
              <Button variant="secondary" size="sm" disabled={importing} onClick={onClose}>
                取消
              </Button>
              <Button
                variant="primary"
                size="sm"
                disabled={importing}
                onClick={() => void handleConfirmJsonImport()}
              >
                {importing ? "导入中…" : autoPublish ? "确认导入并发布" : "确认导入草稿"}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

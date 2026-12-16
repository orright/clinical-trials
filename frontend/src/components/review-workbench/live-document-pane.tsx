"use client";

import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { InlineProgressTrack } from "@/components/ui/skeleton";
import { ScanDocumentPageSkeleton } from "@/components/ui/workbench-loading";
import {
  fetchDocumentPageImageBlobApi,
  openOriginalDocumentFileApi,
  type ApiDocument,
} from "@/lib/api-cases";
import { ApiError } from "@/lib/api-client";
import type { ApiDocumentPage } from "@/lib/api-runs";

type DocumentViewMode = "split" | "original" | "text";

interface LiveDocumentPaneProps {
  caseId: string;
  documents: ApiDocument[];
  activeDocId: string;
  onSelectDoc: (docId: string) => void;
  pages: ApiDocumentPage[];
  activePageNum: number;
  onSelectPage: (pageNum: number) => void;
  includeRaw: boolean;
  onToggleRaw: () => void;
  onRestorePage: (pageNum: number) => void;
  onRetryDoc?: (docId: string) => void;
  retryingDocId?: string | null;
  onTriggerUpload?: () => void;
  uploading?: boolean;
}

const IMAGE_CAPABLE_EXTS = new Set(["pdf", "jpg", "jpeg", "png", "webp"]);

export function LiveDocumentPane({
  caseId,
  documents,
  activeDocId,
  onSelectDoc,
  pages,
  activePageNum,
  onSelectPage,
  includeRaw,
  onToggleRaw,
  onRestorePage,
  onRetryDoc,
  retryingDocId = null,
  onTriggerUpload,
  uploading = false,
}: LiveDocumentPaneProps) {
  const [viewMode, setViewMode] = useState<DocumentViewMode>("split");
  const [zoomPct, setZoomPct] = useState<number>(100);
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [imageLoading, setImageLoading] = useState<boolean>(false);
  const [imageError, setImageError] = useState<string | null>(null);
  const [openingFile, setOpeningFile] = useState<boolean>(false);
  const cacheRef = useRef<Map<string, string>>(new Map());

  const activeDoc = documents.find((d) => d.id === activeDocId) ?? documents[0] ?? null;
  const currentPage = pages.find((p) => p.page_number === activePageNum) ?? pages[0] ?? null;
  const effectivePageNum = currentPage?.page_number ?? activePageNum ?? 1;

  const canRetry =
    activeDoc !== null &&
    (activeDoc.parse_status === "failed" || activeDoc.parse_status === "cancelled");
  const isParsing =
    activeDoc !== null &&
    (activeDoc.parse_status === "parsing" ||
      activeDoc.parse_status === "uploading" ||
      activeDoc.parse_status === "verifying");
  const supportsScanImage =
    activeDoc !== null && IMAGE_CAPABLE_EXTS.has((activeDoc.detected_extension || "").toLowerCase());

  useEffect(() => {
    const cache = cacheRef.current;
    return () => {
      for (const url of cache.values()) {
        URL.revokeObjectURL(url);
      }
      cache.clear();
    };
  }, []);

  useEffect(() => {
    if (!activeDoc || viewMode === "text") return;
    if (!supportsScanImage) {
      setImageUrl(null);
      setImageError("当前文件为纯文本/Word 文档，请查看右侧解析文本或点击「打开原件」下载");
      setImageLoading(false);
      return;
    }

    const cacheKey = `${activeDoc.id}:${effectivePageNum}`;
    const cached = cacheRef.current.get(cacheKey);
    if (cached) {
      setImageUrl(cached);
      setImageError(null);
      setImageLoading(false);
      return;
    }

    let cancelled = false;
    setImageLoading(true);
    setImageError(null);
    void fetchDocumentPageImageBlobApi(caseId, activeDoc.id, effectivePageNum)
      .then((blob) => {
        if (cancelled) return;
        const url = URL.createObjectURL(blob);
        cacheRef.current.set(cacheKey, url);
        setImageUrl(url);
      })
      .catch((err) => {
        if (cancelled) return;
        setImageUrl(null);
        if (err instanceof ApiError && err.status === 403) {
          setImageError(
            "当前角色未开通「未脱敏原件查看权限（unredacted_pii_view）」，仅可查阅 PII 脱敏文本。",
          );
        } else {
          setImageError(err instanceof ApiError ? err.message : "加载原始扫描页失败");
        }
      })
      .finally(() => {
        if (!cancelled) setImageLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeDoc, caseId, effectivePageNum, supportsScanImage, viewMode]);

  const handleOpenOriginalFile = async () => {
    if (!activeDoc) return;
    setOpeningFile(true);
    try {
      await openOriginalDocumentFileApi(caseId, activeDoc.id, activeDoc.original_filename);
    } catch (err) {
      setImageError(err instanceof ApiError ? err.message : "打开完整原件失败");
    } finally {
      setOpeningFile(false);
    }
  };

  const showOriginal = viewMode === "split" || viewMode === "original";
  const showText = viewMode === "split" || viewMode === "text";

  return (
    <section className="flex min-h-0 flex-1 flex-col bg-[var(--bg-reader)]">
      {/* Document Tabs + View Mode + Actions */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--bg-surface)] px-3.5 py-2">
        <div className="flex flex-wrap gap-1">
          {documents.map((doc) => (
            <button
              key={doc.id}
              type="button"
              onClick={() => onSelectDoc(doc.id)}
              className={`cursor-pointer rounded-[var(--radius-sm)] px-2.5 py-1 text-[12px] font-semibold transition-colors ${
                activeDocId === doc.id
                  ? "bg-[var(--brand)] text-white"
                  : "bg-[var(--bg-toolbar)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
              }`}
            >
              {doc.original_filename.slice(0, 18)}{" "}
              {doc.parse_status === "failed"
                ? "(失败)"
                : doc.parse_status === "parsing" ||
                    doc.parse_status === "uploading" ||
                    doc.parse_status === "verifying"
                  ? "(解析中)"
                  : `(${doc.valid_page_count}/${doc.page_count}p)`}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <div className="inline-flex rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-toolbar)] p-0.5 text-[11px] font-semibold">
            {(
              [
                ["split", "原稿对照"],
                ["original", "仅看原稿"],
                ["text", "仅看文本"],
              ] as const
            ).map(([mode, label]) => (
              <button
                key={mode}
                type="button"
                onClick={() => setViewMode(mode)}
                className={`cursor-pointer rounded px-2 py-0.5 transition-colors ${
                  viewMode === mode
                    ? "bg-[var(--brand)] text-white"
                    : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {activeDoc && (
            <button
              type="button"
              disabled={openingFile}
              onClick={() => void handleOpenOriginalFile()}
              className="cursor-pointer rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2 py-1 text-[11px] font-semibold text-[var(--ink-primary)] hover:border-[var(--brand)] disabled:opacity-50"
            >
              {openingFile ? "打开中…" : "新窗口看完整原件"}
            </button>
          )}

          {showText && (
            <button
              type="button"
              onClick={onToggleRaw}
              className="cursor-pointer rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2 py-1 text-[11px] font-semibold text-[var(--ink-primary)] hover:border-[var(--brand)]"
            >
              {includeRaw ? "文本：未脱敏原文" : "文本：PII 脱敏"}
            </button>
          )}

          {onTriggerUpload && (
            <Button variant="secondary" size="sm" disabled={uploading} onClick={onTriggerUpload}>
              {uploading ? "上传中…" : "补充上传"}
            </Button>
          )}
        </div>
      </div>

      {/* Page Switcher Strip + Zoom Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--bg-toolbar)] px-3.5 py-1.5 text-[11.5px]">
        <div className="flex flex-wrap items-center gap-1">
          {pages.length > 0
            ? pages.map((p) => {
                const isFiltered = p.quality_status !== "valid" && !p.restored_by_human;
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => onSelectPage(p.page_number)}
                    className={`font-mono-num cursor-pointer rounded px-2 py-0.5 font-semibold ${
                      effectivePageNum === p.page_number
                        ? "bg-[var(--brand)] text-white"
                        : isFiltered
                          ? "bg-[var(--warn-bg)] text-[var(--warn-ink)] line-through"
                          : "bg-[var(--bg-surface)] text-[var(--ink-secondary)]"
                    }`}
                  >
                    P{p.page_number}
                  </button>
                );
              })
            : activeDoc &&
              Array.from({ length: Math.max(activeDoc.page_count, 1) }, (_, idx) => idx + 1).map(
                (num) => (
                  <button
                    key={num}
                    type="button"
                    onClick={() => onSelectPage(num)}
                    className={`font-mono-num cursor-pointer rounded px-2 py-0.5 font-semibold ${
                      effectivePageNum === num
                        ? "bg-[var(--brand)] text-white"
                        : "bg-[var(--bg-surface)] text-[var(--ink-secondary)]"
                    }`}
                  >
                    P{num}
                  </button>
                ),
              )}
        </div>

        {showOriginal && supportsScanImage && (
          <div className="flex items-center gap-1 text-[11px]">
            <button
              type="button"
              onClick={() => setZoomPct((z) => Math.max(60, z - 20))}
              className="cursor-pointer rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-1.5 py-0.5 font-bold text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
              title="缩小原稿"
            >
              −
            </button>
            <button
              type="button"
              onClick={() => setZoomPct(100)}
              className="font-mono-num cursor-pointer rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-1.5 py-0.5 font-semibold text-[var(--ink-primary)]"
              title="重置缩放"
            >
              {zoomPct}%
            </button>
            <button
              type="button"
              onClick={() => setZoomPct((z) => Math.min(220, z + 20))}
              className="cursor-pointer rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-1.5 py-0.5 font-bold text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
              title="放大原稿"
            >
              +
            </button>
          </div>
        )}
      </div>

      {/* Status Banners */}
      {(canRetry || isParsing) && activeDoc && (
        <div className="px-4 pt-3">
          {canRetry && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-md)] border border-[var(--fail-border)] bg-[var(--fail-bg)] px-4 py-2.5 text-[12.5px] text-[var(--fail-ink)]">
              <div className="min-w-0">
                <div className="font-bold">
                  {activeDoc.parse_status === "failed" ? "文档 OCR 解析失败" : "文档解析已取消"}
                </div>
                <div className="mt-0.5 break-all text-[12px] opacity-90">
                  {activeDoc.error_message || "云端 OCR/VLM 请求超时或中断，可直接点击重试（无需重新上传）"}
                </div>
              </div>
              {onRetryDoc && (
                <Button
                  variant="primary"
                  size="sm"
                  disabled={retryingDocId === activeDoc.id}
                  onClick={() => onRetryDoc(activeDoc.id)}
                >
                  {retryingDocId === activeDoc.id ? "正在重试解析…" : "重新解析此文档"}
                </Button>
              )}
            </div>
          )}
          {isParsing && (
            <div className="rounded-[var(--radius-md)] border border-[var(--brand)]/30 bg-[var(--brand-soft)] px-4 py-2.5 text-[12.5px] text-[var(--brand)]">
              <div className="flex items-center gap-2 font-medium">
                <span className="inline-block h-2 w-2 shrink-0 rounded-full bg-[var(--brand)]" aria-hidden="true" />
                <span>
                  正在后台执行云端 OCR 识别与 PII 脱敏（共 {activeDoc.page_count || "待统计"} 页），完成后将自动刷新…
                </span>
              </div>
              <InlineProgressTrack className="mt-2 bg-white/75" />
            </div>
          )}
        </div>
      )}

      {/* Main Split Canvas: Left Original Scan Image + Right Extracted OCR Text */}
      <div
        className={`grid min-h-0 flex-1 overflow-y-auto xl:overflow-hidden ${
          viewMode === "split" ? "grid-cols-1 xl:grid-cols-2" : "grid-cols-1"
        }`}
      >
        {showOriginal && (
          <div className="flex min-h-[340px] flex-col border-b border-[var(--border)] bg-[#e8edf5]/60 xl:min-h-0 xl:border-b-0 xl:border-r">
            <div className="flex flex-wrap items-center justify-between gap-1 border-b border-[var(--border)] bg-[var(--bg-surface)]/90 px-3 py-1.5 text-[11.5px]">
              <span className="font-semibold text-[var(--ink-primary)]">
                原始扫描稿 · 第 P{effectivePageNum} 页
              </span>
              <span className="hidden text-[11px] text-[var(--ink-muted)] sm:inline">
                已记录原件查阅审计 · 受 unredacted_pii_view 鉴权保护
              </span>
            </div>
            <div className="min-h-0 flex-1 overflow-auto p-3.5">
              {imageLoading ? (
                <ScanDocumentPageSkeleton pageNum={effectivePageNum} />
              ) : imageError ? (
                <div className="rounded-[var(--radius-md)] border border-[var(--alert-border)] bg-[var(--alert-bg)] p-4 text-[12.5px] text-[var(--alert-ink)]">
                  <div className="font-bold">无法展示扫描原稿</div>
                  <p className="mt-1">{imageError}</p>
                </div>
              ) : imageUrl ? (
                <div className="cra-content-enter flex justify-center">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={imageUrl}
                    alt={`${activeDoc?.original_filename ?? "原件"} 第 P${effectivePageNum} 页`}
                    style={{ width: `${zoomPct}%` }}
                    className="max-w-none rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-white shadow-[var(--shadow-sheet)]"
                  />
                </div>
              ) : (
                <div className="py-12 text-center text-[12.5px] text-[var(--ink-muted)]">
                  请选择文档页面以预览原始稿
                </div>
              )}
            </div>
          </div>
        )}

        {showText && (
          <div className="min-h-0 overflow-y-auto p-3.5">
            {currentPage ? (
              <div className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-4 shadow-[var(--shadow-sheet)]">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] pb-2.5 text-[12px]">
                  <span className="font-mono-num font-bold text-[var(--ink-primary)]">
                    OCR 提取文本 · P{currentPage.page_number} · 通道 {currentPage.ocr_provider}
                  </span>
                  <div className="flex items-center gap-2">
                    {currentPage.exif_stripped && (
                      <span className="rounded bg-[var(--pass-bg)] px-1.5 py-0.5 text-[11px] font-semibold text-[var(--pass-ink)]">
                        EXIF 已剥离
                      </span>
                    )}
                    {currentPage.quality_status !== "valid" && !currentPage.restored_by_human && (
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => onRestorePage(currentPage.page_number)}
                      >
                        人工恢复本页 ({currentPage.quality_status})
                      </Button>
                    )}
                  </div>
                </div>
                <pre className="mt-3 whitespace-pre-wrap break-words font-sans text-[13px] leading-relaxed text-[var(--ink-primary)]">
                  {(includeRaw ? currentPage.raw_text : currentPage.redacted_text) ||
                    "（本页未提取到文本内容）"}
                </pre>
              </div>
            ) : (
              <div className="py-12 text-center text-[13px] text-[var(--ink-muted)]">
                暂无已解析页面文本
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

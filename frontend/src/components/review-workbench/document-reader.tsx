"use client";

import { useState } from "react";

import {
  LAB_PANEL_ROWS,
  ORDER_SHEET_ROWS,
  type DocTabKey,
} from "@/lib/mock-clinical-data";

interface DocumentReaderProps {
  activeDoc: DocTabKey;
  pageLabel: string;
  screeningId: string;
  totalPages: number;
  filteredNoisePages: number;
  onSelectDoc: (doc: DocTabKey, page: string) => void;
}

const DOC_TABS: Array<{ key: DocTabKey; label: string; defaultPage: string }> = [
  { key: "course", label: "住院病程 (15p)", defaultPage: "P13 / 15" },
  { key: "labs", label: "检验报告 (11p)", defaultPage: "P4 / 11" },
  { key: "orders", label: "医嘱单 (15p)", defaultPage: "P14 / 15" },
];

export function DocumentReader({
  activeDoc,
  pageLabel,
  screeningId,
  totalPages,
  filteredNoisePages,
  onSelectDoc,
}: DocumentReaderProps) {
  const [showNoiseDetail, setShowNoiseDetail] = useState(false);

  return (
    <section
      aria-label="原始病历与检验单查看器"
      className="flex h-full flex-col overflow-hidden border-r border-[var(--border)] bg-[var(--bg-reader)]"
    >
      <div className="flex h-10 items-center justify-between border-b border-[var(--border)] bg-[var(--bg-toolbar)] px-3">
        <div className="flex h-full gap-0.5" role="tablist" aria-label="受试者文档分类">
          {DOC_TABS.map((tab) => {
            const active = activeDoc === tab.key;
            return (
              <button
                key={tab.key}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => onSelectDoc(tab.key, tab.defaultPage)}
                className={`inline-flex cursor-pointer items-center border-b-2 px-2.5 text-[12px] transition-colors ${
                  active
                    ? "border-[var(--brand)] bg-[var(--bg-surface)] font-bold text-[var(--brand)]"
                    : "border-transparent font-medium text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
        <div className="font-mono-num flex items-center gap-2 text-[12px] text-[var(--ink-secondary)]">
          <span>{pageLabel}</span>
          <span>100%</span>
        </div>
      </div>

      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto p-3.5 px-4">
        <div className="flex flex-1 flex-col gap-2.5 rounded-[var(--radius-lg)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-[18px] py-4 shadow-[var(--shadow-sheet)]">
          {activeDoc === "labs" && (
            <>
              <div className="flex items-start justify-between gap-2 border-b-2 border-[var(--ink-primary)] pb-2">
                <div>
                  <div className="text-[14px] font-bold text-[var(--ink-primary)]">
                    华东儿童医学中心 · 临床生化检验报告单（核心 11 / 32 项）
                  </div>
                  <div className="mt-0.5 text-[12px] text-[var(--ink-secondary)]">
                    报告编号 LIS-20260709-0807 · 脱敏展示（仅保留筛选号）
                  </div>
                </div>
                <span className="inline-flex shrink-0 items-center rounded-[var(--radius-sm)] bg-[var(--pass-bg)] px-2 py-0.5 text-[12px] font-semibold text-[var(--pass-ink)]">
                  表格还原 99.1%
                </span>
              </div>

              <div className="tabular-num grid grid-cols-2 gap-1.5 rounded-[var(--radius-md)] bg-[var(--bg-toolbar)] px-2.5 py-1.5 text-[12px] text-[var(--ink-secondary)] sm:grid-cols-[1fr_0.92fr_0.92fr_1.24fr] sm:whitespace-nowrap">
                <div>
                  筛选号：<strong className="text-[var(--ink-primary)]">{screeningId}</strong>
                </div>
                <div>
                  性别/年龄：<strong className="text-[var(--ink-primary)]">男 · 2岁</strong>
                </div>
                <div>
                  标本：<strong className="text-[var(--ink-primary)]">静脉血清</strong>
                </div>
                <div>
                  报告时间：<strong className="text-[var(--ink-primary)]">07-09 08:07</strong>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-[12px]">
                  <thead>
                    <tr className="bg-[#fafbfd] text-left text-[var(--ink-muted)]">
                      <th className="w-12 whitespace-nowrap border-b border-[var(--border)] px-1.5 py-1.5 font-semibold">
                        代号
                      </th>
                      <th className="whitespace-nowrap border-b border-[var(--border)] px-1.5 py-1.5 font-semibold">
                        检验项目
                      </th>
                      <th className="w-16 whitespace-nowrap border-b border-[var(--border)] px-1.5 py-1.5 font-semibold">
                        测定值
                      </th>
                      <th className="w-14 whitespace-nowrap border-b border-[var(--border)] px-1.5 py-1.5 font-semibold">
                        单位
                      </th>
                      <th className="w-[86px] whitespace-nowrap border-b border-[var(--border)] px-1.5 py-1.5 font-semibold">
                        参考区间
                      </th>
                      <th className="w-[88px] whitespace-nowrap border-b border-[var(--border)] px-1.5 py-1.5 font-semibold">
                        ULN 校验
                      </th>
                    </tr>
                  </thead>
                  <tbody className="tabular-num">
                    {LAB_PANEL_ROWS.map((row) => (
                      <tr
                        key={row.code}
                        className={
                          row.anchor === "pass"
                            ? "bg-[var(--pass-bg)] outline-[1.5px] -outline-offset-1 outline-[var(--pass-border)]"
                            : row.anchor === "warn"
                              ? "bg-[var(--warn-bg)] outline-[1.5px] -outline-offset-1 outline-[var(--warn-border)]"
                              : ""
                        }
                      >
                        <td className="font-mono-num whitespace-nowrap border-b border-[var(--border-subtle)] px-1.5 py-[6px]">
                          {row.code}
                        </td>
                        <td className="whitespace-nowrap border-b border-[var(--border-subtle)] px-1.5 py-[6px]">
                          {row.name}
                        </td>
                        <td
                          className={`font-mono-num whitespace-nowrap border-b border-[var(--border-subtle)] px-1.5 py-[6px] ${
                            row.high
                              ? "font-bold text-[var(--fail-ink)]"
                              : row.anchor === "pass"
                                ? "font-bold"
                                : ""
                          }`}
                        >
                          {row.value}
                        </td>
                        <td className="whitespace-nowrap border-b border-[var(--border-subtle)] px-1.5 py-[6px]">
                          {row.unit}
                        </td>
                        <td className="font-mono-num whitespace-nowrap border-b border-[var(--border-subtle)] px-1.5 py-[6px]">
                          {row.ref}
                        </td>
                        <td
                          className={`font-mono-num whitespace-nowrap border-b border-[var(--border-subtle)] px-1.5 py-[6px] ${
                            row.anchor === "pass"
                              ? "font-semibold text-[var(--pass-ink)]"
                              : row.anchor === "warn"
                                ? "font-semibold text-[var(--warn-ink)]"
                                : ""
                          }`}
                        >
                          {row.check}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="mt-auto flex items-center justify-between gap-2.5 border-l-[3px] border-[var(--brand)] bg-[var(--bg-toolbar)] px-3 py-2 text-[12px] text-[var(--ink-secondary)]">
                <span>
                  <strong className="text-[var(--ink-primary)]">关联医嘱定位（医嘱 P14）：</strong>
                  07-08 曾开具头孢哌酮舒巴坦 0.56g Q12H（07-14 停药），请核对是否属肾毒性排除药。
                </span>
                <button
                  type="button"
                  onClick={() => onSelectDoc("orders", "P14 / 15")}
                  className="shrink-0 cursor-pointer font-semibold text-[var(--brand)] hover:underline"
                >
                  切至医嘱 P14 →
                </button>
              </div>
            </>
          )}

          {activeDoc === "orders" && (
            <>
              <div className="flex items-start justify-between gap-2 border-b-2 border-[var(--ink-primary)] pb-2">
                <div>
                  <div className="text-[14px] font-bold text-[var(--ink-primary)]">
                    长期与临时医嘱单（血液科病区 · 滚动翻拍已去重）
                  </div>
                  <div className="mt-0.5 text-[12px] text-[var(--ink-secondary)]">
                    筛选号 {screeningId} · 共识别 37 条有效医嘱，未检出别嘌呤醇或方案限定肾毒性药
                  </div>
                </div>
                <span className="inline-flex shrink-0 items-center rounded-[var(--radius-sm)] bg-[var(--warn-bg)] px-2 py-0.5 text-[12px] font-semibold text-[var(--warn-ink)]">
                  1 项用药待核
                </span>
              </div>

              <table className="w-full border-collapse text-[12px]">
                <thead>
                  <tr className="bg-[#fafbfd] text-left text-[var(--ink-muted)]">
                    <th className="w-[96px] border-b border-[var(--border)] px-2 py-1.5 font-semibold">
                      开始日期
                    </th>
                    <th className="border-b border-[var(--border)] px-2 py-1.5 font-semibold">
                      医嘱名称与规格
                    </th>
                    <th className="w-16 border-b border-[var(--border)] px-2 py-1.5 font-semibold">
                      频次
                    </th>
                  </tr>
                </thead>
                <tbody className="tabular-num">
                  {ORDER_SHEET_ROWS.map((item) => (
                    <tr
                      key={`${item.date}-${item.drug}`}
                      className={
                        item.highlight
                          ? "bg-[var(--warn-bg)] font-semibold outline-[1.5px] -outline-offset-1 outline-[var(--warn-border)]"
                          : ""
                      }
                    >
                      <td className="font-mono-num whitespace-nowrap border-b border-[var(--border-subtle)] px-2 py-2">
                        {item.date}
                      </td>
                      <td className="border-b border-[var(--border-subtle)] px-2 py-2">
                        {item.drug}
                      </td>
                      <td className="font-mono-num whitespace-nowrap border-b border-[var(--border-subtle)] px-2 py-2">
                        {item.freq}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <div className="mt-auto flex items-center justify-between gap-2.5 border-l-[3px] border-[var(--brand)] bg-[var(--bg-toolbar)] px-3 py-2 text-[12px] text-[var(--ink-secondary)]">
                <span>
                  <strong className="text-[var(--ink-primary)]">关联生化检验（检验 P4）：</strong>
                  ALT 19 U/L（0.45×ULN）、Schwartz eGFR 149.4 mL/(min·1.73m²)，均正常。
                </span>
                <button
                  type="button"
                  onClick={() => onSelectDoc("labs", "P4 / 11")}
                  className="shrink-0 cursor-pointer font-semibold text-[var(--brand)] hover:underline"
                >
                  切回检验 P4 →
                </button>
              </div>
            </>
          )}

          {activeDoc === "course" && (
            <>
              <div className="flex items-start justify-between gap-2 border-b-2 border-[var(--ink-primary)] pb-2">
                <div>
                  <div className="text-[14px] font-bold text-[var(--ink-primary)]">
                    住院病程记录 · 知情同意签署与体格基线摘录
                  </div>
                  <div className="mt-0.5 text-[12px] text-[var(--ink-secondary)]">
                    筛选号 {screeningId} · 脱敏文本视图（监护人姓名与住院号已替换保护）
                  </div>
                </div>
                <span className="inline-flex shrink-0 items-center rounded-[var(--radius-sm)] bg-[var(--pass-bg)] px-2 py-0.5 text-[12px] font-semibold text-[var(--pass-ink)]">
                  ICF 核验通过
                </span>
              </div>

              <div className="space-y-3 text-[13px] leading-relaxed text-[var(--ink-primary)]">
                <div className="rounded-[var(--radius-md)] border border-[var(--pass-border)] bg-[var(--pass-bg)] p-3">
                  <div className="font-mono-num text-[12px] font-semibold text-[var(--pass-ink)]">
                    [P13 · 2026-07-13 10:04] 知情同意沟通与签署记录
                  </div>
                  <p className="mt-1 text-[12px] text-[var(--ink-primary)]">
                    受试者男，出生日期 2024 年 04 月 18 日。研究者向受试者法定监护人详细介绍方案
                    CT-2026-PED-04（版本号 V2.1）。监护人签署时间：
                    <strong className="font-mono-num">2026-07-13 09:45</strong>，研究者签署时间：
                    <strong className="font-mono-num">2026-07-13 09:46</strong>，获得筛选号{" "}
                    <strong className="font-mono-num">{screeningId}</strong>。
                  </p>
                </div>

                <div className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-toolbar)] p-3">
                  <div className="font-mono-num text-[12px] font-semibold text-[var(--ink-secondary)]">
                    [P15 · 2026-07-14 09:25] 肿瘤诊断与体格评估
                  </div>
                  <p className="mt-1 text-[12px] text-[var(--ink-primary)]">
                    诊断：急性淋巴细胞白血病（骨髓流式异常幼稚 B 细胞 93.7%，中危，VDLP 诱导化疗）。
                    生命体征平稳，身高 <strong className="font-mono-num">90.0 cm</strong>，体重{" "}
                    <strong className="font-mono-num">14.0 kg</strong>，Lansky 评分：
                    <strong className="font-mono-num text-[var(--pass-ink)]">100 分</strong>。
                    过敏史：无；近 1 个月无活疫苗接种史。
                  </p>
                </div>

                <div className="rounded-[var(--radius-md)] border border-[var(--alert-border)] bg-[var(--alert-bg)] p-3">
                  <div className="text-[12px] font-semibold text-[var(--alert-ink)]">
                    [P14 · 源文档口径矛盾自动检出]
                  </div>
                  <p className="mt-1 text-[12px] text-[var(--alert-ink)]">
                    P14 病程首句模板笔误写为“2岁女童”，与 P13 ICF 及 6 份院内化验单（男）不一致，已列入 Query 待研究者澄清。
                  </p>
                </div>
              </div>
            </>
          )}
        </div>
      </div>

      {showNoiseDetail && (
        <div className="border-t border-[var(--border)] bg-[var(--bg-toolbar)] px-3.5 py-2 text-[12px] text-[var(--ink-secondary)]">
          已自动跳过：医嘱单 P8（误拍键盘）、P10/P13（过曝空白废片）、P2（与 P1 重复连拍），主推理未纳入。
        </div>
      )}

      <div className="flex items-center justify-between border-t border-[var(--border)] bg-[var(--bg-surface)] px-3.5 py-2 text-[12px] text-[var(--ink-secondary)]">
        <span className="tabular-num">
          共 {totalPages} 页（有效 {totalPages - filteredNoisePages} 页）· 自动过滤 3 页误拍废页与 1 页重复连拍
        </span>
        <button
          type="button"
          onClick={() => setShowNoiseDetail((prev) => !prev)}
          className="shrink-0 cursor-pointer font-semibold text-[var(--brand)] hover:underline"
        >
          {showNoiseDetail ? "收起过滤清单" : `查看过滤清单 (${filteredNoisePages})`}
        </button>
      </div>
    </section>
  );
}

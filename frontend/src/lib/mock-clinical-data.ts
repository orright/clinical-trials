import type {
  CaseWorkflowState,
  EligibilityImpact,
} from "@/components/ui/status-badge";

export type DocTabKey = "course" | "labs" | "orders";

export interface CriterionRow {
  code: string;
  type: "inclusion" | "exclusion";
  sortOrder: number;
  title: string;
  calcHighlight?: string;
  calcDetail: string;
  warnDetail?: string;
  aiSummary: string;
  sourceLabel: string;
  targetDoc: DocTabKey;
  targetPage: string;
  impact: EligibilityImpact;
  defaultOverrideNote?: string;
  evidencePolicy: "must_have_objective_record" | "negative_if_unmentioned_pending_pi";
}

export interface ScreeningCaseSummary {
  caseId: string;
  studyCode: string;
  studyName: string;
  siteCode: string;
  siteName: string;
  sex: string;
  ageLabel: string;
  icfDate: string;
  screeningDate: string;
  runLabel: string;
  criteriaVersion: string;
  totalPages: number;
  validPages: number;
  filteredNoisePages: number;
  inclusionPassed: string;
  exclusionCleared: number;
  pendingReview: number;
  workflowState: CaseWorkflowState;
  updatedAt: string;
}

export interface AuditLogEntry {
  id: string;
  timestamp: string;
  actor: string;
  role: string;
  site: string;
  actionLabel: string;
  actionCode: string;
  target: string;
  detail: string;
}

export const ACTIVE_STUDY = {
  code: "CT-2026-PED-04",
  name: "儿科恶性肿瘤预防与治疗急性高尿酸血症 III 期多中心研究",
  version: "Criteria V2.1",
  publishedAt: "2026-02-06",
  sites: [
    { code: "Site 01", name: "京津儿童血液中心", activeCases: 14, coordinator: "周敏 (CRC)" },
    { code: "Site 02", name: "华东儿童医学中心", activeCases: 5, coordinator: "陈宁 (CRC)" },
    { code: "Site 03", name: "华南妇儿临床中心", activeCases: 8, coordinator: "吴越 (CRC)" },
  ],
};

export const SCREENING_CASES: ScreeningCaseSummary[] = [
  {
    caseId: "S02-0148",
    studyCode: "CT-2026-PED-04",
    studyName: ACTIVE_STUDY.name,
    siteCode: "Site 02",
    siteName: "华东儿童医学中心",
    sex: "男",
    ageLabel: "2岁3月",
    icfDate: "2026-07-13",
    screeningDate: "2026-07-15",
    runLabel: "Run v2",
    criteriaVersion: "Criteria V2.1",
    totalPages: 41,
    validPages: 37,
    filteredNoisePages: 4,
    inclusionPassed: "4/4",
    exclusionCleared: 12,
    pendingReview: 1,
    workflowState: "in_review",
    updatedAt: "2026-07-15 14:22",
  },
  {
    caseId: "S02-0149",
    studyCode: "CT-2026-PED-04",
    studyName: ACTIVE_STUDY.name,
    siteCode: "Site 02",
    siteName: "华东儿童医学中心",
    sex: "女",
    ageLabel: "6岁4月",
    icfDate: "2026-07-14",
    screeningDate: "2026-07-15",
    runLabel: "Run v1",
    criteriaVersion: "Criteria V2.1",
    totalPages: 30,
    validPages: 28,
    filteredNoisePages: 2,
    inclusionPassed: "4/4",
    exclusionCleared: 14,
    pendingReview: 0,
    workflowState: "screened_pass",
    updatedAt: "2026-07-15 11:08",
  },
  {
    caseId: "S02-0146",
    studyCode: "CT-2026-PED-04",
    studyName: ACTIVE_STUDY.name,
    siteCode: "Site 02",
    siteName: "华东儿童医学中心",
    sex: "男",
    ageLabel: "9岁1月",
    icfDate: "2026-07-12",
    screeningDate: "2026-07-14",
    runLabel: "Run v1",
    criteriaVersion: "Criteria V2.1",
    totalPages: 32,
    validPages: 31,
    filteredNoisePages: 1,
    inclusionPassed: "4/4",
    exclusionCleared: 13,
    pendingReview: 0,
    workflowState: "excluded_alert",
    updatedAt: "2026-07-14 16:45",
  },
  {
    caseId: "S02-0145",
    studyCode: "CT-2026-PED-04",
    studyName: ACTIVE_STUDY.name,
    siteCode: "Site 02",
    siteName: "华东儿童医学中心",
    sex: "女",
    ageLabel: "4岁8月",
    icfDate: "2026-07-12",
    screeningDate: "2026-07-13",
    runLabel: "Run v1",
    criteriaVersion: "Criteria V2.1",
    totalPages: 25,
    validPages: 22,
    filteredNoisePages: 3,
    inclusionPassed: "3/4",
    exclusionCleared: 12,
    pendingReview: 1,
    workflowState: "need_more_info",
    updatedAt: "2026-07-13 18:10",
  },
  {
    caseId: "S02-0142",
    studyCode: "CT-2026-PED-04",
    studyName: ACTIVE_STUDY.name,
    siteCode: "Site 02",
    siteName: "华东儿童医学中心",
    sex: "男",
    ageLabel: "11岁6月",
    icfDate: "2026-07-10",
    screeningDate: "2026-07-11",
    runLabel: "Run v2",
    criteriaVersion: "Criteria V2.1",
    totalPages: 36,
    validPages: 34,
    filteredNoisePages: 2,
    inclusionPassed: "4/4",
    exclusionCleared: 14,
    pendingReview: 0,
    workflowState: "finalized",
    updatedAt: "2026-07-11 17:30",
  },
];

// Canonical protocol order: INC-01..04, EXC-03, EXC-05, EXC-07, EXC-12, EXC-14
export const CRITERIA_ROWS: CriterionRow[] = [
  {
    code: "INC-01",
    type: "inclusion",
    sortOrder: 1,
    title: "年龄 1–18 岁（不含 18 岁，自 ICF 签署日起算）",
    calcHighlight: "2岁2月",
    calcDetail: "出生 2024-04-18，ICF 2026-07-13",
    aiSummary: "AI 初筛：符合入选（ICF 签署日精确计龄为 2 岁 2 月，在 1–18 岁区间内）",
    sourceLabel: "病程 · P13",
    targetDoc: "course",
    targetPage: "P13 / 15",
    impact: "eligible_pass",
    evidencePolicy: "must_have_objective_record",
  },
  {
    code: "INC-02",
    type: "inclusion",
    sortOrder: 2,
    title: "预期寿命 ≥ 45 天，且 Lansky 评分 ≥ 30",
    calcHighlight: "Lansky = 100 分",
    calcDetail: "2026-07-14 体格评估记录",
    aiSummary: "AI 初筛：符合入选（2026-07-14 病程记录 Lansky 体能评分 100 分）",
    sourceLabel: "病程 · P15",
    targetDoc: "course",
    targetPage: "P15 / 15",
    impact: "eligible_pass",
    evidencePolicy: "must_have_objective_record",
  },
  {
    code: "INC-03",
    type: "inclusion",
    sortOrder: 3,
    title: "诱导化疗期血液肿瘤，血尿酸 > 387 μmol/L（<13 岁）",
    calcHighlight: "UA 443 μmol/L",
    calcDetail: "07-15 最新；07-12 为 413",
    aiSummary: "AI 初筛：符合入选（<13 岁分层阈值 387 μmol/L，07-15 测得 443 μmol/L）",
    sourceLabel: "检验 · P10",
    targetDoc: "labs",
    targetPage: "P10 / 11",
    impact: "eligible_pass",
    evidencePolicy: "must_have_objective_record",
  },
  {
    code: "INC-04",
    type: "inclusion",
    sortOrder: 4,
    title: "8 岁以下由父母或法定监护人签署知情同意书",
    calcDetail: "监护人 07-13 09:45 签署，研究者 09:46 签署",
    aiSummary: "AI 初筛：符合入选（监护人双签与研究者签字时间顺序合规，已获筛选号）",
    sourceLabel: "病程 · P13",
    targetDoc: "course",
    targetPage: "P13 / 15",
    impact: "eligible_pass",
    evidencePolicy: "must_have_objective_record",
  },
  {
    code: "EXC-03",
    type: "exclusion",
    sortOrder: 5,
    title: "给药前 72 小时内接受别嘌呤醇治疗",
    calcDetail: "37 条住院医嘱全量检索未见别嘌呤醇",
    aiSummary: "AI 初筛：未触发排除（已核对全部临时与长期医嘱，无别嘌呤醇用药记录）",
    sourceLabel: "医嘱 · P1–15",
    targetDoc: "orders",
    targetPage: "P14 / 15",
    impact: "exclusion_cleared",
    evidencePolicy: "must_have_objective_record",
  },
  {
    code: "EXC-05",
    type: "exclusion",
    sortOrder: 6,
    title: "肝肾功能不全（ALT/AST > 2.5×ULN，eGFR < 60）或用肾毒性药",
    calcHighlight: "ALT 0.45×ULN · eGFR 149.4",
    calcDetail: "",
    warnDetail: "医嘱含头孢哌酮舒巴坦待核",
    aiSummary: "AI 初筛：待人工确认（肝肾指标均正常，请核对头孢哌酮舒巴坦是否属肾毒性排除药）",
    sourceLabel: "检验 P4 / 医嘱 P14",
    targetDoc: "labs",
    targetPage: "P4 / 11",
    impact: "uncertain",
    defaultOverrideNote: "头孢哌酮舒巴坦不属方案所列肾毒性抗菌药目录，07-14 已停用。",
    evidencePolicy: "must_have_objective_record",
  },
  {
    code: "EXC-07",
    type: "exclusion",
    sortOrder: 7,
    title: "葡萄糖-6-磷酸脱氢酶（G-6-PD）缺陷患者",
    calcHighlight: "活性 1.29",
    calcDetail: "参考区间 1.00–2.30，正常",
    aiSummary: "AI 初筛：未触发排除（中心实验室报告 G-6-PD 活性 1.29，在正常参考区间内）",
    sourceLabel: "检验 · P11",
    targetDoc: "labs",
    targetPage: "P11 / 11",
    impact: "exclusion_cleared",
    evidencePolicy: "must_have_objective_record",
  },
  {
    code: "EXC-12",
    type: "exclusion",
    sortOrder: 8,
    title: "筛选前 28 天内参加过其他临床试验",
    calcDetail: "既往史未见阳性记录，按策略交 PI 问诊确认",
    aiSummary: "AI 初筛：未见阳性记录（按方案策略交由研究者访谈受试者监护人确认）",
    sourceLabel: "无阳性记录",
    targetDoc: "course",
    targetPage: "P15 / 15",
    impact: "pending_pi_confirmation",
    evidencePolicy: "negative_if_unmentioned_pending_pi",
  },
  {
    code: "EXC-14",
    type: "exclusion",
    sortOrder: 9,
    title: "已有月经初潮患儿妊娠检查阳性",
    calcDetail: "受试者为 2 岁男童，规则判定不适用",
    aiSummary: "AI 初筛：不适用（受试者为 2 岁男童，自动跳过妊娠排除核查）",
    sourceLabel: "人口学规则",
    targetDoc: "course",
    targetPage: "P13 / 15",
    impact: "not_applicable",
    evidencePolicy: "must_have_objective_record",
  },
];

export const LAB_PANEL_ROWS = [
  { code: "ALT", name: "丙氨酸氨基转移酶", value: "19", unit: "U/L", ref: "8 – 42", check: "0.45×ULN", anchor: "pass" as const },
  { code: "AST", name: "天门冬氨酸氨基转移酶", value: "30", unit: "U/L", ref: "22 – 59", check: "0.51×ULN", anchor: "pass" as const },
  { code: "LDH", name: "乳酸脱氢酶", value: "390 ↑", unit: "U/L", ref: "155 – 345", check: "1.13×ULN", anchor: "none" as const, high: true },
  { code: "TB", name: "总胆红素", value: "3.3", unit: "μmol/L", ref: "3.4 – 17.1", check: "0.19×ULN", anchor: "none" as const },
  { code: "Alb", name: "血清白蛋白", value: "38.1", unit: "g/L", ref: "39 – 54", check: "轻度偏低", anchor: "none" as const },
  { code: "Cr", name: "肌酐（07-15 复查 22）", value: "21", unit: "μmol/L", ref: "13 – 33", check: "eGFR 149.4", anchor: "pass" as const },
  { code: "UA", name: "尿酸（07-15 复查 443）", value: "443 ↑", unit: "μmol/L", ref: "208 – 428", check: ">387 满足", anchor: "warn" as const, high: true },
  { code: "Urea", name: "尿素", value: "5.83", unit: "mmol/L", ref: "2.3 – 6.7", check: "正常", anchor: "none" as const },
  { code: "Cys-C", name: "胱抑素-C", value: "0.64", unit: "mg/L", ref: "0.6 – 2.5", check: "正常", anchor: "none" as const },
  { code: "K", name: "血清钾", value: "4.90", unit: "mmol/L", ref: "4.2 – 5.9", check: "正常", anchor: "none" as const },
  { code: "Ca", name: "血清钙", value: "2.28", unit: "mmol/L", ref: "2.1 – 2.8", check: "正常", anchor: "none" as const },
];

export const ORDER_SHEET_ROWS = [
  { date: "2026-07-08", drug: "5% 葡萄糖注射液 500mL + 10% 氯化钾 20mL", freq: "QDAM", highlight: false },
  { date: "2026-07-08", drug: "头孢哌酮钠舒巴坦钠 0.56g 静滴（07-14 停药）", freq: "Q12H", highlight: true },
  { date: "2026-07-09", drug: "注射用奥美拉唑钠 11mg 静滴", freq: "QDAM", highlight: false },
  { date: "2026-07-09", drug: "碳酸钙 D3 咀嚼片 750mg 口服", freq: "QDAM", highlight: false },
  { date: "2026-07-13", drug: "注射用硫酸长春新碱 0.88mg + 柔红霉素 14.75mg（VDLP）", freq: "ONCE", highlight: false },
  { date: "2026-07-13", drug: "醋酸泼尼松片 17.7mg 口服", freq: "BID", highlight: false },
  { date: "2026-07-14", drug: "三联鞘注（甲氨蝶呤 + 阿糖胞苷 + 地塞米松）+ 培门冬酶", freq: "ONCE", highlight: false },
];

export const AUDIT_LOGS: AuditLogEntry[] = [
  {
    id: "AUD-9408",
    timestamp: "2026-07-15 14:22:18",
    actor: "林清",
    role: "CRA",
    site: "Site 02",
    actionLabel: "复核工作台查阅",
    actionCode: "REVIEW_OPENED",
    target: "S02-0148 · Run v2",
    detail: "进入双栏复核工作台，权限模式：脱敏受控（仅展示受试者筛选号）",
  },
  {
    id: "AUD-9405",
    timestamp: "2026-07-15 14:19:02",
    actor: "系统引擎",
    role: "自动任务",
    site: "Site 02",
    actionLabel: "AI 初筛轮次完成",
    actionCode: "RUN_COMPLETED",
    target: "S02-0148 · Run v2",
    detail: "绑定标准 V2.1；共 41 页滤除 4 页废页/重复页，文本零敏感隐私外发校验通过",
  },
  {
    id: "AUD-9399",
    timestamp: "2026-07-15 14:17:44",
    actor: "陈宁",
    role: "CRC",
    site: "Site 02",
    actionLabel: "病历隔离校验通过",
    actionCode: "DOC_VERIFIED",
    target: "S02-0148 · 检验报告",
    detail: "隔离区格式与指纹校验通过，已剥离图片位置信息并送往零留存合规解析通道",
  },
  {
    id: "AUD-9382",
    timestamp: "2026-07-14 17:04:11",
    actor: "林清",
    role: "CRA",
    site: "Site 02",
    actionLabel: "导出归档评估报告",
    actionCode: "REPORT_EXPORTED",
    target: "S02-0142 · Run v2",
    detail: "导出《入组审核评估报告》（仅保留筛选号，含 GCP 声明与签批时间戳）",
  },
  {
    id: "AUD-9350",
    timestamp: "2026-07-10 09:15:30",
    actor: "沈默",
    role: "项目管理员",
    site: "全中心",
    actionLabel: "发布入排标准版本",
    actionCode: "CRITERIA_LOCKED",
    target: "CT-2026-PED-04 · V2.1",
    detail: "导入入组审核评估表（4 条入选 + 15 条排除）并锁定只读生效版本",
  },
];

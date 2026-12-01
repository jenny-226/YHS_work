// 백엔드 a2_registry 응답과 같은 타입. 담당: YHS
import type { Evidence } from "@/lib/types/history";
import type { DriveStatus } from "@/lib/types/reader";

export type RecordStatus = "유효" | "만료 임박" | "만료";

export interface SamplePart {
  material: string;
  part: string;
  color: string;
}

export interface RecordUse {
  bl_no: string;
  model: string;
  kind: "정밀" | "서류";
  row_id: string;
}

export interface PreciseRecord {
  record_no: string;
  factory_code: string;
  factory_name: string;
  factory_address: string;
  materials: string[];
  spec_class: string;
  sample_parts: SamplePart[];
  applied_on: string | null;
  approved_on: string | null;
  expires_on: string | null;
  products: string[];
  product_names: string[];
  ntfc_no: string;
  uses: RecordUse[];
  status: RecordStatus;
  evidence: Evidence[];
  memo: string;
}

export type CandidateState = "ok" | "need_check" | "different";

export interface Candidate {
  cand_id: string;
  kind: "수입신고서" | "시험성적서";
  filename: string;
  doc_id: string;
  sha256: string;
  receipt_no: string;
  model: string;
  product_ko: string;
  product_en: string;
  materials: string[];
  material_codes: string[];
  maker_code: string;
  maker_name: string;
  maker_address: string;
  inspection_type: string;
  applied_on: string;
  approved_on: string;
  sample_parts: (SamplePart & { remark: string })[];
  status: Record<string, CandidateState>;
  previous: Record<string, string>;
  warnings: string[];
  parser: "json" | "llm" | "none";
}

export interface UploadCandidates {
  upload_id: string;
  shipper_id: string;
  candidates: Candidate[];
  drive: DriveStatus;
}

export interface CommitOut {
  shipper_id: string;
  products: number;
  records: string[];
  skipped: string[];
  already: number; // 같은 내용이 이미 등록됨(드라이브 동기화·이전 올리기)
  rejudged: number;
  drive: DriveStatus;
}

export interface AlertItem {
  expires_source?: string; // 업소코드 만료일 출처
  kind: "record" | "factory_code"; // 실적 · 해외제조업소 코드(A2-5)
  record_no: string; // kind=factory_code면 업소코드
  factory: string;
  materials: string[];
  expires_on: string;
  days_left: number;
  stage: number;
  models: string[];
  alternative: string;
  sent: boolean;
}

export type FactoryStatus = "취소" | "만료" | "만료 임박" | "확인 필요" | "유효";
export type ExpiresSource = "식약처" | "추정" | "담당자 입력" | "";

export interface FactoryCode {
  code: string;
  name: string;
  address: string;
  models: string[];
  registered_on: string | null;
  expires_on: string | null;
  expires_source: ExpiresSource;
  estimated: boolean; // 등록일 + 2년으로 계산(연장한 공장이면 틀릴 수 있음)
  days_left: number | null;
  status: FactoryStatus;
  canceled: string;
  lookup: string; // 식약처 확인 · 식약처에 없음 · 조회 전
  manual_registered_on: string | null;
  manual_expires_on: string | null;
  alerts_sent: Record<string, string>; // "90"·"30" → 보낸 날
  source: string;
}

export interface FactoryRefreshOut {
  lookup: { codes: number; found: number; missing: number; error: string };
  notify: { sent: number; pending: number; reason: string };
  items: FactoryCode[];
}

export interface AlertsOut {
  items: AlertItem[];
  summary: Record<string, number>;
  mail: { ok: boolean; reason: string };
  today: string;
}

export interface MailPreview {
  subject: string;
  body: string;
  count: number;
}

export interface SendOut {
  sent: number;
  skipped: number;
  reason: string;
}

// 드라이브 공유본 연동 (A2-4, HS 요청 11/30)
export interface LawStatus {
  loaded: boolean;
  count: number;
  file: string;
  as_of: string;
}

export interface DriveSyncOut {
  ok: boolean;
  reason: string;
  path: string;
  models: number;
  found: number;
  new: number;
  products: number;
  records: string[];
  skipped: string[];
  other: Record<string, number>;
  warnings: number;
  already: number;
  dummy: number;
  law: LawStatus;
  rejudged: number;
}

// 등록된 수입신고서 항목(제품별)
export interface ImportDeclItem {
  model: string;
  product_ko: string;
  product_en: string;
  materials: string[];
  material_codes: string[];
  maker_code: string;
  maker_name: string;
  maker_address: string;
  receipt_no: string;
  receipt_date: string;
  accepted_date: string;
  inspection_type: string;
  source: string;
}

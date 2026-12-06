// 실적·서류 등록·만료 알림 API (A2). 담당: YHS
import { api, qs } from "@/lib/api/client";
import type {
  AlertsOut,
  CandidateEdit,
  CommitOut,
  DriveSyncOut,
  FactoryCode,
  FactoryRefreshOut,
  ImportDeclItem,
  LawStatus,
  MailPreview,
  PreciseRecord,
  SendOut,
  SheetImportOut,
  UploadCandidates,
} from "@/lib/types/registry";

export const getRecords = (filters: { shipperId?: string; maker?: string; model?: string; status?: string }) =>
  api<PreciseRecord[]>(
    `/registry/records${qs({ shipper_id: filters.shipperId, maker: filters.maker, model: filters.model, status: filters.status })}`,
  );

export const patchRecord = (recordNo: string, changes: Partial<PreciseRecord>) =>
  api<PreciseRecord>(`/registry/records/${encodeURIComponent(recordNo)}`, {
    method: "PATCH",
    body: JSON.stringify({ changes }),
  });

export const lookupApproval = (recordNo: string) =>
  api<PreciseRecord>(`/registry/records/${encodeURIComponent(recordNo)}/approval`, { method: "POST" });

export function uploadRegistry(shipperId: string, files: File[]): Promise<UploadCandidates> {
  const form = new FormData();
  form.set("shipper_id", shipperId);
  for (const f of files) form.append("files", f, f.name);
  return api<UploadCandidates>("/registry/upload", { method: "POST", body: form });
}

// 등록 대기 묶음 다시 보기(드라이브·시트 이관의 검수 대기). Diff는 지금 DB 기준
export const getUpload = (uploadId: string) => api<UploadCandidates>(`/registry/upload/${encodeURIComponent(uploadId)}`);

export const commitRegistry = (uploadId: string, edits: CandidateEdit[]) =>
  api<CommitOut>(`/registry/upload/${encodeURIComponent(uploadId)}/commit`, {
    method: "POST",
    body: JSON.stringify({ edits }),
  });

export const getAlerts = (shipperId: string, withinDays?: number) =>
  api<AlertsOut>(`/registry/alerts${qs({ shipper_id: shipperId, within_days: withinDays })}`);

export const previewAlertMail = (shipperId: string) =>
  api<MailPreview>(`/registry/alerts/preview${qs({ shipper_id: shipperId })}`);

// 해외제조업소 코드 갱신 (A2-5)
// shipperId를 주면 그 화주의 수입신고서·실적에 적힌 업소코드만(HS 피드백 12/02)
export const getFactories = (withinDays?: number, shipperId?: string) =>
  api<FactoryCode[]>(`/registry/factories${qs({ within_days: withinDays, shipper_id: shipperId })}`);

export const patchFactory = (code: string, changes: { registered_on?: string | null; expires_on?: string | null }) =>
  api<FactoryCode>(`/registry/factories/${encodeURIComponent(code)}`, {
    method: "PATCH",
    body: JSON.stringify(changes),
  });

// [새로고침]: 식약처 다시 조회 → 만료 3개월·1개월 전 알림
export const refreshFactories = () => api<FactoryRefreshOut>("/registry/factories/refresh", { method: "POST" });

export const sendAlerts = (shipperId: string) =>
  api<SendOut>(`/registry/alerts/send${qs({ shipper_id: shipperId })}`, { method: "POST" });

// 드라이브 공유본 연동 (A2-4): 서류 접수 › {화주} › 현품사진 및 한글표시 사항 › {모델} 의 JSON, 법령자료 재질 코드표
export const syncDrive = (shipperId: string, force = false) =>
  api<DriveSyncOut>(`/registry/drive/sync${qs({ shipper_id: shipperId, force: force ? "true" : undefined })}`, {
    method: "POST",
  });

export const getLawStatus = () => api<LawStatus>("/registry/law/status");

export const refreshLaw = () =>
  api<LawStatus & { ok: boolean; reason: string }>("/registry/law/refresh", { method: "POST" });

export const getProducts = (shipperId: string, model?: string) =>
  api<ImportDeclItem[]>(`/registry/products${qs({ shipper_id: shipperId, model })}`);

// 표에서 칸 직접 수정(코드·날짜·재질·색상). 모델·접수번호는 제품 id라 못 고친다
export const patchProduct = (
  key: { shipperId: string; model: string; receiptNo: string },
  changes: Partial<Pick<ImportDeclItem, "materials" | "colors" | "maker_code" | "maker_name" | "receipt_date" | "accepted_date">>,
) =>
  api<ImportDeclItem>(
    `/registry/products${qs({ shipper_id: key.shipperId, model: key.model, receipt_no: key.receiptNo })}`,
    { method: "PATCH", body: JSON.stringify({ changes }) },
  );

// 기존 검역이력 시트(Supabase, 읽기만) 이관
export const importSheet = (shipperId: string) =>
  api<SheetImportOut>(`/registry/sheet/import${qs({ shipper_id: shipperId })}`, { method: "POST" });

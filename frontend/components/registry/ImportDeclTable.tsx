"use client";
// 수입신고서 등록 내역 표: 모델별 제품명·재질(재질 코드)·색상·해외제조업소·접수번호·날짜·검사 종류 (A2-1). 담당: YHS
// 빈 필수 칸(재질·해외제조업소 코드·실적접수번호, 색상 규칙 화주는 색상)은 '보완 필요'. 칸을 눌러 직접 고친다(HS 요청 12/01).
import { useCallback, useEffect, useState } from "react";

import { EditableCell } from "@/components/registry/EditableCell";
import { Badge } from "@/components/ui/Badge";
import { EmptyState, ErrorLine, Skeleton } from "@/components/ui/StateBox";
import { colors, font } from "@/components/ui/tokens";
import { fmtDate } from "@/lib/format";
import { getProducts, patchProduct } from "@/lib/api/registry";
import { REGISTRY } from "@/lib/text/registry";
import type { ImportDeclItem } from "@/lib/types/registry";

const C = REGISTRY.decls.cols;
const E = REGISTRY.cell;
const list = (s: string) =>
  s
    .split(/[,\n]/)
    .map((x) => x.trim())
    .filter(Boolean);

export function ImportDeclTable({
  shipperId,
  model,
  reloadKey,
  onChanged,
}: {
  shipperId: string;
  model: string;
  reloadKey: number;
  onChanged?: () => void;
}) {
  const [items, setItems] = useState<ImportDeclItem[] | null>(null);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(() => {
    if (!shipperId) return;
    setError(null);
    getProducts(shipperId, model || undefined)
      .then(setItems)
      .catch(setError);
  }, [shipperId, model]);

  useEffect(() => {
    setItems(null);
    load();
  }, [load, reloadKey]);

  if (error !== null) return <ErrorLine error={error} onRetry={load} />;
  if (items === null) return <Skeleton lines={3} />;
  if (items.length === 0) return <EmptyState text={REGISTRY.decls.empty} />;

  const needColor = items.some((p) => p.missing.includes("색상") || p.colors.length > 0);
  const needFix = items.filter((p) => p.missing.length).length;

  const save = async (p: ImportDeclItem, changes: Parameters<typeof patchProduct>[1]) => {
    await patchProduct({ shipperId, model: p.model, receiptNo: p.receipt_no }, changes);
    load();
    onChanged?.();
  };

  return (
    <>
      <p style={{ fontSize: font.sm, color: colors.muted, margin: "0 0 4px" }}>
        {E.hint}
        {needFix > 0 && (
          <>
            {" · "}
            <Badge tone="needInput">
              {E.needFix} {needFix}
            </Badge>
          </>
        )}
      </p>
      <div style={{ overflowX: "auto" }}>
        <table className="grid">
          <thead>
            <tr>
              <th>{C.status}</th>
              <th>{C.model}</th>
              <th>{C.product}</th>
              <th>{C.material}</th>
              {needColor && <th>{C.color}</th>}
              <th>{C.maker}</th>
              <th>{C.receipt}</th>
              <th>{C.receiptDate}</th>
              <th>{C.accepted}</th>
              <th>{C.inspection}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((p) => (
              <tr key={`${p.model}-${p.receipt_no}`}>
                <td>
                  {p.missing.length ? (
                    <Badge tone="needInput" title={p.missing.join(", ")}>
                      {E.needFix}
                    </Badge>
                  ) : (
                    <Badge tone="ok">정상</Badge>
                  )}
                </td>
                <td>{p.model || "—"}</td>
                <td>
                  <div>{p.product_ko || "—"}</div>
                  <div style={{ fontSize: font.sm, color: colors.muted }}>{p.product_en}</div>
                </td>
                <td style={{ fontSize: font.sm }}>
                  <EditableCell
                    value={p.materials.join(", ")}
                    required
                    width={220}
                    placeholder={E.list}
                    display={p.materials.map((m, i) => (
                      <div key={m}>
                        {m}{" "}
                        <span style={{ color: p.material_codes[i] ? colors.muted : colors.needCheck }}>
                          ({p.material_codes[i] || "코드 확인 필요"})
                        </span>
                      </div>
                    ))}
                    onSave={(t) => save(p, { materials: list(t) })}
                  />
                </td>
                {needColor && (
                  <td>
                    <EditableCell
                      value={p.colors.join(", ")}
                      required={p.missing.includes("색상")}
                      width={120}
                      placeholder={E.list}
                      onSave={(t) => save(p, { colors: list(t) })}
                    />
                  </td>
                )}
                <td>
                  <div>
                    {p.maker_name || "—"}{" "}
                    <EditableCell
                      value={p.maker_code}
                      required
                      width={130}
                      display={`(${p.maker_code})`}
                      onSave={(t) => save(p, { maker_code: t })}
                    />
                  </div>
                  <div style={{ fontSize: font.sm, color: colors.muted }}>{p.maker_address}</div>
                </td>
                <td>{p.receipt_no || <Badge tone="needInput">{E.needFix}</Badge>}</td>
                <td>
                  <EditableCell
                    value={p.receipt_date ?? ""}
                    display={fmtDate(p.receipt_date)}
                    width={110}
                    placeholder={E.date}
                    onSave={(t) => save(p, { receipt_date: t })}
                  />
                </td>
                <td>
                  <EditableCell
                    value={p.accepted_date ?? ""}
                    display={fmtDate(p.accepted_date)}
                    width={110}
                    placeholder={E.date}
                    onSave={(t) => save(p, { accepted_date: t })}
                  />
                </td>
                <td>{p.inspection_type ? <Badge tone={p.inspection_type === "정밀" ? "info" : "neutral"}>{p.inspection_type}</Badge> : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

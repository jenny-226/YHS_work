"use client";
// 수입신고서 등록 내역 표: 모델별 제품명·재질(재질 코드)·해외제조업소·접수번호·날짜·검사 종류 (A2-1). 담당: YHS
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { EmptyState, ErrorLine, Skeleton } from "@/components/ui/StateBox";
import { colors, font } from "@/components/ui/tokens";
import { fmtDate } from "@/lib/format";
import { getProducts } from "@/lib/api/registry";
import { REGISTRY } from "@/lib/text/registry";
import type { ImportDeclItem } from "@/lib/types/registry";

const C = REGISTRY.decls.cols;

export function ImportDeclTable({ shipperId, model, reloadKey }: { shipperId: string; model: string; reloadKey: number }) {
  const [items, setItems] = useState<ImportDeclItem[] | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!shipperId) return;
    setError(null);
    setItems(null);
    getProducts(shipperId, model || undefined)
      .then(setItems)
      .catch(setError);
  }, [shipperId, model, reloadKey]);

  if (error !== null) return <ErrorLine error={error} />;
  if (items === null) return <Skeleton lines={3} />;
  if (items.length === 0) return <EmptyState text={REGISTRY.decls.empty} />;

  return (
    <div style={{ overflowX: "auto" }}>
      <table className="grid">
        <thead>
          <tr>
            <th>{C.model}</th>
            <th>{C.product}</th>
            <th>{C.material}</th>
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
              <td>{p.model || "—"}</td>
              <td>
                <div>{p.product_ko || "—"}</div>
                <div style={{ fontSize: font.sm, color: colors.muted }}>{p.product_en}</div>
              </td>
              <td style={{ fontSize: font.sm }}>
                {p.materials.length
                  ? p.materials.map((m, i) => (
                      <div key={m}>
                        {m}{" "}
                        <span style={{ color: p.material_codes[i] ? colors.muted : colors.needCheck }}>
                          ({p.material_codes[i] || "코드 확인 필요"})
                        </span>
                      </div>
                    ))
                  : <span style={{ color: colors.needCheck }}>? 확인 필요</span>}
              </td>
              <td>
                <div>
                  {p.maker_name || "—"} {p.maker_code && `(${p.maker_code})`}
                </div>
                <div style={{ fontSize: font.sm, color: colors.muted }}>{p.maker_address}</div>
              </td>
              <td>{p.receipt_no}</td>
              <td>{fmtDate(p.receipt_date)}</td>
              <td>{fmtDate(p.accepted_date)}</td>
              <td>{p.inspection_type ? <Badge tone={p.inspection_type === "정밀" ? "info" : "neutral"}>{p.inspection_type}</Badge> : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

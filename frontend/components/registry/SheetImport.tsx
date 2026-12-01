"use client";
// 기존 검역이력 시트 이관 버튼 (HS 요청 12/01): DB(Supabase, 읽기만)의 화주 탭 행 → 제품·실적 등록.
// 빈 필수 칸은 '보완 필요'로 남고, 기존 등록과 다른 값은 Diff 검수 창에서 승인한다. 담당: YHS
import { useState } from "react";

import { DiffReviewModal } from "@/components/registry/DiffReview";
import { Button } from "@/components/ui/Button";
import { ErrorLine, Notice } from "@/components/ui/StateBox";
import { colors, font, space } from "@/components/ui/tokens";
import { importSheet } from "@/lib/api/registry";
import { REGISTRY } from "@/lib/text/registry";
import type { SheetImportOut } from "@/lib/types/registry";

const S = REGISTRY.sheet;

export function SheetImport({ shipperId, shipperName, onDone }: { shipperId: string; shipperName: string; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<SheetImportOut | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [review, setReview] = useState(false);

  const run = async () => {
    setBusy(true);
    setError(null);
    setOut(null);
    try {
      const got = await importSheet(shipperId);
      setOut(got);
      if (got.products || got.records) onDone();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ marginBottom: space.sm }}>
      <div style={{ display: "flex", alignItems: "center", gap: space.sm, flexWrap: "wrap" }}>
        <Button small disabled={!shipperId || busy} onClick={run}>
          {busy ? S.busy : S.button}
        </Button>
        <span style={{ fontSize: font.sm, color: colors.muted }}>{S.hint}</span>
      </div>
      {error !== null && <ErrorLine error={error} onRetry={run} />}
      {out && !out.ok && <Notice tone="warn">{S.failed(out.reason)}</Notice>}
      {out?.ok && (
        <Notice>
          {S.done({ rows: out.rows, products: out.products, records: out.records, already: out.already, needFix: out.need_fix })}
          {Object.keys(out.skipped).length > 0 && ` · 건너뜀: ${S.skipped(out.skipped)}`}
        </Notice>
      )}
      {out?.ok && out.pending > 0 && out.pending_upload_id && (
        <Notice tone="warn">
          {REGISTRY.diff.pending(out.pending)}{" "}
          <Button small variant="primary" onClick={() => setReview(true)}>
            {REGISTRY.diff.review}
          </Button>
        </Notice>
      )}
      {review && out && (
        <DiffReviewModal
          uploadId={out.pending_upload_id}
          shipperName={shipperName}
          onClose={() => setReview(false)}
          onDone={() => {
            setOut({ ...out, pending: 0 });
            onDone();
          }}
        />
      )}
    </div>
  );
}

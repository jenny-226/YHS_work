"use client";
// 드라이브 공유본 자동 가져오기 (A2-4, HS 요청 11/30): 탭을 열면 바로
// 서류 접수 › {화주} › 현품사진 및 한글표시 사항 › {모델} 의 수입신고서·시험성적서·정밀실적 JSON을 등록한다.
// 버튼 없음. 이미 가져온 파일은 백엔드가 건너뛴다. 결과는 한 줄로만 보인다. 담당: YHS
// 기존 등록과 값이 다른 서류는 백엔드가 바로 덮지 않고 검수 대기로 돌린다 → [검수하기]로 Diff 검수 창(HS 요청 12/01).
import { useEffect, useRef, useState } from "react";

import { DiffReviewModal } from "@/components/registry/DiffReview";
import { Button } from "@/components/ui/Button";

import { Notice } from "@/components/ui/StateBox";
import { colors, font, space } from "@/components/ui/tokens";
import { syncDrive } from "@/lib/api/registry";
import { REGISTRY } from "@/lib/text/registry";
import type { DriveSyncOut } from "@/lib/types/registry";

const D = REGISTRY.drive;

export function DriveSync({ shipperIds, onDone }: { shipperIds: string[]; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<(DriveSyncOut & { shipper_id: string })[]>([]);
  const [review, setReview] = useState<{ uploadId: string; shipperId: string } | null>(null);
  const done = useRef(onDone);
  done.current = onDone;
  const key = shipperIds.join(",");

  useEffect(() => {
    const ids = key ? key.split(",") : [];
    if (!ids.length) return;
    let alive = true;
    setBusy(true);
    setResults([]);
    Promise.all(
      ids.map((id) =>
        syncDrive(id)
          .then((o) => ({ ...o, shipper_id: id }))
          .catch(() => null),
      ),
    )
      .then((outs) => {
        if (!alive) return;
        const got = outs.filter((o): o is DriveSyncOut & { shipper_id: string } => o !== null);
        setResults(got);
        if (got.some((o) => o.ok && o.new > 0)) done.current();
      })
      .finally(() => alive && setBusy(false));
    return () => {
      alive = false;
    };
  }, [key]);

  const fresh = results.filter((r) => r.ok && r.new > 0);
  const failed = results.filter((r) => !r.ok);
  const law = results.find((r) => r.law)?.law;
  const pdf = results.reduce((n, r) => n + (r.other.pdf ?? 0), 0);
  const warnings = results.reduce((n, r) => n + r.warnings, 0);
  const already = results.reduce((n, r) => n + (r.already ?? 0), 0);
  const dummy = results.reduce((n, r) => n + (r.dummy ?? 0), 0);

  return (
    <div style={{ marginBottom: space.sm, fontSize: font.sm, color: colors.muted }}>
      {busy && <div>{D.syncing}</div>}
      {!busy && results.length > 0 && (
        <div>
          {fresh.length
            ? fresh
                .map((r) =>
                  D.done({
                    models: r.models,
                    found: r.found,
                    fresh: r.new,
                    products: r.products,
                    records: new Set(r.records).size,
                  }),
                )
                .join(" · ")
            : D.upToDate}
          {law && ` · ${D.law(law.count, law.file)}`}
        </div>
      )}
      {!busy && (D.other(pdf) || D.warnings(warnings) || D.already(already) || D.dummy(dummy)) && (
        <div>{[D.dummy(dummy), D.already(already), D.other(pdf), D.warnings(warnings)].filter(Boolean).join(" ")}</div>
      )}
      {!busy && failed.length > 0 && <Notice tone="warn">{D.failed(failed.map((f) => f.reason).join(" / "))}</Notice>}
      {!busy &&
        results
          .filter((r) => r.pending > 0 && r.pending_upload_id)
          .map((r) => (
            <Notice key={r.shipper_id} tone="warn">
              {REGISTRY.diff.pending(r.pending)}{" "}
              <Button small variant="primary" onClick={() => setReview({ uploadId: r.pending_upload_id, shipperId: r.shipper_id })}>
                {REGISTRY.diff.review}
              </Button>
            </Notice>
          ))}
      {review && (
        <DiffReviewModal
          uploadId={review.uploadId}
          shipperName={review.shipperId}
          onClose={() => setReview(null)}
          onDone={() => {
            setResults((rs) => rs.map((r) => (r.shipper_id === review.shipperId ? { ...r, pending: 0 } : r)));
            done.current();
          }}
        />
      )}
    </div>
  );
}

"use client";
// 겹치는 서류 Diff 검수 (HS 요청 12/01): 기존 DB와 다른 칸(바뀐 값·새로 채운 값)만 보이고, 체크한 칸만 반영한다. 담당: YHS
// - DiffList: 후보 1건의 다른 칸 표(올리기 창 RecordUpload도 같이 쓴다)
// - DiffReviewModal: 드라이브 동기화·시트 이관이 검수 대기로 돌린 묶음(pending_upload_id)을 열어 승인
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import { ErrorLine, Notice, Skeleton } from "@/components/ui/StateBox";
import { colors, font, space } from "@/components/ui/tokens";
import { commitRegistry, getUpload } from "@/lib/api/registry";
import { T } from "@/lib/text/common";
import { REGISTRY } from "@/lib/text/registry";
import type { Candidate, CandidateEdit, DiffItem, UploadCandidates } from "@/lib/types/registry";

const D = REGISTRY.diff;

export const diffKey = (x: DiffItem) => `${x.target}.${x.field}`;
/** 처음엔 다른 칸을 모두 체크해 둔다(담당자가 풀면 기존 값 유지) */
export const allKeys = (c: Candidate) => c.diff.map(diffKey);

export function DiffList({
  cand,
  accepted,
  onChange,
  disabled = false,
}: {
  cand: Candidate;
  accepted: string[];
  onChange: (keys: string[]) => void;
  disabled?: boolean;
}) {
  if (!cand.diff.length) {
    return cand.existing.length ? <div style={{ fontSize: font.sm, color: colors.muted }}>{D.same}</div> : null;
  }
  const toggle = (k: string) => onChange(accepted.includes(k) ? accepted.filter((x) => x !== k) : [...accepted, k]);
  return (
    <div style={{ marginTop: space.xs }}>
      <div style={{ display: "flex", alignItems: "center", gap: space.sm, fontSize: font.sm, marginBottom: 2 }}>
        <strong>{D.existing(cand.diff.length)}</strong>
        <Button small variant="ghost" disabled={disabled} onClick={() => onChange(allKeys(cand))}>
          {D.all}
        </Button>
        <Button small variant="ghost" disabled={disabled} onClick={() => onChange([])}>
          {D.none}
        </Button>
      </div>
      <table className="grid" style={{ fontSize: font.sm }}>
        <thead>
          <tr>
            <th>{D.cols.apply}</th>
            <th>{D.cols.field}</th>
            <th>{D.cols.old}</th>
            <th>{D.cols.next}</th>
          </tr>
        </thead>
        <tbody>
          {cand.diff.map((x) => {
            const k = diffKey(x);
            const on = accepted.includes(k);
            const filled = x.change === "filled";
            const tone = filled
              ? { bg: colors.okSoft, fg: colors.ok }
              : { bg: colors.editedSoft, fg: colors.edited };
            return (
              <tr key={k} style={{ opacity: on ? 1 : 0.55 }}>
                <td>
                  <input type="checkbox" checked={on} disabled={disabled} onChange={() => toggle(k)} aria-label={`${x.label} ${D.cols.apply}`} />
                </td>
                <td>
                  <div>{x.label}</div>
                  <div style={{ color: colors.muted }}>{D.target[x.target] ?? x.target}</div>
                </td>
                <td style={{ color: colors.muted, textDecoration: on && !filled ? "line-through" : undefined }}>
                  {x.old || D.empty}
                </td>
                <td style={{ background: tone.bg, color: tone.fg, fontWeight: 600 }}>
                  <Badge tone={filled ? "ok" : "edited"}>{filled ? D.filled : D.changed}</Badge> {x.new}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function DiffReviewModal({
  uploadId,
  shipperName,
  onClose,
  onDone,
}: {
  uploadId: string;
  shipperName: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const [data, setData] = useState<UploadCandidates | null>(null);
  const [accept, setAccept] = useState<Record<string, string[]>>({});
  const [skip, setSkip] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");

  useEffect(() => {
    getUpload(uploadId)
      .then((d) => {
        setData(d);
        setAccept(Object.fromEntries(d.candidates.map((c) => [c.cand_id, allKeys(c)])));
      })
      .catch(setError);
  }, [uploadId]);

  const approve = async () => {
    if (!data) return;
    setBusy(true);
    setError(null);
    try {
      const edits: CandidateEdit[] = data.candidates.map((c) =>
        skip[c.cand_id] ? { cand_id: c.cand_id, skip: true } : { cand_id: c.cand_id, accept: accept[c.cand_id] ?? [] },
      );
      const out = await commitRegistry(uploadId, edits);
      setDone(D.done(out.products, out.records.length));
      onDone();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title={D.title(shipperName, data?.candidates.length ?? 0)}
      width={980}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>{done ? T.close : T.cancel}</Button>
          <Button variant="primary" disabled={!data || busy || Boolean(done) || !data.candidates.length} onClick={approve}>
            {busy ? D.approving : D.approve}
          </Button>
        </>
      }
    >
      <p style={{ fontSize: font.sm, color: colors.muted, marginTop: 0 }}>{D.hint}</p>
      {data === null && error === null && <Skeleton lines={4} />}
      {data && data.candidates.length === 0 && <p style={{ color: colors.muted }}>{D.nothing}</p>}
      {data?.candidates.map((c) => (
        <section
          key={c.cand_id}
          style={{
            border: `1px solid ${colors.border}`,
            borderRadius: 8,
            padding: space.sm,
            marginBottom: space.sm,
            opacity: skip[c.cand_id] ? 0.45 : 1,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: space.sm, flexWrap: "wrap" }}>
            <Badge tone="info">{c.kind}</Badge>
            <strong>{c.model || "—"}</strong>
            <span style={{ fontFamily: "monospace" }}>{c.receipt_no}</span>
            <span style={{ color: colors.muted, fontSize: font.sm }}>{c.filename}</span>
            {c.missing.length > 0 && <Badge tone="needInput">{D.missing(c.missing)}</Badge>}
            <span style={{ marginLeft: "auto" }}>
              <Button small variant="ghost" disabled={Boolean(done)} onClick={() => setSkip({ ...skip, [c.cand_id]: !skip[c.cand_id] })}>
                {skip[c.cand_id] ? D.unskip : D.skip}
              </Button>
            </span>
          </div>
          <DiffList
            cand={c}
            accepted={accept[c.cand_id] ?? []}
            disabled={Boolean(done) || Boolean(skip[c.cand_id])}
            onChange={(keys) => setAccept({ ...accept, [c.cand_id]: keys })}
          />
        </section>
      ))}
      {error !== null && <ErrorLine error={error} />}
      {done && <Notice>{done}</Notice>}
    </Modal>
  );
}

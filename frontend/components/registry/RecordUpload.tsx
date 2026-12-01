"use client";
// 수입신고서·성적서 올리기 → 등록 후보 → 등록 (DESIGN 6장, 시나리오 b). 담당: YHS
// 기존 DB와 겹치는 서류는 바로 덮어쓰지 않고 Diff(바뀐 값·새로 채운 값)를 보여 체크한 칸만 반영한다(HS 요청 12/01).
import { Fragment, useRef, useState } from "react";

import { DiffList, allKeys } from "@/components/registry/DiffReview";
import { Badge } from "@/components/ui/Badge";

import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import { ErrorLine, Notice } from "@/components/ui/StateBox";
import { colors, font, space } from "@/components/ui/tokens";
import { fmtDate } from "@/lib/format";
import { commitRegistry, uploadRegistry } from "@/lib/api/registry";
import { T } from "@/lib/text/common";
import { REGISTRY } from "@/lib/text/registry";
import type { Candidate, CandidateEdit, CandidateState, UploadCandidates } from "@/lib/types/registry";

const R = REGISTRY.candidates;

function mark(state: CandidateState | undefined, prev?: string) {
  if (state === "different")
    return { style: { color: colors.edited, background: colors.editedSoft }, text: "✎", title: prev ? R.previous(prev) : R.different };
  if (state === "need_check")
    return { style: { color: colors.needCheck, background: colors.needCheckSoft }, text: "?", title: R.needCheck };
  return { style: {}, text: "✓", title: "" };
}

type Edit = CandidateEdit;

export function RecordUpload({
  shipperId,
  shipperName,
  onClose,
  onDone,
}: {
  shipperId: string;
  shipperName: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [data, setData] = useState<UploadCandidates | null>(null);
  const [edits, setEdits] = useState<Record<string, Edit>>({});
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState("");
  const [accept, setAccept] = useState<Record<string, string[]>>({});
  const input = useRef<HTMLInputElement>(null);

  const pick = async (files: FileList | null) => {
    if (!files?.length) return;
    setBusy(true);
    setError(null);
    try {
      const got = await uploadRegistry(shipperId, Array.from(files));
      setData(got);
      setEdits({});
      setAccept(Object.fromEntries(got.candidates.map((c) => [c.cand_id, allKeys(c)])));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  const val = (c: Candidate, k: keyof Candidate): string => {
    const e = edits[c.cand_id];
    const v = e && k in e ? e[k] : c[k];
    return Array.isArray(v) ? v.join(", ") : String(v ?? "");
  };

  const set = (c: Candidate, k: keyof Candidate, v: string) => {
    const value = k === "materials" ? v.split(",").map((x) => x.trim()).filter(Boolean) : v;
    setEdits({ ...edits, [c.cand_id]: { ...edits[c.cand_id], cand_id: c.cand_id, [k]: value } });
  };

  const register = async () => {
    if (!data) return;
    setBusy(true);
    setError(null);
    try {
      // 겹치는 후보는 체크한 칸(accept)만 반영. 뺀 후보는 skip만 보낸다
      const list: CandidateEdit[] = data.candidates.map((c) => {
        const e = edits[c.cand_id] ?? { cand_id: c.cand_id };
        if (e.skip || !c.diff.length) return e;
        return { ...e, cand_id: c.cand_id, accept: accept[c.cand_id] ?? allKeys(c) };
      });
      const out = await commitRegistry(data.upload_id, list);
      const skipped = out.drive_skipped?.length ? ` · ${out.drive_skipped.length}건은 드라이브 폴더가 없어 사본을 올리지 않음` : "";
      setDone(R.done(out.products, out.records.length, out.rejudged, out.already) + skipped);
      onDone();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  const inputCell = (c: Candidate, k: keyof Candidate, width = 140) => {
    const m = mark(c.status[k as string], c.previous[k as string]);
    return (
      <span style={{ display: "flex", gap: 2, alignItems: "center", ...m.style }} title={m.title}>
        <span aria-hidden>{m.text}</span>
        <input value={val(c, k)} onChange={(e) => set(c, k, e.target.value)} style={{ width, padding: 2, fontSize: font.sm }} />
      </span>
    );
  };

  return (
    <Modal
      title={R.title(data ? `${shipperName} · ${data.candidates.length}건` : shipperName)}
      width={1080}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>{done ? T.close : T.cancel}</Button>
          <Button variant="primary" disabled={!data || busy || Boolean(done)} onClick={register}>
            {busy && data ? R.registering : R.register}
          </Button>
        </>
      }
    >
      {!data && (
        <div style={{ textAlign: "center", padding: space.lg, border: `2px dashed ${colors.border}`, borderRadius: 8 }}>
          <p>{R.drop}</p>
          <Button onClick={() => input.current?.click()} disabled={busy}>
            {busy ? R.reading : "파일 고르기"}
          </Button>
          <input ref={input} type="file" multiple hidden accept=".pdf,.json" onChange={(e) => pick(e.target.files)} />
        </div>
      )}
      {data && (
        <>
          <p style={{ fontSize: font.sm, color: colors.muted, marginTop: 0 }}>{R.hint}</p>
          <div style={{ overflowX: "auto" }}>
            <table className="grid">
              <thead>
                <tr>
                  <th>{R.cols.kind}</th>
                  <th>{R.cols.product}</th>
                  <th>{R.cols.material}</th>
                  <th>{R.cols.maker}</th>
                  <th>{R.cols.inspection}</th>
                  <th>{R.cols.record}</th>
                  <th>{R.cols.approved}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {data.candidates.map((c) => {
                  const skip = edits[c.cand_id]?.skip;
                  return (
                    <Fragment key={c.cand_id}>
                    <tr style={{ opacity: skip ? 0.4 : 1 }}>
                      <td style={{ fontSize: font.sm }}>
                        {c.kind}
                        <div style={{ color: colors.muted }}>{c.filename}</div>
                        {c.existing.length > 0 && <Badge tone={c.diff.length ? "edited" : "neutral"}>{c.diff.length ? REGISTRY.diff.existing(c.diff.length) : REGISTRY.diff.same}</Badge>}
                        {c.missing.length > 0 && <div><Badge tone="needInput">{REGISTRY.diff.missing(c.missing)}</Badge></div>}
                        {c.warnings.map((w) => (
                          <div key={w} style={{ color: colors.needCheck }}>
                            ? {w}
                          </div>
                        ))}
                      </td>
                      <td>
                        {c.kind === "수입신고서" ? inputCell(c, "product_ko", 160) : inputCell(c, "model", 100)}
                        {c.model && <div style={{ fontSize: font.sm, color: colors.muted }}>{c.model}</div>}
                      </td>
                      <td>{inputCell(c, "materials", 200)}</td>
                      <td>
                        {inputCell(c, "maker_code", 110)}
                        <div style={{ fontSize: font.sm, color: colors.muted }}>{c.maker_name}</div>
                      </td>
                      <td>{inputCell(c, "inspection_type", 60)}</td>
                      <td>{inputCell(c, "receipt_no", 120)}</td>
                      <td>{c.approved_on ? fmtDate(c.approved_on) : <span style={{ color: colors.needCheck }}>?</span>}</td>
                      <td>
                        <Button
                          small
                          variant="ghost"
                          onClick={() => setEdits({ ...edits, [c.cand_id]: { ...edits[c.cand_id], cand_id: c.cand_id, skip: !skip } })}
                        >
                          {skip ? "되살리기" : R.skip}
                        </Button>
                      </td>
                    </tr>
                    {c.diff.length > 0 && !skip && (
                      <tr>
                        <td colSpan={8} style={{ background: colors.bgSubtle }}>
                          <DiffList
                            cand={c}
                            accepted={accept[c.cand_id] ?? []}
                            disabled={Boolean(done)}
                            onChange={(keys) => setAccept({ ...accept, [c.cand_id]: keys })}
                          />
                        </td>
                      </tr>
                    )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
          {!data.drive.ok && <Notice>{T.integrations.driveOff}</Notice>}
        </>
      )}
      {error !== null && <ErrorLine error={error} />}
      {done && <Notice>{done}</Notice>}
    </Modal>
  );
}

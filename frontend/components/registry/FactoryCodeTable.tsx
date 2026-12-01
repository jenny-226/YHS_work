"use client";
// 해외제조업소 코드 표 (DESIGN 6장, A2-5): 업소코드·공장명·등록일·만료일·출처·남은 날·상태·3개월/1개월 알림 발송일,
// 날짜 직접 입력, [새로고침](식약처 다시 조회 → 알림). 만료일·상태 계산은 백엔드(factory_codes). 담당: YHS
import { Fragment, useCallback, useEffect, useState } from "react";

import { Badge, type Tone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ErrorLine, Notice, Skeleton } from "@/components/ui/StateBox";
import { colors, font, space } from "@/components/ui/tokens";
import { fmtDate } from "@/lib/format";
import { getFactories, patchFactory, refreshFactories } from "@/lib/api/registry";
import { REGISTRY } from "@/lib/text/registry";
import type { FactoryCode, FactoryStatus } from "@/lib/types/registry";

const F = REGISTRY.factories;
const TONE: Record<FactoryStatus, Tone> = {
  취소: "mismatch",
  만료: "mismatch",
  "만료 임박": "edited",
  "확인 필요": "needCheck",
  유효: "ok",
};

function SourceCell({ f }: { f: FactoryCode }) {
  if (!f.expires_source) return <span style={{ color: colors.muted }}>—</span>;
  return (
    <span>
      {f.expires_source}
      {f.estimated && f.expires_source !== "추정" && (
        <span style={{ marginLeft: 4 }}>
          <Badge tone="needCheck">{F.estimated}</Badge>
        </span>
      )}
    </span>
  );
}

function EditRow({ f, onSaved, onCancel }: { f: FactoryCode; onSaved: (msg: string) => void; onCancel: () => void }) {
  const [reg, setReg] = useState(f.manual_registered_on ?? "");
  const [exp, setExp] = useState(f.manual_expires_on ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const save = async (registered: string | null, expires: string | null) => {
    setBusy(true);
    setError(null);
    try {
      await patchFactory(f.code, { registered_on: registered, expires_on: expires });
      onSaved(F.saved(f.code));
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  };

  return (
    <tr>
      <td colSpan={9} style={{ background: colors.bgSubtle }}>
        <div style={{ display: "flex", gap: space.sm, alignItems: "center", flexWrap: "wrap" }}>
          <label>
            {F.inputRegistered} <input type="date" value={reg} onChange={(e) => setReg(e.target.value)} />
          </label>
          <label>
            {F.inputExpires} <input type="date" value={exp} onChange={(e) => setExp(e.target.value)} />
          </label>
          <Button small variant="primary" disabled={busy} onClick={() => save(reg || null, exp || null)}>
            {F.save}
          </Button>
          <Button small disabled={busy} onClick={() => save(null, null)}>
            {F.clearAll}
          </Button>
          <Button small variant="ghost" onClick={onCancel}>
            {F.cancel}
          </Button>
        </div>
        <div style={{ fontSize: font.sm, color: colors.muted, marginTop: space.xs }}>{F.inputHint}</div>
        {error !== null && <ErrorLine error={error} />}
      </td>
    </tr>
  );
}

export function FactoryCodeTable({ reloadKey, onChanged }: { reloadKey: number; onChanged: () => void }) {
  const [rows, setRows] = useState<FactoryCode[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [warn, setWarn] = useState("");

  const load = useCallback(() => {
    setError(null);
    getFactories().then(setRows).catch(setError);
  }, []);

  useEffect(() => {
    load();
  }, [load, reloadKey]);

  const refresh = async () => {
    setBusy(true);
    setMsg("");
    setWarn("");
    try {
      const out = await refreshFactories();
      setRows(out.items);
      if (out.lookup.error) setWarn(F.lookupFailed(out.lookup.error));
      setMsg(F.refreshed({ ...out.lookup, ...out.notify }));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section>
      <div style={{ display: "flex", alignItems: "center", gap: space.sm }}>
        <strong>{F.title}</strong>
        <span style={{ marginLeft: "auto" }}>
          <Button small disabled={busy} onClick={refresh}>
            {busy ? F.refreshing : F.refresh}
          </Button>
        </span>
      </div>
      <p style={{ color: colors.muted, fontSize: font.sm, margin: `${space.xs}px 0` }}>{F.note}</p>
      {warn && <Notice tone="warn">{warn}</Notice>}
      {msg && <Notice>{msg}</Notice>}
      {error !== null && <ErrorLine error={error} onRetry={load} />}
      {rows === null && error === null && <Skeleton lines={3} />}
      {rows && rows.length === 0 && <p style={{ color: colors.muted }}>{F.empty}</p>}
      {rows && rows.length > 0 && (
        <div style={{ overflowX: "auto" }}>
          <table className="grid">
            <thead>
              <tr>
                <th>{F.cols.code}</th>
                <th>{F.cols.name}</th>
                <th>{F.cols.registered}</th>
                <th>{F.cols.expires}</th>
                <th>{F.cols.source}</th>
                <th>{F.cols.days}</th>
                <th>{F.cols.status}</th>
                <th>{F.cols.alerts}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.map((f) => {
                const dead = f.status === "만료" || f.status === "취소";
                return (
                  <Fragment key={f.code}>
                    <tr style={{ color: dead ? colors.expired : undefined }}>
                      <td>{f.code}</td>
                      <td>
                        <div>{f.name || "—"}</div>
                        <div style={{ fontSize: font.sm, color: colors.muted }}>
                          {F.cols.models}: {f.models.join(", ") || "—"} · {f.lookup}
                        </div>
                      </td>
                      <td>
                        {fmtDate(f.registered_on) || "—"}
                        {f.manual_registered_on && <span style={{ fontSize: font.sm, color: colors.muted }}> ({F.manual})</span>}
                      </td>
                      <td style={{ textDecoration: dead ? "line-through" : "none" }}>
                        {f.expires_on ? fmtDate(f.expires_on) : <span style={{ color: colors.needCheck }}>? {F.unknown}</span>}
                      </td>
                      <td>
                        <SourceCell f={f} />
                      </td>
                      <td>{F.days(f.days_left)}</td>
                      <td>
                        <Badge tone={TONE[f.status]}>{f.status}</Badge>
                        {f.canceled && <div style={{ fontSize: font.sm, color: colors.muted }}>{f.canceled}</div>}
                      </td>
                      <td style={{ fontSize: font.sm, whiteSpace: "nowrap" }}>
                        3개월 {F.sent(f.alerts_sent["90"])}
                        <br />
                        1개월 {F.sent(f.alerts_sent["30"])}
                      </td>
                      <td>
                        <Button small variant="ghost" onClick={() => setEditing(editing === f.code ? null : f.code)}>
                          {F.edit}
                        </Button>
                      </td>
                    </tr>
                    {editing === f.code && (
                      <EditRow
                        f={f}
                        onCancel={() => setEditing(null)}
                        onSaved={(m) => {
                          setEditing(null);
                          setMsg(m);
                          load();
                          onChanged();
                        }}
                      />
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

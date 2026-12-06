"use client";
// 탭 2. 서류 등록·만료 알림 — 한 화면(HS 피드백 12/02·12/03: 사이드바 세부 화면 없앰)
// 위에서 [해외제조업소 코드 | 정밀검사 실적]을 고르고, 처음에는 전체(1개월·3개월 이하·유효)를 보여 준 뒤
// 드롭다운으로 구간(만료 포함)을 고른다. 화주를 고르면 그 화주 자료에 적힌 것만. 배치만 한다. 담당: YHS
import { useCallback, useEffect, useState } from "react";

import { DriveSync } from "@/components/registry/DriveSync";
import { ExpiryAlerts } from "@/components/registry/ExpiryAlerts";
import { ExpiryBoard } from "@/components/registry/ExpiryBoard";
import { RecordTable } from "@/components/registry/RecordTable";
import { RecordUpload } from "@/components/registry/RecordUpload";
import { SheetImport } from "@/components/registry/SheetImport";
import { Button } from "@/components/ui/Button";
import { Card, PageHeader, StatCard, StatGrid } from "@/components/ui/Card";
import { EmptyState, ErrorLine, Skeleton } from "@/components/ui/StateBox";
import { space } from "@/components/ui/tokens";
import { shippers as getShippers } from "@/lib/api/core";
import { getRecords } from "@/lib/api/registry";
import { T } from "@/lib/text/common";
import { REGISTRY } from "@/lib/text/registry";
import type { Shipper } from "@/lib/types/core";
import type { PreciseRecord } from "@/lib/types/registry";
import { SHIPPER_KEY, rememberShipper } from "@/lib/hooks/useShipper";

type Mode = "factory" | "record";
const MODES: Mode[] = ["factory", "record"];

// 다른 화면의 링크(/registry/#record 등)로 들어오면 그 항목을 먼저 연다
function modeFromHash(): Mode {
  const h = window.location.hash.replace("#", "");
  return h === "record" ? "record" : "factory";
}

export default function RegistryPage() {
  const [shippers, setShippers] = useState<Shipper[]>([]);
  const [shipperId, setShipperId] = useState("");
  const [mode, setMode] = useState<Mode>("factory");
  const [maker, setMaker] = useState("");
  const [model, setModel] = useState("");
  const [status, setStatus] = useState("사용 가능");
  const [records, setRecords] = useState<PreciseRecord[] | null>(null);
  const [all, setAll] = useState<PreciseRecord[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [upload, setUpload] = useState(false);
  const [boardKey, setBoardKey] = useState(0);

  useEffect(() => {
    setMode(modeFromHash());
    const onHash = () => setMode(modeFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    getShippers()
      .then((list) => {
        setShippers(list);
        const saved = window.localStorage.getItem(SHIPPER_KEY);
        setShipperId(list.find((s) => s.shipper_id === saved)?.shipper_id ?? list[0]?.shipper_id ?? "");
      })
      .catch(setError);
  }, []);

  const load = useCallback(() => {
    if (!shipperId || mode !== "record") return;
    setError(null);
    getRecords({ shipperId, maker, model, status }).then(setRecords).catch(setError);
    getRecords({ shipperId, status: "" }).then(setAll).catch(setError);
  }, [shipperId, mode, maker, model, status]);

  useEffect(() => {
    const t = window.setTimeout(load, 250); // 검색어 입력 중에는 잠깐 기다린다
    return () => window.clearTimeout(t);
  }, [load]);

  const name = shippers.find((s) => s.shipper_id === shipperId)?.display_name ?? shipperId;
  const changed = useCallback(() => {
    load();
    setBoardKey((k) => k + 1);
  }, [load]);
  const count = (st: string) => (all ? all.filter((r) => r.status === st).length : null);

  const pickMode = (m: Mode) => {
    setMode(m);
    window.history.replaceState(null, "", `#${m}`);
  };

  return (
    <div>
      <PageHeader
        title={REGISTRY.title}
        sub={REGISTRY.sub}
        actions={
          <div style={{ display: "flex", gap: space.sm, alignItems: "center", flexWrap: "wrap" }}>
            <select
              value={shipperId}
              onChange={(e) => {
                setShipperId(e.target.value);
                rememberShipper(e.target.value);
              }}
              style={{ padding: space.xs }}
              aria-label={T.shipper}
            >
              {shippers.map((s) => (
                <option key={s.shipper_id} value={s.shipper_id}>
                  {s.display_name}
                </option>
              ))}
            </select>
            <Button variant="primary" disabled={!shipperId} onClick={() => setUpload(true)}>
              {REGISTRY.upload}
            </Button>
          </div>
        }
      />

      {/* [해외제조업소 코드 | 정밀검사 실적] */}
      <div role="tablist" aria-label={REGISTRY.modeLabel} style={{ display: "flex", gap: space.xs, marginBottom: space.md }}>
        {MODES.map((m) => (
          <Button key={m} role="tab" aria-selected={mode === m} variant={mode === m ? "primary" : "default"} onClick={() => pickMode(m)}>
            {REGISTRY.modes[m]}
          </Button>
        ))}
      </div>

      {error !== null && <ErrorLine error={error} onRetry={load} />}
      {!shipperId && error === null && (
        <Card>
          <EmptyState text={T.pickShipper} />
        </Card>
      )}

      {shipperId && (
        <Card title={REGISTRY.modes[mode]}>
          <ExpiryBoard key={mode} shipperId={shipperId} shipperName={name} reloadKey={boardKey} kinds={[mode]} />
        </Card>
      )}

      {shipperId && mode === "record" && (
        <>
          <StatGrid>
            <StatCard label={REGISTRY.stats.all} value={all?.length ?? null} tone="info" />
            <StatCard label={REGISTRY.stats.valid} value={count("유효")} tone="ok" />
            <StatCard label={REGISTRY.stats.soon} value={count("만료 임박")} tone="warn" />
            <StatCard label={REGISTRY.stats.expired} value={count("만료")} tone="neutral" />
          </StatGrid>
          <Card>
            <DriveSync shipperIds={[shipperId]} onDone={changed} />
            <SheetImport shipperId={shipperId} shipperName={name} onDone={changed} />
            <div style={{ display: "flex", gap: space.sm, alignItems: "center", flexWrap: "wrap", marginBottom: space.sm }}>
              <input placeholder={REGISTRY.filters.maker} value={maker} onChange={(e) => setMaker(e.target.value)} style={{ padding: space.xs }} />
              <input placeholder={REGISTRY.filters.model} value={model} onChange={(e) => setModel(e.target.value)} style={{ padding: space.xs }} />
              <select value={status} onChange={(e) => setStatus(e.target.value)} style={{ padding: space.xs }} aria-label={REGISTRY.filters.status}>
                <option value="사용 가능">사용 가능(유효·만료 임박)</option>
                <option value="">{REGISTRY.filters.all}</option>
                <option value="유효">유효</option>
                <option value="만료 임박">만료 임박</option>
                <option value="만료">만료</option>
              </select>
            </div>
            {records === null && error === null && <Skeleton lines={4} />}
            {records && records.length === 0 && (
              <EmptyState
                text={REGISTRY.empty}
                action={
                  <Button variant="primary" onClick={() => setUpload(true)}>
                    {REGISTRY.upload}
                  </Button>
                }
              />
            )}
            {records && records.length > 0 && <RecordTable records={records} onChanged={changed} />}
          </Card>
          <ExpiryAlerts shipperId={shipperId} reloadKey={boardKey} />
        </>
      )}

      {shipperId && mode === "factory" && (
        <Card>
          <DriveSync shipperIds={[shipperId]} onDone={changed} />
        </Card>
      )}

      {upload && <RecordUpload shipperId={shipperId} shipperName={name} onClose={() => setUpload(false)} onDone={changed} />}
    </div>
  );
}

"use client";
// 드라이브 공유본 자동 가져오기 (A2-4, HS 요청 11/30): 탭을 열면 바로
// 서류 접수 › {화주} › 현품사진 및 한글표시 사항 › {모델} 의 수입신고서·시험성적서·정밀실적 JSON을 등록한다.
// 버튼 없음. 이미 가져온 파일은 백엔드가 건너뛴다. 결과는 한 줄로만 보인다. 담당: YHS
import { useEffect, useRef, useState } from "react";

import { Notice } from "@/components/ui/StateBox";
import { colors, font, space } from "@/components/ui/tokens";
import { syncDrive } from "@/lib/api/registry";
import { REGISTRY } from "@/lib/text/registry";
import type { DriveSyncOut } from "@/lib/types/registry";

const D = REGISTRY.drive;

export function DriveSync({ shipperIds, onDone }: { shipperIds: string[]; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<DriveSyncOut[]>([]);
  const done = useRef(onDone);
  done.current = onDone;
  const key = shipperIds.join(",");

  useEffect(() => {
    const ids = key ? key.split(",") : [];
    if (!ids.length) return;
    let alive = true;
    setBusy(true);
    setResults([]);
    Promise.all(ids.map((id) => syncDrive(id).catch((): DriveSyncOut | null => null)))
      .then((outs) => {
        if (!alive) return;
        const got = outs.filter((o): o is DriveSyncOut => o !== null);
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
    </div>
  );
}

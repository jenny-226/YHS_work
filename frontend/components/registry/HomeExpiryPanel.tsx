"use client";
// 홈(전체 현황) 마감 패널: 2번 탭과 같은 항목(useExpiryItems)·같은 구간 기준을 쓴다. 담당: YHS
// - 먼저 해외제조업소 코드·정밀검사 실적의 1개월 이하·3개월 이하 건수를 급한 순서(1개월 → 3개월)로 한눈에 보인다.
// - 드롭다운에서 기간(1개월 / 3개월)을 고르면 그 목록을 펼친다. 건수 칸을 눌러도 같은 목록이 펼쳐진다(HS 요청 12/03).
// - 만료일 근거가 없는 항목(확인 필요)·만료된 항목은 홈 집계에 넣지 않는다(2번 탭 [구간]에서 조회). 카드를 누르면 2번 탭으로 간다.
// - 홈 페이지(app/page.tsx, KHS)는 이 부품을 props(shipperId, shipperName)만 넘겨 배치한다(RULES 6장).
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { fmtDay } from "@/components/registry/businessDays";
import { type Item, ItemCard, type Kind, useExpiryItems } from "@/components/registry/expiryItems";
import { ErrorLine, Skeleton } from "@/components/ui/StateBox";
import { cardRadius, colors, font, space } from "@/components/ui/tokens";
import { REGISTRY } from "@/lib/text/registry";

const H = REGISTRY.home;
const TAB2: Record<Kind, string> = { factory: "/registry/#factory", record: "/registry/#record" };
const KINDS: Kind[] = ["factory", "record"];
type Range = "m1" | "m3";
const RANGES: Range[] = ["m1", "m3"]; // 급한 순서

const TONE: Record<Range, { fg: string; bg: string; line: string }> = {
  m1: { fg: colors.mismatch, bg: colors.mismatchSoft, line: colors.mismatch },
  m3: { fg: colors.pillWarnText, bg: colors.editedSoft, line: colors.edited },
};

function CountCell({ range, kind, n, on, onPick }: { range: Range; kind: Kind; n: number; on: boolean; onPick: () => void }) {
  const t = TONE[range];
  return (
    <button
      type="button"
      onClick={onPick}
      aria-pressed={on}
      style={{
        display: "flex",
        alignItems: "baseline",
        justifyContent: "space-between",
        gap: space.sm,
        padding: `${space.sm}px ${space.md}px`,
        background: n ? t.bg : colors.cardBg,
        borderTop: `1px solid ${on ? t.line : colors.line}`,
        borderRight: `1px solid ${on ? t.line : colors.line}`,
        borderBottom: `1px solid ${on ? t.line : colors.line}`,
        borderLeft: `4px solid ${n ? t.line : colors.line}`,
        borderRadius: cardRadius,
        cursor: "pointer",
        textAlign: "left",
        font: "inherit",
      }}
    >
      <span style={{ color: colors.text }}>{REGISTRY.board.tabs[kind]}</span>
      <strong style={{ fontSize: font.lg, color: n ? t.fg : colors.muted }}>{H.count(n)}</strong>
    </button>
  );
}

function ListColumn({ kind, range, list, shipperName }: { kind: Kind; range: Range; list: Item[]; shipperName: string }) {
  const router = useRouter();
  return (
    <section style={{ minWidth: 0, display: "flex", flexDirection: "column", gap: space.sm }}>
      <div style={{ display: "flex", alignItems: "center", gap: space.sm, borderBottom: `1px solid ${colors.line}`, paddingBottom: space.xs }}>
        <strong>
          {REGISTRY.board.tabs[kind]} · {H.count(list.length)}
        </strong>
        <span style={{ marginLeft: "auto" }}>
          <Link href={TAB2[kind]}>{H.toTab}</Link>
        </span>
      </div>
      {list.length === 0 && (
        <p style={{ color: colors.muted, textAlign: "center", margin: `${space.xs}px 0` }}>{range === "m1" ? H.emptyM1 : H.emptyM3}</p>
      )}
      {list.map((it) => (
        <ItemCard key={it.key} item={it} shipperName={shipperName} active={false} onClick={() => router.push(TAB2[it.kind])} />
      ))}
    </section>
  );
}

export function HomeExpiryPanel({ shipperId, shipperName }: { shipperId: string; shipperName: string }) {
  const { items, loading, error, reload, today } = useExpiryItems(shipperId);
  const [range, setRange] = useState<Range | "">("");

  useEffect(() => setRange(""), [shipperId]);

  // 같은 목록에서 세고 펼치므로 건수와 목록 수가 늘 같다. 목록은 만료일이 가까운 순(useExpiryItems)
  const pick = (k: Kind, r: Range) => items[k].filter((i) => i.bucket === r);
  const total = (r: Range) => KINDS.reduce((n, k) => n + pick(k, r).length, 0);
  const nf = pick("factory", "m1").length;
  const nr = pick("record", "m1").length;

  return (
    <section
      style={{
        background: colors.surface,
        border: `1px solid ${colors.cardBorder}`,
        borderRadius: cardRadius,
        boxShadow: colors.cardShadow,
        padding: space.lg - 4,
        marginBottom: space.lg,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: space.sm, flexWrap: "wrap" }}>
        <strong style={{ color: nf + nr ? colors.mismatch : colors.text, fontSize: font.lg }}>🔔 {H.title(nf + nr, nf, nr)}</strong>
        <span style={{ marginLeft: "auto", color: colors.muted, fontSize: font.sm }}>{H.basis(fmtDay(today))}</span>
      </div>
      {error !== null && <ErrorLine error={error} onRetry={reload} />}
      {loading && <Skeleton lines={3} />}
      {!loading && error === null && (
        <>
          {/* 건수: 급한 순서(1개월 이하 → 3개월 이하) */}
          <div style={{ display: "flex", flexDirection: "column", gap: space.sm, marginTop: space.md }}>
            {RANGES.map((r) => (
              <div key={r} style={{ display: "flex", flexDirection: "column", gap: space.xs }}>
                <strong style={{ color: TONE[r].fg }}>{H.rows[r]}</strong>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(200px, 100%), 1fr))", gap: space.sm }}>
                  {KINDS.map((k) => (
                    <CountCell key={k} range={r} kind={k} n={pick(k, r).length} on={range === r} onPick={() => setRange(r)} />
                  ))}
                </div>
              </div>
            ))}
          </div>

          <label style={{ display: "flex", alignItems: "center", gap: space.sm, flexWrap: "wrap", marginTop: space.md }}>
            <span style={{ color: colors.muted, fontSize: font.sm, whiteSpace: "nowrap" }}>{H.pickLabel}</span>
            <select value={range} onChange={(e) => setRange(e.target.value as Range | "")} style={{ padding: space.xs }}>
              <option value="">{H.pick.none}</option>
              <option value="m1">{H.pick.m1(total("m1"))}</option>
              <option value="m3">{H.pick.m3(total("m3"))}</option>
            </select>
          </label>

          {range && (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(340px, 100%), 1fr))", gap: space.lg, marginTop: space.md }}>
              {KINDS.map((k) => (
                <ListColumn key={k} kind={k} range={range} list={pick(k, range)} shipperName={shipperName} />
              ))}
            </div>
          )}
        </>
      )}
    </section>
  );
}

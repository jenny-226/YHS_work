"use client";
// 홈(전체 현황) 마감 패널 (HS 요청 12/02): 2번 탭 › 만료 알림 보드와 같은 항목(useExpiryItems)을 보여 준다. 담당: YHS
// - 칸 2개: 해외제조업소 코드(2년) · 정밀검사 실적(5년). 칸마다 '1개월 이하'와 '3개월 전' 묶음을 위아래로, 항목을 모두 보인다.
// - 마감된 항목은 홈에 보이지 않는다(2번 탭의 [마감된 항목]에서 조회). 카드를 누르면 2번 탭으로 간다.
// - 홈 페이지(app/page.tsx, KHS)는 이 부품을 props(shipperId, shipperName)만 넘겨 배치한다(RULES 6장).
import Link from "next/link";
import { useRouter } from "next/navigation";

import { fmtDay } from "@/components/registry/businessDays";
import { type Item, ItemCard, type Kind, LabelBadge, useExpiryItems } from "@/components/registry/expiryItems";
import { ErrorLine, Skeleton } from "@/components/ui/StateBox";
import { cardRadius, colors, font, space } from "@/components/ui/tokens";
import { REGISTRY } from "@/lib/text/registry";

const H = REGISTRY.home;
// 카드·링크는 종류별 메뉴로 간다 (HS 요청 12/02: 만료 알림 메뉴를 나눔)
const TAB2: Record<Kind, string> = { factory: "/registry/factories/", record: "/registry/records/" };

function Bucket({ range, list, shipperName }: { range: "m1" | "m3"; list: Item[]; shipperName: string }) {
  const router = useRouter();
  const danger = range === "m1";
  const count = (l: "urgent" | "warn") => list.filter((i) => i.label === l).length;
  return (
    <div style={{ background: colors.cardBg, borderRadius: cardRadius, overflow: "hidden" }}>
      <header
        style={{
          display: "flex",
          alignItems: "center",
          gap: space.sm,
          flexWrap: "wrap",
          background: danger ? colors.mismatchSoft : colors.editedSoft,
          borderLeft: `4px solid ${danger ? colors.mismatch : colors.edited}`,
          padding: `${space.sm + 2}px ${space.md}px`,
        }}
      >
        <strong style={{ color: danger ? colors.mismatch : colors.pillWarnText }}>
          {danger ? REGISTRY.board.buckets.m1(list.length) : REGISTRY.board.buckets.m3(list.length)}
        </strong>
        <span style={{ marginLeft: "auto", display: "flex", gap: space.sm, alignItems: "center" }}>
          <LabelBadge label="urgent" /> <strong>{count("urgent")}</strong>
          <LabelBadge label="warn" /> <strong>{count("warn")}</strong>
        </span>
      </header>
      <div style={{ padding: space.md, display: "flex", flexDirection: "column", gap: space.sm + 4 }}>
        {list.length === 0 && (
          <p style={{ color: colors.muted, textAlign: "center", margin: `${space.xs}px 0` }}>
            {danger ? H.emptyM1 : H.emptyM3}
          </p>
        )}
        {list.map((it) => (
          <ItemCard key={it.key} item={it} shipperName={shipperName} active={false} onClick={() => router.push(TAB2[it.kind])} />
        ))}
      </div>
    </div>
  );
}

function Column({ kind, items, shipperName }: { kind: Kind; items: Item[]; shipperName: string }) {
  return (
    <section style={{ minWidth: 0, display: "flex", flexDirection: "column", gap: space.md }}>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: space.sm,
          borderBottom: `1px solid ${colors.line}`,
          paddingBottom: space.xs,
        }}
      >
        <strong style={{ fontSize: font.lg }}>{REGISTRY.board.tabs[kind]}</strong>
        <span style={{ marginLeft: "auto" }}>
          <Link href={TAB2[kind]}>{H.toTab}</Link>
        </span>
      </div>
      <Bucket range="m1" list={items.filter((i) => i.bucket === "m1")} shipperName={shipperName} />
      <Bucket range="m3" list={items.filter((i) => i.bucket === "m3")} shipperName={shipperName} />
    </section>
  );
}

export function HomeExpiryPanel({ shipperId, shipperName }: { shipperId: string; shipperName: string }) {
  const { items, loading, error, reload, today } = useExpiryItems(shipperId);
  const nf = items.factory.filter((i) => i.bucket === "m1").length;
  const nr = items.record.filter((i) => i.bucket === "m1").length;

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
        <strong style={{ color: nf + nr ? colors.mismatch : colors.text, fontSize: font.lg }}>
          🔔 {H.title(nf + nr, nf, nr)}
        </strong>
        <span style={{ marginLeft: "auto", color: colors.muted, fontSize: font.sm }}>{H.basis(fmtDay(today))}</span>
      </div>
      {error !== null && <ErrorLine error={error} onRetry={reload} />}
      {loading && <Skeleton lines={3} />}
      {!loading && error === null && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(340px, 1fr))",
            gap: space.lg,
            marginTop: space.md,
          }}
        >
          <Column kind="factory" items={items.factory} shipperName={shipperName} />
          <Column kind="record" items={items.record} shipperName={shipperName} />
        </div>
      )}
    </section>
  );
}

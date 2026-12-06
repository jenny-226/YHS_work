"use client";
// 해외제조업소 · 정밀검사 만료 구간 보드 (탭 2, HS 요청 12/01·12/02). 담당: YHS
// - kinds로 보일 종류를 고른다: 실적 현황 = 둘 다 섞어서(종류 표시), 해외제조업소 코드 메뉴 = factory, 정밀검사 실적 메뉴 = record.
//   해외제조업소 코드(등록일 + 2년) / 정밀검사 실적(판정일 + 5년). 만료일 계산은 백엔드, 이 부품은 구간 나누기와 그리기만.
// - 구간(달력) 3개를 나란히: 1개월 이하 · 3개월 전(1~3개월) · 나머지 유효(3개월 넘음). 구간 머리에 영업일 기준 범위, 항목마다 남은 영업일.
// - 처음엔 1개월 이하·3개월 이하·유효를 모두 보이고, [구간] 드롭다운으로 한 구간(만료 포함)만 고른다(HS 피드백 12/02).
//   만료일 근거가 없는 항목(확인 필요)은 구간에 넣지 않고, 있을 때만 드롭다운에 따로 나온다. 카드를 누르면 상세.
// - 자료는 드라이브 공유본에서 등록한 실적·수입신고서만(백엔드가 더미를 뺀다. 화면에서도 한 번 더 거른다).
// - 항목 계산·카드는 expiryItems.tsx(홈 패널과 공용).
import { useEffect, useState } from "react";

import { addMonths, businessDaysUntil, fmtDay } from "@/components/registry/businessDays";
import {
  type Bucket,
  FAR_MONTHS,
  type Item,
  ItemCard,
  type Kind,
  LabelBadge,
  NEAR_MONTHS,
  URGENT_BIZ_DAYS,
  WARN_BIZ_DAYS,
  byExpiry,
  leftText,
  useExpiryItems,
} from "@/components/registry/expiryItems";
import { Button } from "@/components/ui/Button";
import { ErrorLine, Skeleton } from "@/components/ui/StateBox";
import { cardRadius, colors, font, radius, space } from "@/components/ui/tokens";
import { fmtDate } from "@/lib/format";
import { REGISTRY } from "@/lib/text/registry";
import type { PreciseRecord } from "@/lib/types/registry";

const B = REGISTRY.board;

export function ExpiryBoard({
  shipperId,
  shipperName,
  reloadKey,
  kinds,
}: {
  shipperId: string;
  shipperName: string;
  reloadKey: number;
  kinds: readonly Kind[];
}) {
  const [query, setQuery] = useState("");
  const [applied, setApplied] = useState("");
  const [picked, setPicked] = useState("");
  const [range, setRange] = useState<Range>("all");

  const { items, records: recordList, loading, error, reload: load, today } = useExpiryItems(shipperId, reloadKey);

  useEffect(() => {
    setPicked("");
    setRange("all");
  }, [shipperId, kinds]);

  const mixed = kinds.length > 1;
  const current = mixed ? kinds.flatMap((k) => items[k]).sort(byExpiry) : (items[kinds[0]] ?? []);
  const placeholder = mixed ? B.searchAll : kinds[0] === "factory" ? B.search : B.searchRecord;
  const q = applied.trim().toLowerCase();
  const shown = q ? current.filter((i) => i.search.includes(q)) : current;
  const inBucket = (b: Bucket) => shown.filter((i) => i.bucket === b);
  const liveCount = inBucket("m1").length + inBucket("m3").length + inBucket("later").length;
  const checkCount = inBucket("check").length;

  const selected = current.find((i) => i.key === picked) ?? null;

  // 구간 머리의 영업일 범위
  const near = addMonths(today, NEAR_MONTHS);
  const far = addMonths(today, FAR_MONTHS);
  const nearBiz = businessDaysUntil(today, near);
  const farBiz = businessDaysUntil(today, far);
  const dayAfter = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1);

  const counts = (list: Item[]) => ({
    urgent: list.filter((i) => i.label === "urgent").length,
    warn: list.filter((i) => i.label === "warn").length,
    check: list.filter((i) => i.label === "check").length,
  });

  const select = (it: Item) => setPicked(it.key);
  const showBox = (b: Exclude<Range, "all">) => (range === "all" ? b !== "expired" && b !== "check" : range === b);

  return (
    <div>
      {/* 검색 · 라벨 설명 */}
      <div style={{ display: "flex", gap: space.sm, alignItems: "center", flexWrap: "wrap" }}>
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && setApplied(query)}
          placeholder={placeholder}
          style={{ flex: "1 1 280px", padding: space.sm, border: `1px solid ${colors.border}`, borderRadius: radius }}
        />
        <Button onClick={() => setApplied(query)}>{B.searchBtn}</Button>
        <span style={{ fontSize: font.sm, color: colors.muted }} title={B.legendHint}>
          {B.legend(URGENT_BIZ_DAYS, WARN_BIZ_DAYS)}
        </span>
        <LabelBadge label="urgent" />
        <LabelBadge label="warn" />
        <LabelBadge label="ok" />
      </div>
      <p style={{ fontSize: font.sm, color: colors.muted, margin: `${space.xs}px 0 ${space.md}px` }}>{B.basis(fmtDay(today))}</p>

      {error !== null && <ErrorLine error={error} onRetry={load} />}
      {loading && (
        <>
          <p style={{ fontSize: font.sm, color: colors.muted }}>{B.loading}</p>
          <Skeleton lines={4} />
        </>
      )}

      {!loading && error === null && current.length === 0 && (
        <p style={{ color: colors.muted, padding: space.md }}>{B.noData}</p>
      )}

      {!loading && current.length > 0 && (
        <>
          {/* 구간 드롭다운(HS 피드백 12/02): 처음엔 전체(1개월 이하·3개월 이하·유효), 고르면 그 구간만. 만료도 여기서 */}
          <label style={{ display: "flex", alignItems: "center", gap: space.sm, fontSize: font.md, marginBottom: space.md }}>
            <strong style={{ whiteSpace: "nowrap" }}>{B.rangeLabel}</strong>
            <select
              value={range}
              onChange={(e) => {
                setRange(e.target.value as Range);
                setPicked("");
              }}
              style={{ padding: space.xs + 2, border: `1px solid ${colors.border}`, borderRadius: radius, background: colors.bg, minWidth: 320 }}
            >
              <option value="all">{B.range.all(liveCount)}</option>
              <option value="m1">{B.range.m1(inBucket("m1").length)}</option>
              <option value="m3">{B.range.m3(inBucket("m3").length)}</option>
              <option value="later">{B.range.later(inBucket("later").length)}</option>
              <option value="expired">{B.range.expired(inBucket("expired").length)}</option>
              {checkCount > 0 && <option value="check">{B.range.check(checkCount)}</option>}
            </select>
          </label>
          {selected && <Detail item={selected} shipperName={shipperName} records={recordList} onClose={() => setPicked("")} />}

          <div
            style={{
              display: "grid",
              gridTemplateColumns: range === "all" ? "repeat(auto-fit, minmax(300px, 1fr))" : "1fr",
              gap: space.md,
              alignItems: "start",
            }}
          >
            {showBox("m1") && (
              <BucketBox
                tone="danger"
                title={B.buckets.m1(inBucket("m1").length)}
                range={B.bizRange(0, nearBiz, fmtDay(today), fmtDay(near))}
                counts={counts(inBucket("m1"))}
                items={inBucket("m1")}
                empty={B.emptyM1}
                shipperName={shipperName}
                picked={picked}
                onPick={select}
                grid={range !== "all"}
                showKind={mixed}
              />
            )}
            {showBox("m3") && (
              <BucketBox
                tone="warn"
                title={B.buckets.m3(inBucket("m3").length)}
                range={B.bizRange(nearBiz + 1, farBiz, fmtDay(dayAfter(near)), fmtDay(far))}
                counts={counts(inBucket("m3"))}
                items={inBucket("m3")}
                empty={B.emptyM3}
                shipperName={shipperName}
                picked={picked}
                onPick={select}
                grid={range !== "all"}
                showKind={mixed}
              />
            )}
            {showBox("later") && (
              <BucketBox
                tone="ok"
                title={B.buckets.later(inBucket("later").length)}
                range={B.bizRangeLater(farBiz, fmtDay(dayAfter(far)))}
                counts={counts(inBucket("later"))}
                items={inBucket("later")}
                empty={B.emptyLater}
                shipperName={shipperName}
                picked={picked}
                onPick={select}
                grid={range !== "all"}
                showKind={mixed}
              />
            )}
            {showBox("expired") && (
              <BucketBox
                tone="muted"
                title={B.expiredBox(inBucket("expired").length)}
                range={B.expiredRange}
                counts={counts(inBucket("expired"))}
                items={inBucket("expired")}
                empty={B.emptyExpired}
                shipperName={shipperName}
                picked={picked}
                onPick={select}
                grid
                showKind={mixed}
              />
            )}
            {showBox("check") && (
              <BucketBox
                tone="muted"
                title={B.checkBox(checkCount)}
                range={B.checkRange}
                counts={counts(inBucket("check"))}
                items={inBucket("check")}
                empty={B.emptyCheck}
                shipperName={shipperName}
                picked={picked}
                onPick={select}
                grid
                showKind={mixed}
              />
            )}
          </div>
        </>
      )}
    </div>
  );
}

type Range = "all" | "m1" | "m3" | "later" | "expired" | "check";
type Tone = "warn" | "danger" | "ok" | "muted";

const BUCKET_STYLE: Record<Tone, { bar: string; head: string; text: string }> = {
  muted: { bar: colors.border, head: colors.bg, text: colors.muted },
  warn: { bar: colors.edited, head: colors.editedSoft, text: colors.pillWarnText },
  danger: { bar: colors.mismatch, head: colors.mismatchSoft, text: colors.mismatch },
  ok: { bar: colors.ok, head: colors.okSoft, text: colors.ok },
};

function BucketBox({
  tone,
  title,
  range,
  counts,
  items,
  empty,
  shipperName,
  picked,
  onPick,
  grid = false,
  showKind = false,
}: {
  tone: Tone;
  title: string;
  range: string;
  counts: { urgent: number; warn: number; check: number };
  items: Item[];
  empty: string;
  shipperName: string;
  picked: string;
  onPick: (it: Item) => void;
  grid?: boolean;
  showKind?: boolean;
}) {
  const s = BUCKET_STYLE[tone];
  return (
    <section style={{ background: colors.cardBg, borderRadius: cardRadius, overflow: "hidden", minWidth: 0 }}>
      <header
        style={{
          background: s.head,
          borderLeft: `4px solid ${s.bar}`,
          padding: `${space.sm + 2}px ${space.md}px`,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: space.sm, flexWrap: "wrap" }}>
          <strong style={{ color: s.text, fontSize: font.lg }}>{title}</strong>
          <span style={{ marginLeft: "auto", display: "flex", gap: space.sm, alignItems: "center", fontSize: font.md }}>
            <LabelBadge label="urgent" /> <strong>{counts.urgent}</strong>
            <LabelBadge label="warn" /> <strong>{counts.warn}</strong>
            {counts.check > 0 && (
              <>
                <LabelBadge label="check" /> <strong>{counts.check}</strong>
              </>
            )}
          </span>
        </div>
        {/* 영업일 기준 범위 (HS 요청 12/01) */}
        <div style={{ fontSize: font.sm, color: s.text, marginTop: 2 }}>{range}</div>
      </header>
      <div
        style={{
          padding: space.md,
          display: grid ? "grid" : "flex",
          gridTemplateColumns: grid ? "repeat(auto-fill, minmax(300px, 1fr))" : undefined,
          flexDirection: grid ? undefined : "column",
          gap: space.sm + 4,
        }}
      >
        {items.length === 0 && (
          <p style={{ color: colors.muted, textAlign: "center", margin: `${space.md}px 0`, gridColumn: "1 / -1" }}>{empty}</p>
        )}
        {items.map((it) => (
          <ItemCard
            key={it.key}
            item={it}
            shipperName={shipperName}
            active={picked === it.key}
            onClick={() => onPick(it)}
            showKind={showKind}
          />
        ))}
      </div>
    </section>
  );
}


function Detail({
  item,
  shipperName,
  records,
  onClose,
}: {
  item: Item;
  shipperName: string;
  records: PreciseRecord[];
  onClose: () => void;
}) {
  const D = B.detail;
  const rows: [string, string][] = [];
  const status = <LabelBadge label={item.label} />;
  if (item.factory) {
    const f = item.factory;
    const linked = records.filter((r) => r.factory_code === f.code).map((r) => r.record_no);
    rows.push(
      [D.code, f.code],
      [D.name, f.name || "-"],
      [D.address, f.address || "-"],
      [D.registered, fmtDate(f.registered_on) || B.labels.check],
      [D.expires, fmtDate(f.expires_on) || "-"],
      [D.left, leftText(item)],
      [D.source, f.source || "-"],
      [D.records, linked.join(", ") || "-"],
    );
  } else if (item.record) {
    const r = item.record;
    rows.push(
      [D.recordNo, r.record_no],
      [D.factory, `${r.factory_name || "-"}${r.factory_code ? ` (${r.factory_code})` : ""}`],
      [D.materials, r.materials.join(", ") || "-"],
      [D.applied, fmtDate(r.applied_on) || "-"],
      [D.approved, fmtDate(r.approved_on) || B.labels.check],
      [D.expires, fmtDate(r.expires_on) || "-"],
      [D.left, leftText(item)],
      [D.products, r.products.join(", ") || "-"],
      [D.uses, r.uses.length ? r.uses.map((u) => `${u.bl_no} ${u.model}(${u.kind})`).join(", ") : "-"],
    );
  }
  return (
    <section
      style={{
        border: `1px solid ${colors.brand}`,
        borderRadius: cardRadius,
        padding: space.md,
        marginBottom: space.md,
        background: colors.surface,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: space.sm, marginBottom: space.sm }}>
        {status}
        <strong>
          {shipperName} · {item.code}
        </strong>
        <span style={{ marginLeft: "auto" }}>
          <Button small onClick={onClose}>
            {B.close}
          </Button>
        </span>
      </div>
      <dl style={{ display: "grid", gridTemplateColumns: "140px 1fr", gap: `${space.xs}px ${space.md}px`, margin: 0, fontSize: font.md }}>
        {rows.map(([k, v]) => (
          <div key={k} style={{ display: "contents" }}>
            <dt style={{ color: colors.muted }}>{k}</dt>
            <dd style={{ margin: 0, wordBreak: "break-all" }}>{v}</dd>
          </div>
        ))}
      </dl>
      {item.kind === "factory" && <p style={{ fontSize: font.sm, color: colors.muted, marginBottom: 0 }}>{D.renew}</p>}
    </section>
  );
}

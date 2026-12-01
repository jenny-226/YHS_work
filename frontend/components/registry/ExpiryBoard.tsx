"use client";
// 해외제조업소 · 정밀검사 업데이트 보드 (탭 2 › 만료 알림 메뉴, HS 요청 12/01). 담당: YHS
// - 하위 탭 2개: 해외제조업소 코드(등록일 + 2년) / 정밀검사 실적(승인일 + 5년). 만료일 계산은 백엔드, 이 부품은 구간 나누기와 그리기만.
// - 구간(달력): 1개월 이하 · 3개월 전(1~3개월) · 3개월 넘음. 구간 머리에 영업일 기준 범위, 항목마다 남은 영업일.
// - 마감 안 된 항목은 모두 보이고 [항목 선택] 드롭다운으로 하나를 조회, 마감된 항목은 [마감된 항목] 드롭다운에서만 조회.
// - 자료는 드라이브 공유본에서 등록한 실적·수입신고서만(백엔드가 더미를 뺀다. 화면에서도 한 번 더 거른다).
import { type CSSProperties, useCallback, useEffect, useMemo, useState } from "react";

import {
  addMonths,
  businessDaysUntil,
  calendarDaysUntil,
  fmtDay,
  parseDay,
  startOfDay,
} from "@/components/registry/businessDays";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ErrorLine, Skeleton } from "@/components/ui/StateBox";
import { cardRadius, colors, font, radius, space } from "@/components/ui/tokens";
import { fmtDate } from "@/lib/format";
import { getFactories, getProducts, getRecords } from "@/lib/api/registry";
import { REGISTRY } from "@/lib/text/registry";
import type { FactoryCode, ImportDeclItem, PreciseRecord } from "@/lib/types/registry";

const B = REGISTRY.board;

// 라벨 기준(남은 영업일). 업무 화면 표시 기준이며 법령 수치가 아니다.
const URGENT_BIZ_DAYS = 10;
const WARN_BIZ_DAYS = 20;
// 구간 경계(개월). 만료 알림 메일(ALERT_DAYS_BEFORE 90·30일)과 같은 3개월·1개월 전
const NEAR_MONTHS = 1;
const FAR_MONTHS = 3;

// 더미(가상·시연) 표시 — 백엔드 records.service.DUMMY_MARKS와 같다. 백엔드가 이미 빼지만 화면에서도 한 번 더 거른다.
const DUMMY_MARKS = ["VIRTUAL", "가상", "BLTEST", "TEST TRADING", "DEMO", "MOCK TOWN", "SAMPLES"];
const isDummy = (...texts: (string | null | undefined)[]) =>
  texts.some((t) => t && DUMMY_MARKS.some((m) => t.toUpperCase().includes(m)));

type Kind = "factory" | "record";
type Bucket = "m1" | "m3" | "later" | "expired";
type Label = "urgent" | "warn" | "check" | "ok" | "expired";

interface Item {
  key: string;
  kind: Kind;
  code: string; // 업소코드 또는 실적접수번호
  title: string;
  sub: string;
  expires: Date | null;
  bucket: Bucket;
  label: Label;
  biz: number | null;
  cal: number | null;
  search: string;
  factory?: FactoryCode;
  record?: PreciseRecord;
}

const LABEL_TONE: Record<Label, Tone> = {
  urgent: "mismatch",
  warn: "edited",
  check: "needCheck",
  ok: "ok",
  expired: "neutral",
};
const LABEL_MARK: Partial<Record<Label, string>> = { urgent: "●", warn: "▲" };

function classify(today: Date, expires: Date | null): Pick<Item, "bucket" | "label" | "biz" | "cal"> {
  if (!expires) return { bucket: "m1", label: "check", biz: null, cal: null };
  const cal = calendarDaysUntil(today, expires);
  if (cal < 0) return { bucket: "expired", label: "expired", biz: 0, cal };
  const biz = businessDaysUntil(today, expires);
  const bucket: Bucket =
    expires <= addMonths(today, NEAR_MONTHS) ? "m1" : expires <= addMonths(today, FAR_MONTHS) ? "m3" : "later";
  const label: Label = biz <= URGENT_BIZ_DAYS ? "urgent" : biz <= WARN_BIZ_DAYS ? "warn" : "ok";
  return { bucket, label, biz, cal };
}

/** 만료일 빠른 순, 날짜 없는 항목(확인 필요)은 맨 아래 */
function byExpiry(a: Item, b: Item): number {
  if (!a.expires && !b.expires) return a.code.localeCompare(b.code);
  if (!a.expires) return 1;
  if (!b.expires) return -1;
  return a.expires.getTime() - b.expires.getTime();
}

function LabelBadge({ label }: { label: Label }) {
  return (
    <Badge tone={LABEL_TONE[label]}>
      {LABEL_MARK[label] ? `${LABEL_MARK[label]} ` : ""}
      {B.labels[label]}
    </Badge>
  );
}

export function ExpiryBoard({
  shipperId,
  shipperName,
  reloadKey,
}: {
  shipperId: string;
  shipperName: string;
  reloadKey: number;
}) {
  const [kind, setKind] = useState<Kind>("factory");
  const [records, setRecords] = useState<PreciseRecord[] | null>(null);
  const [factories, setFactories] = useState<FactoryCode[] | null>(null);
  const [products, setProducts] = useState<ImportDeclItem[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [query, setQuery] = useState("");
  const [applied, setApplied] = useState("");
  const [picked, setPicked] = useState("");
  const [pickedExpired, setPickedExpired] = useState("");

  const load = useCallback(() => {
    if (!shipperId) return;
    setError(null);
    getRecords({ shipperId, status: "" }).then(setRecords).catch(setError);
    getFactories().then(setFactories).catch(setError);
    getProducts(shipperId)
      .then(setProducts)
      .catch(() => setProducts([]));
  }, [shipperId]);

  useEffect(() => {
    load();
  }, [load, reloadKey]);

  useEffect(() => {
    setPicked("");
    setPickedExpired("");
  }, [kind, shipperId]);

  const today = useMemo(() => startOfDay(new Date()), []);

  const items = useMemo<Record<Kind, Item[]>>(() => {
    const recs = (records ?? []).filter((r) => !isDummy(r.factory_name, r.factory_address, ...r.products));
    // 이 화주와 이어진 업소코드: 화주 실적의 공장 + 화주 수입신고서의 해외제조업소
    const shipperCodes = new Set<string>([
      ...recs.map((r) => r.factory_code),
      ...products.filter((p) => !isDummy(p.maker_name, p.maker_address)).map((p) => p.maker_code),
    ]);
    const facs = (factories ?? []).filter((f) => shipperCodes.has(f.code) && !isDummy(f.name, f.address, f.source));

    const factoryItems: Item[] = facs.map((f) => {
      const expires = parseDay(f.expires_on);
      return {
        key: `factory:${f.code}`,
        kind: "factory",
        code: f.code,
        title: f.name || "-",
        sub: f.address,
        expires,
        ...classify(today, expires),
        search: `${f.code} ${f.name} ${f.address}`.toLowerCase(),
        factory: f,
      };
    });
    const recordItems: Item[] = recs.map((r) => {
      const expires = parseDay(r.expires_on);
      return {
        key: `record:${r.record_no}`,
        kind: "record",
        code: r.record_no,
        title: `${r.factory_name || "-"}${r.factory_code ? ` (${r.factory_code})` : ""}`,
        sub: r.materials.join(", "),
        expires,
        ...classify(today, expires),
        search: `${r.record_no} ${r.factory_code} ${r.factory_name} ${r.materials.join(" ")} ${r.products.join(" ")}`.toLowerCase(),
        record: r,
      };
    });
    return { factory: factoryItems.sort(byExpiry), record: recordItems.sort(byExpiry) };
  }, [records, factories, products, today]);

  const current = items[kind];
  const q = applied.trim().toLowerCase();
  const shown = q ? current.filter((i) => i.search.includes(q)) : current;
  const live = shown.filter((i) => i.bucket !== "expired");
  const expired = shown.filter((i) => i.bucket === "expired");
  const inBucket = (b: Bucket) => live.filter((i) => i.bucket === b);

  const selected = current.find((i) => i.key === picked) ?? null;
  const selectedExpired = current.find((i) => i.key === pickedExpired) ?? null;

  // 구간 머리의 영업일 범위
  const near = addMonths(today, NEAR_MONTHS);
  const far = addMonths(today, FAR_MONTHS);
  const nearBiz = businessDaysUntil(today, near);
  const farBiz = businessDaysUntil(today, far);
  const dayAfter = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1);

  const loading = (records === null || factories === null) && error === null;
  const tabCount = (k: Kind) => items[k].filter((i) => i.bucket === "m1").length;
  const tabUrgent = (k: Kind) => items[k].some((i) => i.bucket !== "expired" && i.label === "urgent");

  const counts = (list: Item[]) => ({
    urgent: list.filter((i) => i.label === "urgent").length,
    warn: list.filter((i) => i.label === "warn").length,
    check: list.filter((i) => i.label === "check").length,
  });

  const select = (it: Item) => {
    if (it.bucket === "expired") setPickedExpired(it.key);
    else setPicked(it.key);
  };

  return (
    <div>
      {/* 하위 탭 */}
      <div style={{ display: "flex", gap: space.lg, borderBottom: `1px solid ${colors.line}`, marginBottom: space.md }}>
        {(["factory", "record"] as const).map((k) => (
          <button
            key={k}
            type="button"
            onClick={() => setKind(k)}
            style={{
              background: "none",
              border: "none",
              borderBottom: `3px solid ${kind === k ? colors.brand : "transparent"}`,
              color: kind === k ? colors.brand : colors.text,
              fontWeight: kind === k ? 700 : 500,
              fontSize: font.lg,
              padding: `${space.sm}px ${space.md}px`,
              cursor: "pointer",
              display: "flex",
              alignItems: "center",
              gap: space.sm,
            }}
          >
            {B.tabs[k]}
            <span
              style={{
                fontSize: font.sm,
                background: colors.bgSubtle,
                borderRadius: 999,
                padding: `0 ${space.sm}px`,
                color: colors.text,
              }}
              title={B.buckets.m1(tabCount(k))}
            >
              {tabUrgent(k) && <span style={{ color: colors.mismatch }}>● </span>}
              {tabCount(k)}
            </span>
          </button>
        ))}
      </div>

      {/* 검색 · 라벨 설명 */}
      <div style={{ display: "flex", gap: space.sm, alignItems: "center", flexWrap: "wrap" }}>
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && setApplied(query)}
          placeholder={kind === "factory" ? B.search : B.searchRecord}
          style={{ flex: "1 1 280px", padding: space.sm, border: `1px solid ${colors.border}`, borderRadius: radius }}
        />
        <Button onClick={() => setApplied(query)}>{B.searchBtn}</Button>
        <span style={{ fontSize: font.sm, color: colors.muted }} title={B.legendHint}>
          {B.legend(URGENT_BIZ_DAYS, WARN_BIZ_DAYS)}
        </span>
        <LabelBadge label="urgent" />
        <LabelBadge label="warn" />
        <LabelBadge label="check" />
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
          {/* 드롭다운: 전체(마감 제외) / 마감된 항목 */}
          <div style={{ display: "flex", gap: space.md, flexWrap: "wrap", marginBottom: space.md }}>
            <PickSelect
              label={B.pick}
              placeholder={B.pickAll(live.length)}
              value={picked}
              items={live}
              onChange={setPicked}
            />
            <PickSelect
              label={B.expiredLabel}
              placeholder={B.pickExpired(expired.length)}
              value={pickedExpired}
              items={expired}
              onChange={setPickedExpired}
            />
          </div>
          {selected && <Detail item={selected} shipperName={shipperName} records={records ?? []} onClose={() => setPicked("")} />}
          {selectedExpired && (
            <Detail
              item={selectedExpired}
              shipperName={shipperName}
              records={records ?? []}
              onClose={() => setPickedExpired("")}
            />
          )}

          {/* 구간 */}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(340px, 1fr))", gap: space.md }}>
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
            />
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
            />
          </div>
          <div style={{ marginTop: space.md }}>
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
              grid
            />
          </div>
        </>
      )}
    </div>
  );
}

function PickSelect({
  label,
  placeholder,
  value,
  items,
  onChange,
}: {
  label: string;
  placeholder: string;
  value: string;
  items: Item[];
  onChange: (key: string) => void;
}) {
  return (
    <label style={{ display: "flex", alignItems: "center", gap: space.sm, fontSize: font.md, flex: "1 1 320px" }}>
      <strong style={{ whiteSpace: "nowrap" }}>{label}</strong>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={items.length === 0}
        style={{ flex: 1, padding: space.xs + 2, border: `1px solid ${colors.border}`, borderRadius: radius, background: colors.bg }}
      >
        <option value="">{placeholder}</option>
        {items.map((i) => (
          <option key={i.key} value={i.key}>
            {`${i.code} · ${i.title}${i.expires ? ` · 만료 ${fmtDay(i.expires)}` : ""} · ${B.labels[i.label]}`}
          </option>
        ))}
      </select>
    </label>
  );
}

const BUCKET_STYLE: Record<"warn" | "danger" | "ok", { bar: string; head: string; text: string }> = {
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
}: {
  tone: "warn" | "danger" | "ok";
  title: string;
  range: string;
  counts: { urgent: number; warn: number; check: number };
  items: Item[];
  empty: string;
  shipperName: string;
  picked: string;
  onPick: (it: Item) => void;
  grid?: boolean;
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
          <ItemCard key={it.key} item={it} shipperName={shipperName} active={picked === it.key} onClick={() => onPick(it)} />
        ))}
      </div>
    </section>
  );
}

function leftText(it: Item): string {
  if (it.cal === null || it.biz === null) return it.kind === "factory" ? B.noDateFactory : B.noDateRecord;
  if (it.cal < 0) return B.passed(-it.cal);
  return B.left(it.biz, it.cal);
}

function ItemCard({
  item,
  shipperName,
  active,
  onClick,
}: {
  item: Item;
  shipperName: string;
  active: boolean;
  onClick: () => void;
}) {
  const style: CSSProperties = {
    textAlign: "left",
    background: colors.surface,
    border: `1px solid ${active ? colors.brand : colors.cardBorder}`,
    borderRadius: cardRadius - 4,
    padding: space.md,
    cursor: "pointer",
    boxShadow: colors.cardShadow,
    font: "inherit",
    color: colors.text,
    width: "100%",
  };
  return (
    <button type="button" onClick={onClick} style={style} aria-pressed={active}>
      <div style={{ display: "flex", alignItems: "center", gap: space.sm, flexWrap: "wrap" }}>
        <LabelBadge label={item.label} />
        <span style={{ color: colors.muted, fontSize: font.md }}>{leftText(item)}</span>
        {item.expires && (
          <span style={{ marginLeft: "auto", color: colors.muted, fontSize: font.sm }}>만료 {fmtDay(item.expires)}</span>
        )}
      </div>
      <div style={{ marginTop: space.sm, fontWeight: 700 }}>
        {shipperName} · <span style={{ fontFamily: "monospace" }}>{item.code}</span>
      </div>
      <div style={{ marginTop: 2, color: colors.muted, fontSize: font.md }}>{item.title}</div>
      {item.sub && <div style={{ marginTop: 2, color: colors.muted, fontSize: font.sm }}>{item.sub}</div>}
    </button>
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

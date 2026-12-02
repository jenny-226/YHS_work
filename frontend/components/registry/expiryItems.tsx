"use client";
// 해외제조업소 · 정밀검사 마감 항목 공용 계산·카드 (HS 요청 12/01·12/02). 담당: YHS
// 2번 탭 보드(ExpiryBoard)와 홈 패널(HomeExpiryPanel)이 같은 함수를 써서 두 화면의 항목·구간·라벨이 항상 같다.
// 만료일은 백엔드 값(실적 승인일 + 5년, 해외제조업소 등록일 + 2년)을 그대로 쓰고, 여기서는 구간·라벨만 나눈다.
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
import { cardRadius, colors, font, space } from "@/components/ui/tokens";
import { getFactories, getProducts, getRecords } from "@/lib/api/registry";
import { REGISTRY } from "@/lib/text/registry";
import type { FactoryCode, ImportDeclItem, PreciseRecord } from "@/lib/types/registry";

const B = REGISTRY.board;

// 라벨 기준(남은 영업일). 업무 화면 표시 기준이며 법령 수치가 아니다.
export const URGENT_BIZ_DAYS = 10;
export const WARN_BIZ_DAYS = 20;
// 구간 경계(개월). 만료 알림 메일(ALERT_DAYS_BEFORE 90·30일)과 같은 3개월·1개월 전
export const NEAR_MONTHS = 1;
export const FAR_MONTHS = 3;

// 더미(가상·시연) 표시 — 백엔드 records.service.DUMMY_MARKS와 같다. 백엔드가 이미 빼지만 화면에서도 한 번 더 거른다.
const DUMMY_MARKS = ["VIRTUAL", "가상", "BLTEST", "TEST TRADING", "DEMO", "MOCK TOWN", "SAMPLES"];
export const isDummy = (...texts: (string | null | undefined)[]) =>
  texts.some((t) => t && DUMMY_MARKS.some((m) => t.toUpperCase().includes(m)));

export type Kind = "factory" | "record";
export type Bucket = "m1" | "m3" | "later" | "expired";
export type Label = "urgent" | "warn" | "check" | "ok" | "expired";

export interface Item {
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

export function classify(today: Date, expires: Date | null): Pick<Item, "bucket" | "label" | "biz" | "cal"> {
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
export function byExpiry(a: Item, b: Item): number {
  if (!a.expires && !b.expires) return a.code.localeCompare(b.code);
  if (!a.expires) return 1;
  if (!b.expires) return -1;
  return a.expires.getTime() - b.expires.getTime();
}

export function LabelBadge({ label }: { label: Label }) {
  return (
    <Badge tone={LABEL_TONE[label]}>
      {LABEL_MARK[label] ? `${LABEL_MARK[label]} ` : ""}
      {B.labels[label]}
    </Badge>
  );
}

/** 화주의 해외제조업소·정밀검사 항목(더미 제외). 2번 탭과 홈이 같이 쓴다. */
export function useExpiryItems(shipperId: string, reloadKey = 0) {
  const [records, setRecords] = useState<PreciseRecord[] | null>(null);
  const [factories, setFactories] = useState<FactoryCode[] | null>(null);
  const [products, setProducts] = useState<ImportDeclItem[]>([]);
  const [error, setError] = useState<unknown>(null);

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

  const loading = (records === null || factories === null) && error === null;
  return { items, records: records ?? [], loading, error, reload: load, today };
}

export function leftText(it: Item): string {
  if (it.cal === null || it.biz === null) return it.kind === "factory" ? B.noDateFactory : B.noDateRecord;
  if (it.cal < 0) return B.passed(-it.cal);
  return B.left(it.biz, it.cal);
}

export function ItemCard({
  item,
  shipperName,
  active,
  onClick,
  showKind = false,
}: {
  item: Item;
  shipperName: string;
  active: boolean;
  onClick: () => void;
  /** 해외제조업소·정밀검사를 한 구간에 섞어 보일 때 종류 표시 */
  showKind?: boolean;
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
        {showKind && <Badge tone={item.kind === "factory" ? "info" : "neutral"}>{B.kindTag[item.kind]}</Badge>}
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

// 영업일·마감 구간 계산 (탭 2 해외제조업소·정밀검사 업데이트 화면용). 순수 함수만. 담당: YHS
// 영업일 = 월~금 중 고정 공휴일(양력)을 뺀 날. 설·추석·대체공휴일 등 음력·변동 공휴일은 아직 빼지 않는다(열린 질문).

// 양력 고정 공휴일(MM-DD). 관공서의 공휴일에 관한 규정 — 최신본 확인 필요
const FIXED_HOLIDAYS = new Set(["01-01", "03-01", "05-05", "06-06", "08-15", "10-03", "10-09", "12-25"]);

/** "2026-12-01"·"2026.12.01"·"20261201" → 그날 0시(로컬). 못 읽으면 null */
export function parseDay(v: string | null | undefined): Date | null {
  if (!v) return null;
  const m = /^(\d{4})[-./]?(\d{1,2})[-./]?(\d{1,2})/.exec(v);
  if (!m) return null;
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
}

export function startOfDay(d: Date): Date {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
}

/** n개월 뒤 같은 날(그 달에 없는 날이면 말일) */
export function addMonths(d: Date, n: number): Date {
  const y = d.getFullYear();
  const m = d.getMonth() + n;
  const last = new Date(y, m + 1, 0).getDate();
  return new Date(y, m, Math.min(d.getDate(), last));
}

export function isBusinessDay(d: Date): boolean {
  const wd = d.getDay();
  if (wd === 0 || wd === 6) return false;
  const key = `${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  return !FIXED_HOLIDAYS.has(key);
}

/** 오늘 다음 날부터 to(포함)까지 영업일 수. to가 오늘 이전이면 0 */
export function businessDaysUntil(today: Date, to: Date): number {
  let n = 0;
  const cur = startOfDay(today);
  const end = startOfDay(to);
  cur.setDate(cur.getDate() + 1);
  while (cur <= end) {
    if (isBusinessDay(cur)) n += 1;
    cur.setDate(cur.getDate() + 1);
  }
  return n;
}

/** 달력 기준 남은 날 수(오늘 0, 지났으면 음수) */
export function calendarDaysUntil(today: Date, to: Date): number {
  return Math.round((startOfDay(to).getTime() - startOfDay(today).getTime()) / 86_400_000);
}

export function fmtDay(d: Date): string {
  return `${d.getFullYear()}.${String(d.getMonth() + 1).padStart(2, "0")}.${String(d.getDate()).padStart(2, "0")}`;
}

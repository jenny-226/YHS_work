"""해외제조업소 등록 만료 관리. 담당: YHS [신규] A2-5 (제안서 2번, HS 결정 11/25 · 흐름 HS 요청 12/01)

흐름: ① 수입신고서 → ② 업소코드 꺼내기 → ③ 식약처에 그 코드 검색 → ④ 등록일·만료일 → ⑤ 만료 3개월·1개월 전 알림(alerts)

① 구글 드라이브에서 가져온 수입신고서(products, origin=drive)와 실적의 해외제조업소 칸만 본다.
   더미·드라이브 밖 자료(화면 올리기만 한 것, 예전 적재본)의 코드는 목록에 나오지 않는다(HS 요청 12/01).
   **수입신고서 수리일자는 쓰지 않는다**(공장 만료일과 관계없음).
② 업소코드 = 영문 2자 + 숫자 9자리(대문자). 코드마다 공장명·주소·그 코드를 쓴 모델. 같은 코드는 한 줄.
③ impfood_lookup.lookup(수입식품정보마루 조회 화면: 등록(승인)일·만료일) + mfds_lookup.lookup(공공데이터포털 API:
   이진 탐색, 시설 취소·취하). 둘 다 하루 캐시. 화면 목록은 캐시만 보고, 조회는 refresh_lookups(시작 시·새로고침)에서.
④ 등록일·만료일: 위에서부터 처음 있는 값 + 출처(DATE_ORDER).
   1 식약처: 수입식품정보마루 화면의 만료일 그대로  2 담당자 입력(다시 조회해도 덮어쓰지 않음)
   3 추정: 화면에 등록(승인)일만 있을 때 등록일 + FACTORY_CODE_VALID_YEARS(기본 2)
   4 없음 → 만료일 비우고 "확인 필요"(짐작하지 않음)
   근거: 수입식품안전관리 특별법 시행규칙(해외제조업소 등록 유효기간) — 최신본 확인 필요.
상태(위에서부터 처음 맞는 것): 취소(시설 취소일 있음·등록 취하 Y) → 만료(만료일 < 오늘, 당일까지 유효)
   → 만료 임박(남은 날 ≤ 가장 이른 알림 단계, 기본 90) → 확인 필요(만료일 없음) → 유효(9999-12-31 포함).

저장(local_db factories 표, 칸은 그대로): registered_on·expires_on = **담당자 입력값만**, name·address = 찾은 값,
source = 코드를 찾은 곳(담당자 입력이 있으면 '담당자'), status = 마지막으로 계산한 상태(참고용).

공개 함수(다른 영역·alerts는 이것만): extract_code, add_years, resolve_dates, canceled_reason, status_for,
list_factories, update_manual, refresh_lookups
"""

import re
from datetime import date

from app.a2_registry.factory_codes import impfood_lookup, mfds_lookup
from app.a2_registry.factory_codes.models import ExpiresSource, FactoryCode, FactoryStatus
from app.a2_registry.records.service import (
    from_drive,
    is_dummy,
    product_from_drive,
    record_is_dummy,
    to_date,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.mfds import MfdsError
from app.core.storage import work_db_more as store

CODE_RE = re.compile(r"(?<![A-Z0-9])([A-Z]{2}\d{9})(?![0-9])")
FACTORY_KEY = "factory_code:"  # alerts_sent 기록 키 앞 글자: factory_code:<코드>:<만료일>
MANUAL_SOURCE = "담당자"
_last_lookup: dict[str, str] = {"error": "", "at": ""}


def extract_code(*texts: object) -> str:
    """'ALPHA CO. (cn123456789)' → 'CN123456789'. 영문 2자 + 숫자 9자리. 없으면 ''. 순수 함수."""
    m = CODE_RE.search(" ".join(str(t) for t in texts if t).upper())
    return m.group(1) if m else ""


def add_years(d: date, years: int) -> date:
    """2월 29일 + n년이 없는 해면 2월 28일."""
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, day=28)


def _first_date(item: dict | None, fields: tuple[str, ...]) -> date | None:
    for f in fields:
        d = to_date(str((item or {}).get(f) or ""))
        if d:
            return d
    return None


def resolve_dates(
    item: dict | None,
    manual_registered: date | None,
    manual_expires: date | None,
    years: int,
) -> tuple[date | None, date | None, ExpiresSource, bool]:
    """(등록일, 만료일, 출처, 추정 여부). 위에서부터 처음 있는 값. 순수 함수.
    담당자 입력은 API 등록일 + 년수(추정)보다 앞선다(AGENTS 0-5: 확정 값 우선, 연장한 공장 고치기)."""
    api_reg = _first_date(item, mfds_lookup.REGISTERED_FIELDS)
    api_exp = _first_date(item, mfds_lookup.EXPIRES_FIELDS)
    if api_exp:
        return api_reg, api_exp, "식약처", False
    if manual_expires:
        return manual_registered or api_reg, manual_expires, "담당자 입력", False
    if manual_registered:  # 담당자가 등록일만 넣음 → 등록일 + 년수(화면에 '추정'도 같이)
        return manual_registered, add_years(manual_registered, years), "담당자 입력", True
    if api_reg:
        return api_reg, add_years(api_reg, years), "추정", True
    return None, None, "", False


def canceled_reason(item: dict | None) -> str:
    """시설 취소일이 있거나 등록 취하 Y면 사유. 아니면 ''. 순수 함수."""
    item = item or {}
    out = []
    if str(item.get(mfds_lookup.FIELD_CANCELED) or "").strip():
        out.append(f"시설 취소({item[mfds_lookup.FIELD_CANCELED]})")
    if str(item.get(mfds_lookup.FIELD_WITHDRAWN) or "").strip().upper() == "Y":
        out.append("등록 취하")
    return ", ".join(out)


def status_for(
    expires: date | None, canceled: str, today: date, stages: list[int]
) -> tuple[FactoryStatus, int | None]:
    """(상태, 남은 날). 위에서부터 처음 맞는 것. 만료일 당일까지는 유효. 순수 함수."""
    days = (expires - today).days if expires else None
    if canceled:
        return "취소", days
    if expires is None or days is None:
        return "확인 필요", None
    if days < 0:
        return "만료", days
    if stages and days <= max(stages):
        return "만료 임박", days
    return "유효", days


def _discovered(shipper_id: str | None = None) -> dict[str, dict]:
    """등록 데이터(수입신고서 제품·실적)에서 업소코드 모으기. 더미 제외. code → {name, address, models, source}
    shipper_id를 주면 그 화주의 수입신고서·실적에 적힌 코드만(HS 피드백 12/02: 화주별 조회)."""
    found: dict[str, dict] = {}

    def add(code: str, name: str, address: str, models: list[str], source: str) -> None:
        if not code or is_dummy(name, address):
            return
        cur = found.setdefault(code, {"name": "", "address": "", "models": [], "source": source})
        cur["name"] = cur["name"] or (name or "")
        cur["address"] = cur["address"] or (address or "")
        for m in models:
            m = (m or "").upper()
            if m and m not in cur["models"]:
                cur["models"].append(m)

    for p in store.list_products(shipper_id or None):
        if not product_from_drive(p):
            continue
        code = extract_code(p.get("maker_code"), p.get("maker_name"))
        add(
            code,
            p.get("maker_name", ""),
            p.get("maker_address", ""),
            [p.get("model", "")],
            "제품 등록",
        )
    for rec, _ in store.list_records(shipper_id or None):
        if not from_drive(rec) or record_is_dummy(rec):
            continue
        code = extract_code(rec.factory_code, rec.factory_name)
        add(code, rec.factory_name, rec.factory_address, rec.products, "드라이브 실적")
    return found


def _rows(shipper_id: str | None = None) -> dict[str, dict]:
    """드라이브 자료에서 찾은 코드만(shipper_id면 그 화주 자료만). 저장된 줄(담당자 입력)을 이어 쓰고, 새 코드는 표에 넣는다."""
    saved = {r["code"]: r for r in store.list_factories() if CODE_RE.fullmatch(r["code"] or "")}
    rows: dict[str, dict] = {}
    for code, info in _discovered(shipper_id).items():
        if code in saved:
            rows[code] = saved[code]
        cur = rows.get(code)
        if cur is None:
            cur = {
                "code": code,
                "name": info["name"],
                "address": info["address"],
                "registered_on": None,
                "expires_on": None,
                "status": "확인 필요",
                "source": info["source"],
            }
            store.save_factory(cur)
            rows[code] = cur
        cur["_models"] = info["models"]
        cur["name"] = cur.get("name") or info["name"]
        cur["address"] = cur.get("address") or info["address"]
    return rows


def _sent_dates(code: str, expires_on: str | None) -> dict[str, str]:
    """지금 만료일 기준 단계별 보낸 날. 만료일이 바뀌면(연장) 비어서 처음부터 다시 센다."""
    if not expires_on:
        return {}
    key = f"{FACTORY_KEY}{code}:{expires_on}"
    return {
        str(r["stage"]): str(r["sent_at"])[:10]
        for r in store.list_alerts_sent()
        if r["record_no"] == key
    }


def merge_item(api_item: dict | None, site_item: dict | None) -> dict | None:
    """API 항목 + 수입식품정보마루 화면의 등록(승인)일·만료일·업소명을 한 항목으로. 둘 다 없으면 None. 순수 함수."""
    if not api_item and not site_item:
        return None
    out = dict(api_item or {})
    site = site_item or {}
    for label in (impfood_lookup.LABEL_REGISTERED, impfood_lookup.LABEL_EXPIRES):
        if site.get(label):
            out[label] = site[label]
    if site and not out.get(mfds_lookup.FIELD_NAME):
        out[mfds_lookup.FIELD_NAME] = site.get(impfood_lookup.LABEL_NAME, "")
    return out


def cached_item(code: str) -> tuple[bool, dict | None]:
    """(조회한 적 있음, 합친 항목). 캐시만 본다(네트워크 안 씀)."""
    api_seen, api_item = mfds_lookup.cached(code)
    site_seen, site_item = impfood_lookup.cached(code)
    return api_seen or site_seen, merge_item(api_item, site_item)


def build(row: dict, item: dict | None, looked_up: bool, today: date) -> FactoryCode:
    s = get_settings()
    man_reg = to_date(row.get("registered_on"))
    man_exp = to_date(row.get("expires_on"))
    reg, exp, src, est = resolve_dates(item, man_reg, man_exp, s.factory_code_valid_years)
    canceled = canceled_reason(item)
    status, days = status_for(exp, canceled, today, s.alert_days)
    if item:
        lookup = "식약처 확인"
    elif looked_up:
        lookup = "식약처에 없음"
    else:
        lookup = "조회 전"
    return FactoryCode(
        code=row["code"],
        name=row.get("name") or str((item or {}).get(mfds_lookup.FIELD_NAME) or ""),
        address=row.get("address") or str((item or {}).get(mfds_lookup.FIELD_ADDR) or ""),
        models=row.get("_models", []),
        registered_on=reg.isoformat() if reg else None,
        expires_on=exp.isoformat() if exp else None,
        expires_source=src,
        registered_field=mfds_lookup.registered_field(item) if src == "추정" else "",
        estimated=est,
        days_left=days,
        status=status,
        canceled=canceled,
        lookup=lookup,
        manual_registered_on=man_reg.isoformat() if man_reg else None,
        manual_expires_on=man_exp.isoformat() if man_exp else None,
        alerts_sent=_sent_dates(row["code"], exp.isoformat() if exp else None),
        source=row.get("source") or "",
    )


def list_factories(
    within_days: int | None = None, today: date | None = None, shipper_id: str | None = None
) -> list[FactoryCode]:
    """목록(식약처는 캐시만 본다). shipper_id면 그 화주 자료에 적힌 코드만.
    within_days를 주면 그 안에 만료되는 코드만(취소·확인 필요·만료 제외)."""
    today = today or date.today()
    out = []
    for row in _rows(shipper_id).values():
        if is_dummy(row.get("name"), row.get("address")) or row.get("source") == "samples(가상)":
            continue
        looked_up, item = cached_item(row["code"])
        out.append(build(row, item, looked_up, today))
    if within_days is not None:
        out = [
            f
            for f in out
            if f.status not in ("취소", "확인 필요")
            and f.days_left is not None
            and 0 <= f.days_left <= within_days
        ]
    order = {"취소": 0, "만료": 1, "만료 임박": 2, "확인 필요": 3, "유효": 4}
    return sorted(
        out, key=lambda f: (order[f.status], f.days_left if f.days_left is not None else 0, f.code)
    )


def refresh_lookups(force: bool = False) -> dict:
    """모든 코드를 식약처에서 찾는다(하루 캐시, force면 다시). 조회처 2곳(수입식품정보마루 화면: 등록·만료일,
    공공데이터포털 API: 취소·취하)은 따로 돈다. 한 곳이 키 없음 등으로 실패하면 그곳만 멈추고, 둘 다 실패하면 끝낸다."""
    codes = sorted(_rows())
    found = missing = 0
    errors = {"site": "", "api": ""}
    for code in codes:
        hit = False
        for where, fn in (("site", impfood_lookup.lookup), ("api", mfds_lookup.lookup)):
            if errors[where]:
                continue
            try:
                hit = bool(fn(code, force)) or hit
            except MfdsError as e:
                errors[where] = str(e)
        if errors["site"] and errors["api"]:
            break
        if hit:
            found += 1
        else:
            missing += 1
    error = " · ".join(e for e in errors.values() if e)
    _last_lookup.update(error=error, at=date.today().isoformat())
    return {"codes": len(codes), "found": found, "missing": missing, "error": error}


def last_lookup() -> dict[str, str]:
    return dict(_last_lookup)


def update_manual(code: str, changes: dict, today: date | None = None) -> FactoryCode:
    """담당자 입력(등록일·만료일). 보낸 칸만 바꾸고, 빈 값이면 지운다. 다시 조회해도 유지된다."""
    code = extract_code(code) or code.strip().upper()
    rows = _rows()
    row = rows.get(code)
    if not row:
        raise AppError("not_found", f"해외제조업소 코드 {code}이(가) 없습니다.", 404)
    for key in ("registered_on", "expires_on"):
        if key not in changes:
            continue
        raw = changes[key]
        d = to_date(raw) if raw else None
        if raw and not d:
            raise AppError("invalid_input", "날짜는 YYYY-MM-DD 형식으로 넣어 주세요.")
        row[key] = d.isoformat() if d else None
    if row.get("registered_on") or row.get("expires_on"):
        row["source"] = MANUAL_SOURCE
    looked_up, item = cached_item(code)
    model = build(row, item, looked_up, today or date.today())
    store.save_factory(
        {**{k: v for k, v in row.items() if not k.startswith("_")}, "status": model.status}
    )
    return model

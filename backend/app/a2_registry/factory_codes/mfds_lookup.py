"""식약처 해외제조업소 API에서 업소코드 1개 찾기. 담당: YHS [신규] A2-5 (HS 요청 12/01)

API: 공공데이터포털 1471000 IprtFoodOvseaMnftBsshInfoService02/getIprtFoodOvseaMnftBsshInfoInq02
- 이 API는 업소코드 검색 조건을 무시하고 전체 목록(약 12만 건)을 **업소코드 순**으로 준다.
  → 페이지 번호를 반씩 좁혀 가며(이진 탐색) 그 코드가 든 페이지를 찾는다. 약 10~12번 호출.
- 결과(찾음·없음)와 읽은 페이지는 하루 동안 로컬 캐시(api_cache)에 둔다.
- 인증키(MFDS_OVERSEAS_MAKER_API_KEY)는 로그·오류 글에 남기지 않는다. 오류는 종류 이름만.
- core/mfds.py(KHS)는 회사명 검색용이라 한 페이지만 받는 함수가 없어 여기서 직접 부른다(주소·경로 상수는 공유).

**칸 이름은 이 파일 맨 위 한 곳에서만 정한다.** 등록일·만료일 칸은 칸 이름 확인 도구
(`python -m app.a2_registry.factory_codes.inspect_fields`) 결과를 보고 REGISTERED_FIELDS·EXPIRES_FIELDS에 넣는다.
비어 있으면 API 날짜를 쓰지 않는다(담당자 입력 → 없으면 "확인 필요").
"""

import math
from collections.abc import Callable

import httpx

from app.core.config import get_settings
from app.core.mfds import BASE_URL, MAKER_PATH, MfdsError
from app.core.storage import work_db_more as store

# ── 응답 칸 이름 (확인된 칸) ──
FIELD_CODE = "OCTR_MNFT_BSSH_CD"  # 업소코드
FIELD_NAME = "OCTR_MNFT_BSSH_NM"  # 회사명
FIELD_ADDR = "OCTR_MNFT_BSSH_ADDR"  # 주소
FIELD_CANCELED = "FCLT_RTRCN_DT"  # 시설 취소일(값 있으면 취소)
FIELD_WITHDRAWN = "DSCTN_YN"  # 등록 취하 Y/N
# ── 날짜 칸: 칸 이름 확인 도구 결과로 정한다(앞에서부터 처음 값이 있는 칸을 쓴다) ──
REGISTERED_FIELDS: tuple[str, ...] = ()  # 등록일 칸 후보
EXPIRES_FIELDS: tuple[str, ...] = ()  # 만료일(유효기간 종료일) 칸 후보

ROWS = 100  # API 최대
CACHE_HOURS = 24
DATE_HINTS = ("DT", "YMD", "DATE")

Page = tuple[list[dict], int]  # (항목 목록, 전체 건수)
FetchPage = Callable[[int], Page]


def _items(body: dict) -> list[dict]:
    items = body.get("items") or []
    items = items if isinstance(items, list) else [items]
    return [i.get("item", i) if isinstance(i, dict) else {} for i in items]


def fetch_page(page_no: int, rows: int = ROWS) -> Page:
    """한 페이지 받기(하루 캐시). 키 없음·통신 실패면 MfdsError(키는 글에 넣지 않음)."""
    ck = f"maker_page:{rows}:{page_no}"
    hit = store.cache_get(ck, CACHE_HOURS)
    if isinstance(hit, dict):
        return list(hit.get("items", [])), int(hit.get("total", 0))
    key = get_settings().mfds_overseas_maker_api_key
    if not key:
        raise MfdsError("식약처 API 키가 없습니다(MFDS_OVERSEAS_MAKER_API_KEY)")
    try:
        r = httpx.get(
            BASE_URL + MAKER_PATH,
            params={"serviceKey": key, "pageNo": page_no, "numOfRows": rows, "type": "json"},
            timeout=60,
        )
        r.raise_for_status()
        d = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise MfdsError(f"식약처 조회 실패({type(e).__name__})") from None
    header = d.get("header") or d.get("response", {}).get("header", {})
    body = d.get("body") or d.get("response", {}).get("body", {})
    if header.get("resultCode") not in ("00", "0", None):
        raise MfdsError(f"식약처 결과코드 {header.get('resultCode')}")
    items, total = _items(body), int(body.get("totalCount") or 0)
    store.cache_put(ck, {"items": items, "total": total})
    return items, total


def _code(item: dict) -> str:
    return str(item.get(FIELD_CODE) or "").strip().upper()


def search_code(code: str, fetch: FetchPage, rows: int = ROWS) -> dict | None:
    """업소코드 순 전체 목록에서 code가 든 페이지를 이진 탐색으로 찾아 그 항목을 돌려준다. 없으면 None.
    fetch(page_no) → (항목, 전체 건수). 순수 함수(네트워크는 fetch가 한다)."""
    code = code.strip().upper()
    first, total = fetch(1)
    if not total or not first:
        return None
    lo, hi = 1, max(1, math.ceil(total / rows))
    page_items: dict[int, list[dict]] = {1: first}
    while lo <= hi:
        mid = (lo + hi) // 2
        items = page_items.get(mid)
        if items is None:
            items = fetch(mid)[0]
            page_items[mid] = items
        codes = [_code(i) for i in items if _code(i)]
        if not codes:
            return None
        if code < codes[0]:
            hi = mid - 1
        elif code > codes[-1]:
            lo = mid + 1
        else:
            return next((i for i in items if _code(i) == code), None)
    return None


def lookup(code: str, force: bool = False) -> dict | None:
    """업소코드 → 식약처 항목(없으면 None). 하루 캐시. force면 캐시를 무시하고 다시 찾는다."""
    ck = f"maker_code:{code.upper()}"
    if not force:
        hit = store.cache_get(ck, CACHE_HOURS)
        if isinstance(hit, dict):
            return hit.get("item")
    item = search_code(code, fetch_page)
    store.cache_put(ck, {"item": item})
    return item


def cached(code: str) -> tuple[bool, dict | None]:
    """(캐시에 있음, 항목). 화면 목록은 이것만 쓴다(네트워크 안 씀)."""
    hit = store.cache_get(f"maker_code:{code.upper()}", CACHE_HOURS)
    if isinstance(hit, dict):
        return True, hit.get("item")
    return False, None


def field_names(item: dict) -> tuple[list[str], list[str]]:
    """(전체 칸 이름, 날짜처럼 보이는 칸 이름). 값은 다루지 않는다. 순수 함수."""
    names = sorted(item)
    return names, [n for n in names if any(h in n.upper() for h in DATE_HINTS)]

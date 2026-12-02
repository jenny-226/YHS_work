"""수입식품정보마루(impfood.mfds.go.kr) 해외제조업소 조회 화면에서 업소코드 1개의 등록(승인)일·만료일 읽기.
담당: YHS [신규] A2-5 (YHS 실습 코드 lookup_bssh.py 12/02 이식)

- 공공데이터포털 API 응답에는 등록일·만료일 칸이 없다(12/02 확인). 식약처 조회 화면 표에는
  '등록(승인)일'·'만료일'이 있어 그 값을 쓴다 → 출처 "식약처", 추정 아님.
- 화면 HTML을 읽는 방식이라 식약처가 화면을 바꾸면 깨질 수 있다. 표를 못 읽으면 None(없음)으로 두고
  짐작하지 않는다(담당자 입력 → 없으면 "확인 필요").
- 결과는 하루 동안 로컬 캐시(api_cache)에 둔다. 여러 코드를 조회할 때 요청 사이를 띄운다(REQUEST_GAP_SEC).
- 회사명·주소는 로그·오류 글에 남기지 않는다. 오류는 종류 이름만.
"""

import time
from html.parser import HTMLParser

import httpx

from app.core.mfds import MfdsError
from app.core.storage import work_db_more as store

BASE_URL = "https://impfood.mfds.go.kr/CFCCC01F02/getList2"
REFERER_URL = "https://impfood.mfds.go.kr/CFCCC01F02"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
# ── 화면 표의 칸 이름(라벨). 이 파일 맨 위 한 곳에서만 정한다 ──
LABEL_CODE = "업소코드"
LABEL_NAME = "업소명"
LABEL_COUNTRY = "국가"
LABEL_REGISTERED = "등록(승인)일"
LABEL_EXPIRES = "만료일"

CACHE_HOURS = 24
TIMEOUT_SEC = 15
REQUEST_GAP_SEC = 0.5  # 식약처 화면에 연달아 요청하지 않게
_last_request = 0.0


class _TableParser(HTMLParser):
    """<tbody class="tb_left"> 안의 <td><strong class="td-title">라벨</strong>값</td>를 업소별 dict로."""

    def __init__(self) -> None:
        super().__init__()
        self._in_tbody = False
        self._depth = 0
        self._in_td = False
        self._in_title = False
        self._label: list[str] = []
        self._value: list[str] = []
        self._record: dict[str, str] = {}
        self.records: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = (dict(attrs).get("class") or "").split()
        if tag == "tbody":
            if "tb_left" in classes and not self._in_tbody:
                self._in_tbody, self._depth = True, 1
                return
            if self._in_tbody:
                self._depth += 1
        if not self._in_tbody:
            return
        if tag == "td":
            self._in_td, self._label, self._value = True, [], []
        elif tag == "strong" and self._in_td and "td-title" in classes:
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if not self._in_tbody:
            return
        if tag == "tbody":
            self._depth -= 1
            if self._depth <= 0:
                self._flush()
                self._in_tbody = False
            return
        if tag == "strong" and self._in_title:
            self._in_title = False
        elif tag == "td" and self._in_td:
            self._in_td = False
            label = " ".join("".join(self._label).split())
            value = " ".join("".join(self._value).split())
            if label:
                if label == "번호" and self._record:  # '번호'가 다시 나오면 다음 업소
                    self._flush()
                self._record[label] = value

    def handle_data(self, data: str) -> None:
        if self._in_td:
            (self._label if self._in_title else self._value).append(data)

    def _flush(self) -> None:
        if self._record and LABEL_CODE in self._record:
            self.records.append(self._record)
        self._record = {}


def parse_html(html: str) -> list[dict[str, str]]:
    """조회 화면 HTML → 업소 dict 목록(같은 코드·등록일·만료일 중복 제거). 순수 함수."""
    p = _TableParser()
    p.feed(html)
    p.close()
    seen: set[tuple[str, str, str]] = set()
    out = []
    for r in p.records:
        key = (r.get(LABEL_CODE, ""), r.get(LABEL_REGISTERED, ""), r.get(LABEL_EXPIRES, ""))
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def pick(records: list[dict[str, str]], code: str) -> dict[str, str] | None:
    """코드가 정확히 같은 업소 1개(여러 개면 만료일이 가장 늦은 것). 없으면 None. 순수 함수."""
    code = code.strip().upper()
    same = [r for r in records if r.get(LABEL_CODE, "").strip().upper() == code]
    if not same:
        return None
    return max(same, key=lambda r: r.get(LABEL_EXPIRES, ""))


def fetch_html(code: str) -> str:
    """조회 화면 HTML 받기. 통신 실패면 MfdsError(종류 이름만)."""
    global _last_request
    wait = REQUEST_GAP_SEC - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    params = {
        "page": "1",
        "limit": "10",
        "active2": "active",
        "totalCnt2": "",
        "srchBsshCode": code.strip(),
        "srchEstCd": "",
        "srchBsshTy": "ovsmnfst",
        "srchBsshSttus": "ALL",
        "srchNtnCd": "",
        "srchBsshNm": "",
        "srchBsshAddr": "",
        "srchFoodSeCd": "",
    }
    headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": REFERER_URL,
        "User-Agent": USER_AGENT,
    }
    try:
        r = httpx.get(BASE_URL, params=params, headers=headers, timeout=TIMEOUT_SEC)
        r.raise_for_status()
        return r.text
    except httpx.HTTPError as e:
        raise MfdsError(f"수입식품정보마루 조회 실패({type(e).__name__})") from None
    finally:
        _last_request = time.monotonic()


def lookup(code: str, force: bool = False) -> dict[str, str] | None:
    """업소코드 → 화면 표의 업소 1개(없으면 None). 하루 캐시. force면 다시 읽는다."""
    ck = f"impfood_code:{code.strip().upper()}"
    if not force:
        hit = store.cache_get(ck, CACHE_HOURS)
        if isinstance(hit, dict):
            return hit.get("item")
    item = pick(parse_html(fetch_html(code)), code)
    store.cache_put(ck, {"item": item})
    return item


def cached(code: str) -> tuple[bool, dict[str, str] | None]:
    """(캐시에 있음, 업소). 화면 목록은 이것만 쓴다(네트워크 안 씀)."""
    hit = store.cache_get(f"impfood_code:{code.strip().upper()}", CACHE_HOURS)
    if isinstance(hit, dict):
        return True, hit.get("item")
    return False, None

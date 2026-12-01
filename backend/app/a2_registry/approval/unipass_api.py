"""유니패스 조회: 검사검역내역(API004)·화물통관진행정보. 담당: YHS [개선] A2-2

core/unipass/client.py와 같은 주소·파라미터를 쓰되, 통지번호 찾기에 필요한 구분을 더한다.
- 통신 실패(NetError)·인증 오류(AuthError)를 '못 찾음'과 나눈다. 둘 다 '못 찾음'으로 기록하지 않는다.
- 인증키는 로그·오류 글에서 가린다(crkyCn=***).
- UNIPASS_MODE=live가 아니면 부르지 않는다. 가상(mock) 검사검역내역은 만들지 않는다(더미 금지, HS 요청 12/01).
신청서 작성·전송 코드는 만들지 않는다(AGENTS 0-4).
"""

import re
import xml.etree.ElementTree as ET
from datetime import date

import httpx
from pydantic import BaseModel
from pydantic import Field as PField

from app.a2_registry.approval import rules
from app.core.config import get_settings
from app.core.unipass.client import CARGO_URL, INSPECTION_URL, MFDS_AGENCY

MAX_DEGREE = 200  # 차수 상한
AUTH_RE = re.compile(r"인증|crky|키")


class NetError(Exception):
    """통신 실패. 다음 실행에서 다시 한다."""


class AuthError(Exception):
    """인증 오류(키 확인 필요)."""


class InspectionItem(BaseModel):
    degree: str  # 차수 01, 02 …
    spec: str = ""  # prnmStsz 품명규격
    qty: str = ""
    weight: str = ""
    cargo_no: str = ""  # cargMtNo


class Inspection(BaseModel):
    notice_no: str
    applied_on: str = ""  # rqstDt 접수일자
    approved_on: str = ""  # inscQuanDtrmDt 판정일자
    result: str = ""  # inscQuanPsxaYn 합격 여부
    office: str = ""  # inscQuanIttNm 검사소
    items: list[InspectionItem] = PField(default_factory=list)
    models: list[str] = PField(default_factory=list)  # 품명규격 괄호 안 모델(실적 인정 모델)


def mask(text: str, key: str = "") -> str:
    out = re.sub(r"(crkyCn=)[^&\s'\"]+", r"\1***", text or "")
    return out.replace(key, "***") if key else out


def live_ready() -> bool:
    s = get_settings()
    return s.unipass_mode == "live" and bool(s.unipass_inspection_api_key)


def cargo_ready() -> bool:
    s = get_settings()
    return s.unipass_mode == "live" and bool(s.unipass_cargo_api_key)


def _fetch(url: str, params: dict, key: str) -> ET.Element:
    try:
        r = httpx.get(url, params=params, timeout=get_settings().unipass_timeout_sec)
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except (httpx.HTTPError, ET.ParseError) as e:
        raise NetError(mask(f"유니패스 조회 실패({type(e).__name__})", key)) from None
    msg = (root.findtext(".//ntceInfo") or "").strip()
    if msg and AUTH_RE.search(msg):
        raise AuthError("유니패스 인증 오류: 인증키 확인 필요(crkyCn=***)")
    return root


def _gv(el: ET.Element, tag: str) -> str:
    f = el.find(f".//{tag}")
    return f.text.strip() if f is not None and f.text else ""


def _count(root: ET.Element) -> int:
    try:
        return int(_gv(root, "tCnt") or "0")
    except ValueError:
        return 0


def query_degree(notice_no: str, degree: int) -> ET.Element:
    s = get_settings()
    key = s.unipass_inspection_api_key
    return _fetch(
        INSPECTION_URL,
        {
            "crkyCn": key,
            "inscQuanItt": MFDS_AGENCY,
            "ntfcNo": notice_no,
            "dgcnt": f"{degree:02d}",
        },
        key,
    )


def exists(notice_no: str) -> bool:
    """맞혀 보기용: 차수 01 결과 건수(tCnt) > 0이면 정답."""
    return _count(query_degree(notice_no, 1)) > 0


def parse_items(root: ET.Element, degree: int) -> list[InspectionItem]:
    """한 차수 응답의 품목들. 목록 요소 이름이 달라도 prnmStsz가 든 요소마다 1개."""
    parents: list[ET.Element] = []
    for el in root.iter():
        if any(ch.tag == "prnmStsz" for ch in el):
            parents.append(el)
    if not parents and _gv(root, "prnmStsz"):
        parents = [root]
    return [
        InspectionItem(
            degree=f"{degree:02d}",
            spec=_gv(p, "prnmStsz"),
            qty=_gv(p, "qty"),
            weight=_gv(p, "wght"),
            cargo_no=_gv(p, "cargMtNo"),
        )
        for p in parents
    ]


def fetch_inspection(notice_no: str) -> Inspection | None:
    """차수를 01부터 빈 결과(tCnt=0)까지(상한 200). 01이 비면 None."""
    first = query_degree(notice_no, 1)
    if _count(first) <= 0:
        return None
    out = Inspection(
        notice_no=notice_no,
        applied_on=rules.to_iso(_gv(first, "rqstDt")),
        approved_on=rules.to_iso(_gv(first, "inscQuanDtrmDt")),
        result=_gv(first, "inscQuanPsxaYn"),
        office=_gv(first, "inscQuanIttNm"),
    )
    root = first
    for degree in range(1, MAX_DEGREE + 1):
        if degree > 1:
            root = query_degree(notice_no, degree)
            if _count(root) <= 0:
                break
        out.items.extend(parse_items(root, degree))
    for it in out.items:
        for m in rules.models_from_spec(it.spec):
            if m not in out.models:
                out.models.append(m)
    return out


def cargo_texts(bl_no: str = "", cargo_no: str = "") -> list[str]:
    """화물통관진행정보의 처리 이벤트마다 모든 칸 글자를 한 줄로(통지번호 찾기용).
    화물관리번호가 있으면 그것으로, 없으면 B/L(House → Master, 최근 3개년)."""
    s = get_settings()
    key = s.unipass_cargo_api_key
    queries: list[dict] = []
    if cargo_no:
        queries.append({"cargMtNo": cargo_no})
    if bl_no:
        year = date.today().year
        for y in (year, year - 1, year - 2):
            for field in ("hblNo", "mblNo"):
                queries.append({field: bl_no, "blYy": str(y)})
    for q in queries:
        root = _fetch(CARGO_URL, {"crkyCn": key, **q}, key)
        if _count(root) <= 0:
            continue
        msg = (root.findtext(".//ntceInfo") or "").strip()
        if msg.startswith("[N00]"):  # 여러 건 → 대표 화물관리번호로 다시
            first = root.findtext(".//cargMtNo")
            if first:
                root = _fetch(CARGO_URL, {"crkyCn": key, "cargMtNo": first}, key)
        events = root.findall(".//cargCsclPrgsInfoDtlQryVo")
        return [" ".join((ch.text or "").strip() for ch in ev) for ev in events]
    return []

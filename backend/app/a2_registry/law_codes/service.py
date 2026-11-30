"""법령자료(공유본) 폴더 → 재질 코드명·재질 코드 표. 담당: YHS [신규] (HS 요청 11/30)

- 드라이브 법령자료 폴더(DRIVE_LAW_FOLDER_ID)에서 '03 …' 문서(재질 코드표, docx 또는 구글 문서)를 **읽기만** 한다.
  폴더 안 하위 폴더(예: 법령자료/법령자료/)도 2단계까지 찾는다. 쓰기·이동·삭제 없음.
- 문서 글자의 `재질 코드명 [D…14자리]` 쌍을 뽑는다(PM 적재 스크립트 build_public_seed.py와 같은 형식).
- 결과는 로컬 DATA_DIR/registry/law_material_codes.json에만 둔다(공개 정보, 화주 정보 없음).
- 등록 후보(수입신고서·시험성적서)에서 쓰는 곳: 빈 재질 코드 채우기, 코드·이름 불일치 경고(RULES 11-1),
  공식 재질 코드명 확인.

공개 함수: material_code_map, status, refresh, parse_codes, docx_text
"""

import io
import json
import re
import zipfile
from datetime import date
from pathlib import Path

import httpx

from app.core.config import get_settings
from app.core.storage import drive, google_auth

CODE_RE = re.compile(r"([가-힣A-Za-z0-9()\-·, ]+?)\s*\[(D\d{4}[0-9A-Z]{9})\]")
DOC_PREFIX = "03"
GDOC_MIME = "application/vnd.google-apps.document"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_NAME = 40  # 재질 코드명이 이보다 길면 문장 일부로 본다


def _cache() -> Path:
    return get_settings().data_path / "registry" / "law_material_codes.json"


def docx_text(data: bytes) -> str:
    """docx 바이트 → 글자(문단마다 줄바꿈). 순수 함수."""
    xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab/>", "\t", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    for a, b in (("&lt;", "<"), ("&gt;", ">"), ("&amp;", "&"), ("&quot;", '"'), ("&apos;", "'")):
        text = text.replace(a, b)
    return text


def parse_codes(text: str) -> dict[str, str]:
    """'금속제(불소수지도장) [D5000002B20000]' → {이름: 코드}. 순수 함수."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        for m in CODE_RE.finditer(line):
            name = m.group(1).strip(" ,·")
            if name and len(name) <= MAX_NAME:
                out.setdefault(name, m.group(2))
    return out


def material_code_map() -> dict[str, str]:
    """저장해 둔 재질 코드표(이름 → 코드). 없으면 빈 표. 드라이브를 부르지 않는다."""
    p = _cache()
    if not p.exists():
        return {}
    try:
        return dict(json.loads(p.read_text(encoding="utf-8")).get("codes", {}))
    except (ValueError, OSError):
        return {}


def status() -> dict:
    p = _cache()
    if not p.exists():
        return {"loaded": False, "count": 0, "file": "", "as_of": ""}
    try:
        body = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {"loaded": False, "count": 0, "file": "", "as_of": ""}
    return {
        "loaded": True,
        "count": len(body.get("codes", {})),
        "file": body.get("file", ""),
        "as_of": body.get("as_of", ""),
    }


def _find_doc(root: str, h: dict[str, str]) -> dict | None:
    """root와 그 아래 2단계 폴더에서 이름이 '03'으로 시작하는 docx·구글 문서."""
    level = [root]
    for _ in range(3):
        nxt: list[str] = []
        for fid in level:
            for f in drive.list_children(fid, h):
                name = str(f.get("name", ""))
                mime = f.get("mimeType")
                if mime == drive.FOLDER_MIME:
                    nxt.append(f["id"])
                elif name.startswith(DOC_PREFIX) and (
                    mime == GDOC_MIME or name.lower().endswith(".docx")
                ):
                    return f
        level = nxt
    return None


def _download(f: dict, h: dict[str, str]) -> bytes:
    if f.get("mimeType") == GDOC_MIME:
        r = httpx.get(
            f"{drive.API}/{f['id']}/export",
            params={"mimeType": DOCX_MIME, "supportsAllDrives": "true"},
            headers=h,
            timeout=120,
        )
        r.raise_for_status()
        return r.content
    return drive.download(f["id"], h)


def refresh() -> dict:
    """드라이브 법령자료 폴더에서 재질 코드표를 다시 읽어 저장. {ok, reason, count, file}"""
    s = get_settings()
    if not s.drive_law_folder_id:
        return {"ok": False, "reason": "DRIVE_LAW_FOLDER_ID 없음", "count": 0, "file": ""}
    h = google_auth.headers()
    if not h:
        return {"ok": False, "reason": "token.json 없음(구글 로그인 필요)", "count": 0, "file": ""}
    try:
        f = _find_doc(s.drive_law_folder_id, h)
        if not f:
            return {
                "ok": False,
                "reason": "법령자료 폴더에 '03 …' 재질 코드 문서 없음",
                "count": 0,
                "file": "",
            }
        codes = parse_codes(docx_text(_download(f, h)))
    except (httpx.HTTPError, zipfile.BadZipFile, KeyError) as e:
        return {
            "ok": False,
            "reason": f"법령자료 읽기 실패({type(e).__name__})",
            "count": 0,
            "file": "",
        }
    if not codes:
        return {"ok": False, "reason": "재질 코드를 찾지 못함", "count": 0, "file": f["name"]}
    p = _cache()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps(
            {"file": f["name"], "as_of": date.today().isoformat(), "codes": codes},
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    return {"ok": True, "reason": "", "count": len(codes), "file": f["name"]}

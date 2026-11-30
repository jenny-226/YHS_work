"""법령자료 재질 코드표 읽기(드라이브 없이 글자만)."""

import io
import zipfile

from app.a2_registry.law_codes.service import docx_text, parse_codes
from app.a2_registry.upload.models import DeclMaterial
from app.a2_registry.upload.service import _norm_mat


def _docx(paragraphs: list[str]) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f"<w:document><w:body>{body}</w:body></w:document>")
    return buf.getvalue()


def test_parse_codes_from_docx():
    text = docx_text(
        _docx(["금속제(불소수지도장) [D5000002B20000], 폴리프로필렌 [D1000003000000]", "설명 문장"])
    )
    assert parse_codes(text) == {
        "금속제(불소수지도장)": "D5000002B20000",
        "폴리프로필렌": "D1000003000000",
    }


def test_norm_mat_fills_and_checks_codes():
    code_map = {"폴리프로필렌": "D1000003000000", "금속제(불소수지도장)": "D5000002B20000"}
    names, codes, warns = _norm_mat(
        [
            DeclMaterial(name="폴리프로필렌", code=""),
            DeclMaterial(name="금속제(불소수지도장)", code="D1000003000000"),
        ],
        set(),
        code_map,
    )
    assert names == ["금속제(불소수지도장)", "폴리프로필렌"]
    assert codes == ["D5000002B20000", "D1000003000000"]
    assert any("코드 판독 확인 필요" in w for w in warns)

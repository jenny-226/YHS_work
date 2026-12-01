"""드라이브 서류 접수 폴더(공유본) → 수입신고서·시험성적서 등록. 담당: YHS [신규] A2-4 (HS 요청 11/30)

위치: 서류 접수(DRIVE_INBOX_FOLDER_ID) / {화주 폴더} / 현품사진 및 한글표시 사항 / {모델명} /
  - 수입신고서*.json, 시험성적서*.json (모델 폴더 바로 아래)
  - 정밀실적*/ 하위 폴더 안의 *.json (시험성적서·수입신고서 판독 JSON)
- 화주 폴더 이름: 4번 기업 설정(get_rules)의 `drive_folder_name`(예: A기업) → 없으면 '{화주ID}기업'(공유 드라이브
  지도 11/28) → '{화주ID}'. 설정 키는 JUJ에 추가 요청(rules/*.json). 화주 실명은 쓰지 않는다(가명 폴더 이름만).
- 정밀실적 폴더가 비어 있으면 그냥 건너뛴다.
- **읽기만 한다.** 공유본은 읽기 전용(core drive 11/30 규칙). 폴더를 만들거나 옮기거나 지우지 않는다.
  화주 폴더·'현품사진 및 한글표시 사항' 폴더가 없으면 만들지 않고 이유만 돌려준다(HS 요청 12/01).
  collect는 목록 함수(list_fn)만 받으므로 쓰기를 할 수 없다. 받기는 drive.download(GET)만 쓴다.
- 기존 등록과 겹치고 값이 다른 서류는 바로 덮어쓰지 않고 검수 대기(pending_upload_id)로 돌린다(upload hold_diffs).
- JSON만 등록한다(기존 도구 판독 JSON 형식, AI 안 씀). PDF·사진은 세어서 알려 주기만 한다
  (PDF는 화면의 [수입신고서·성적서 올리기]로 — 그쪽이 AI 판독·화주명 가리기를 거친다).
- 등록은 upload.create_upload → commit_upload를 그대로 쓴다(화면으로 올린 것과 같은 규칙·근거).
  재질 코드는 법령자료 재질 코드표(law_codes)로 채우고 확인한다.
- 이미 가져온 드라이브 파일은 DATA_DIR/registry/drive_seen.json에 `id:버전(md5·수정 시각)`으로 기록해 다시 받지 않는다.
  드라이브에서 파일 내용이 바뀌면 버전이 달라져 다시 읽는다(force면 전부 다시).
- 수동 올리기와 같은 내용이면 upload가 내용 해시로 걸러 두 번 등록하지 않는다("already"로 센다).
- 화면·로그에는 개수와 폴더 이름(모델)만 낸다. 원본 파일 내용은 내보내지 않는다.

공개 함수: collect, sync_shipper
"""

import json
from collections.abc import Callable
from pathlib import Path

import httpx

from app.a2_registry.law_codes import service as law_codes
from app.a2_registry.records.service import is_dummy
from app.a2_registry.upload import service as upload
from app.a4_settings.engine.service import get_rules, rule
from app.core.config import get_settings
from app.core.storage import drive, google_auth

MODEL_DOCS_DIR = "현품사진 및 한글표시 사항"
PRECISE_PREFIX = "정밀실적"
DOC_WORDS = ("수입신고서", "시험성적서", "검사성적서")

ListFn = Callable[[str], list[dict]]


def shipper_folder_names(shipper_id: str) -> list[str]:
    """드라이브 화주 폴더 이름 후보(앞에서부터 찾는다). 기업 설정 drive_folder_name이 첫 번째."""
    names: list[str] = []
    try:
        configured = rule(get_rules(shipper_id), "drive_folder_name", "")
    except Exception:  # noqa: BLE001 - 설정을 못 읽어도 기본 이름으로 찾는다
        configured = ""
    for n in (str(configured or "").strip(), f"{shipper_id}기업", shipper_id):
        if n and n not in names:
            names.append(n)
    return names


def version(f: dict) -> str:
    """드라이브 파일 버전(내용이 바뀌면 달라짐): md5 → 수정 시각 → 없으면 id만."""
    return f"{f['id']}:{f.get('md5Checksum') or f.get('modifiedTime') or ''}"


def list_with_version(folder_id: str, h: dict[str, str]) -> list[dict]:
    """폴더 안 항목 + md5·수정 시각(읽기만). core drive.list_children은 이 칸을 주지 않아 여기서 직접 부른다."""
    out: list[dict] = []
    token = ""
    while True:
        params = {
            "q": f"'{folder_id}' in parents and trashed = false",
            "fields": "nextPageToken,files(id,name,mimeType,md5Checksum,modifiedTime)",
            "pageSize": 200,
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        if token:
            params["pageToken"] = token
        r = httpx.get(drive.API, params=params, headers=h, timeout=30)
        r.raise_for_status()
        body = r.json()
        out += body.get("files", [])
        token = body.get("nextPageToken", "")
        if not token:
            return out


def _is_folder(f: dict) -> bool:
    return f.get("mimeType") == drive.FOLDER_MIME


def _pick(kids: list[dict], names: list[str]) -> dict | None:
    for want in names:
        for k in kids:
            if _is_folder(k) and k.get("name") == want:
                return k
    return None


def collect(root: str, shipper_id: str, list_fn: ListFn) -> dict:
    """드라이브를 훑어 가져올 JSON 목록을 만든다(받지는 않음). list_fn(folder_id) → 자식 목록.

    반환: {ok, reason, path, models, files:[{id, name, model, where}], other:{pdf, image, etc}}
    """
    out: dict = {"ok": False, "reason": "", "path": "", "models": 0, "files": [], "other": {}}
    shipper = _pick(list_fn(root), shipper_folder_names(shipper_id))
    if not shipper:
        out["reason"] = f"화주 폴더 없음({' 또는 '.join(shipper_folder_names(shipper_id))})"
        return out
    docs = _pick(list_fn(shipper["id"]), [MODEL_DOCS_DIR])
    out["path"] = f"{shipper['name']}/{MODEL_DOCS_DIR}"
    if not docs:
        out["reason"] = f"'{out['path']}' 폴더 없음"
        return out
    other: dict[str, int] = {}

    def take(f: dict, model: str, where: str) -> None:
        name = str(f.get("name", ""))
        low = name.lower()
        if low.endswith(".json"):
            out["files"].append(
                {"id": f["id"], "name": name, "model": model, "where": where, "ver": version(f)}
            )
        elif low.endswith(".pdf"):
            other["pdf"] = other.get("pdf", 0) + 1
        elif low.endswith((".png", ".jpg", ".jpeg")):
            other["image"] = other.get("image", 0) + 1
        else:
            other["etc"] = other.get("etc", 0) + 1

    for m in list_fn(docs["id"]):
        if not _is_folder(m):
            continue
        model = str(m.get("name", "")).strip()
        out["models"] += 1
        for f in list_fn(m["id"]):
            name = str(f.get("name", ""))
            if _is_folder(f):
                if name.startswith(PRECISE_PREFIX):
                    for g in list_fn(f["id"]):  # 비어 있으면 아무것도 안 함
                        if not _is_folder(g):
                            take(g, model, name)
                continue
            if name.lower().endswith(".json") and not any(w in name for w in DOC_WORDS):
                continue  # 라벨·기타 JSON은 등록 서류가 아님
            take(f, model, "")
    out["other"] = other
    out["ok"] = True
    return out


def _seen_path() -> Path:
    return (
        get_settings().data_path / "registry" / "drive_seen_v2.json"
    )  # v2: 드라이브 표시(origin)를 붙이려고 한 번 다시 읽음


def _load_seen() -> dict[str, str]:
    p = _seen_path()
    try:
        return dict(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else {}
    except (ValueError, OSError):
        return {}


def _save_seen(seen: dict[str, str]) -> None:
    p = _seen_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(seen, ensure_ascii=False, indent=1), encoding="utf-8")


def split_json(data: bytes) -> list[bytes]:
    """JSON 파일 하나에 서류가 여러 개(배열)면 하나씩 나눈다. 못 읽으면 그대로(판독 실패로 표시됨)."""
    try:
        body = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return [data]
    if isinstance(body, list):
        return [json.dumps(x, ensure_ascii=False).encode("utf-8") for x in body if x]
    return [data]


def _no_nulls(v: object) -> object:
    """판독 JSON의 null 글자 칸 → 빈 글자(TestReport 모델이 null 글자를 받지 않음)."""
    if isinstance(v, dict):
        return {k: ("" if x is None else _no_nulls(x)) for k, x in v.items()}
    if isinstance(v, list):
        return [_no_nulls(x) for x in v]
    return v


def _clean(data: bytes) -> bytes:
    try:
        body = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return data
    return json.dumps(_no_nulls(body), ensure_ascii=False).encode("utf-8")


def sync_shipper(shipper_id: str, known: set[str], force: bool = False) -> dict:
    """드라이브 모델 폴더의 JSON을 받아 등록한다. 연결이 안 되면 ok=False + 이유(아무것도 바꾸지 않음)."""
    res: dict = {
        "ok": False,
        "reason": "",
        "path": "",
        "models": 0,
        "found": 0,
        "new": 0,
        "products": 0,
        "records": [],
        "skipped": [],
        "other": {},
        "warnings": 0,
        "already": 0,
        "dummy": 0,
        "pending": 0,
        "pending_upload_id": "",
    }
    st = drive.status()
    if not st["ok"]:
        res["reason"] = f"드라이브 미연결: {st['reason']}"
        return res
    h = google_auth.headers()
    if not h:
        res["reason"] = "드라이브 미연결: 구글 토큰 갱신 실패"
        return res
    root = get_settings().drive_inbox_folder_id
    try:
        found = collect(root, shipper_id, lambda fid: list_with_version(fid, h))
    except httpx.HTTPError as e:
        res["reason"] = f"드라이브를 읽지 못함: {type(e).__name__}"
        return res
    res.update(
        path=found["path"], models=found["models"], found=len(found["files"]), other=found["other"]
    )
    if not found["ok"]:
        res["reason"] = found["reason"]
        return res
    seen = {} if force else _load_seen()
    todo = [f for f in found["files"] if seen.get(f["id"]) != f["ver"]]
    files: list[tuple[str, bytes]] = []
    models: dict[str, str] = {}
    origin: dict[str, str] = {}  # 등록 후보 파일 이름 → 드라이브 파일 id
    try:
        for f in todo:
            data = drive.download(
                f["id"], h
            )  # 받기만(읽기 전용). 드라이브 파일을 고치거나 지우지 않는다
            for i, part in enumerate(split_json(data)):
                # 모델 폴더마다 같은 파일 이름(수입신고서.json)이라 모델·순번을 붙여 구분
                suffix = f" {i + 1}" if i else ""
                name = f"{f['model']} {Path(f['name']).stem}{suffix}.json"
                files.append((name, _clean(part)))
                models[name] = f["model"]
                origin[name] = f["id"]
    except httpx.HTTPError as e:
        res["reason"] = f"드라이브 파일을 받지 못함: {type(e).__name__}"
        return res
    res["ok"] = True
    res["new"] = len(todo)
    if not files:
        return res
    up = upload.create_upload(
        shipper_id,
        files,
        known,
        code_map=law_codes.material_code_map(),
        models=models,
        origin="drive",
    )
    res["warnings"] = sum(len(c["warnings"]) for c in up["candidates"])
    # 더미(가상·시연) 표시가 있는 서류는 넣지 않는다(HS 요청 12/01)
    dummy = [
        {"cand_id": c["cand_id"], "skip": True}
        for c in up["candidates"]
        if is_dummy(c["maker_name"], c["maker_address"], c["product_en"], c["filename"])
    ]
    res["dummy"] = len(dummy)
    # 기존 등록과 겹치고 값이 다른 서류는 바로 덮어쓰지 않고 검수 대기로(HS 요청 12/01)
    out = upload.commit_upload(up["upload_id"], dummy, hold_diffs=True)
    res.update(
        products=out["products"],
        records=out["records"],
        skipped=out["skipped"],
        already=out.get("already", 0),
        pending=out["pending"],
        pending_upload_id=out["pending_upload_id"],
    )
    # 검수 대기 서류는 '가져옴'으로 적지 않는다 → 승인 전에는 다음 동기화 때 다시 검수 대기로 올라온다
    held = {origin[n] for n in out["pending_files"] if n in origin}
    _save_seen({**_load_seen(), **{f["id"]: f["ver"] for f in todo if f["id"] not in held}})
    return res

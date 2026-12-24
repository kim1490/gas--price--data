#!/usr/bin/env python3
"""한국석유공사 오피넷 무료 오픈 API로 경남 18개 시·군 최저가 주유소 캐시를 만든다.

- 데이터 출처: 한국석유공사 오피넷 (https://www.opinet.co.kr)
- 비영리 경남 지역 주유소 최저가 비교용 캐시. 하루 3회 GitHub Actions 로 갱신한다.
- 인증키는 환경변수 OPINET_API_KEY 로만 읽는다. 키 값은 출력·파일·로그에 남기지 않는다.

사용법:
    OPINET_API_KEY=... python3 scripts/fetch_opinet.py
    python3 scripts/fetch_opinet.py --out data/gyeongnam-prices.json

호출 수 (1회 실행 = 37콜):
    - lowTop10.do: 경남 18개 시·군 × 유종 2개(휘발유 B027, 경유 D047) = 36콜
    - detailById.do: 삼화주유소(A0028152) 상세 1콜 (제로페이 안내용 주소·전화·가격 시각·부가시설)
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

API_BASE = "https://www.opinet.co.kr/api"
SOURCE = "한국석유공사 오피넷"
SOURCE_URL = "https://www.opinet.co.kr"
NOTICE = ("비영리 경남 지역 주유소 최저가 비교용 정보입니다. "
          "가격은 각 주유소가 오피넷에 고시한 가격이며 현장 가격과 다를 수 있습니다.")

# 오피넷 areaCode.do?area=09 (경남) 실측 결과
AREAS = [
    ("0902", "창원시"),
    ("0904", "진주시"),
    ("0906", "통영시"),
    ("0907", "사천시"),
    ("0908", "김해시"),
    ("0909", "밀양시"),
    ("0910", "거제시"),
    ("0911", "양산시"),
    ("0922", "의령군"),
    ("0923", "함안군"),
    ("0924", "창녕군"),
    ("0932", "고성군"),
    ("0934", "남해군"),
    ("0935", "하동군"),
    ("0936", "산청군"),
    ("0937", "함양군"),
    ("0938", "거창군"),
    ("0939", "합천군"),
]

# 유종 코드: B027 보통휘발유, D047 자동차경유
PRODUCTS = (("oil1", "B027"), ("oil3", "D047"))
PRODUCT_NAMES = {"B027": "oil1", "D047": "oil3"}
FUEL_NAMES = {"oil1": "휘발유", "oil3": "경유"}

# TOP 목록(lowTop10.do)에는 없는 가맹점 정보를 detailById.do 로 1곳만 보강한다.
# - A0028152: 함안군 가야읍 GS칼텍스 삼화주유소 (사용자가 제로페이 12% 적용을 확인한 곳)
DETAIL_STATIONS = ("A0028152",)

# 사용자가 확인한 제로페이 가맹 정보 (오피넷 API에는 결제수단 필드가 없다)
ZEROPAY_IDS = {"A0028152"}

BRANDS = {
    "SKE": "SK에너지",
    "GSC": "GS칼텍스",
    "HDO": "HD현대오일뱅크",
    "SOL": "S-OIL",
    "RTO": "알뜰주유소(자영)",
    "RTX": "고속도로알뜰",
    "NHO": "농협알뜰",
    "ETC": "자가상표",
    "E1G": "E1",
    "SKG": "SK가스",
}

# KATEC(오피넷) → WGS84 변환 보정값.
# 오피넷 좌표는 Bessel 1841 타원체 · 중앙자오선 128°E · 원점위도 38°N(KATEC)이며,
# 경남 지역에서 실측한 WGS84(카카오맵) 좌표와의 평균 차이를 보정한다. (오차 약 ±10m)
KATEC_DX = 206.5
KATEC_DY = -300.6

# KATEC TM 상수 (Bessel 1841, TM 중앙자오선 128°E, 원점위도 38°N, FE 400000, FN 600000)
_BESSEL_A = 6377397.155
_BESSEL_F = 1 / 299.1528128
_BESSEL_E2 = 2 * _BESSEL_F - _BESSEL_F * _BESSEL_F
_TM_FE = 400000.0
_TM_FN = 600000.0
_TM_LAT0 = math.radians(38.0)
_TM_LON0 = math.radians(128.0)


def _meridian_arc(phi: float) -> float:
    e2 = _BESSEL_E2
    return _BESSEL_A * (
        (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256) * phi
        - (3 * e2 / 8 + 3 * e2 ** 2 / 32 + 45 * e2 ** 3 / 1024) * math.sin(2 * phi)
        + (15 * e2 ** 2 / 256 + 45 * e2 ** 3 / 1024) * math.sin(4 * phi)
        - (35 * e2 ** 3 / 3072) * math.sin(6 * phi)
    )


def katec_to_wgs84(x: float, y: float) -> tuple[float, float]:
    """오피넷 KATEC 좌표(x, y)를 WGS84 (위도, 경도)로 바꾼다."""
    e2 = _BESSEL_E2
    ep2 = e2 / (1 - e2)
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    m0 = _meridian_arc(_TM_LAT0)
    m1 = m0 + (y - KATEC_DY - _TM_FN)
    mu = m1 / (_BESSEL_A * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    phi1 = (
        mu
        + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu)
        + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
        + (151 * e1 ** 3 / 96) * math.sin(6 * mu)
        + (1097 * e1 ** 4 / 512) * math.sin(8 * mu)
    )
    c1 = ep2 * math.cos(phi1) ** 2
    t1 = math.tan(phi1) ** 2
    n1 = _BESSEL_A / math.sqrt(1 - e2 * math.sin(phi1) ** 2)
    r1 = _BESSEL_A * (1 - e2) / (1 - e2 * math.sin(phi1) ** 2) ** 1.5
    d = (x - KATEC_DX - _TM_FE) / n1
    lat = phi1 - (n1 * math.tan(phi1) / r1) * (
        d * d / 2
        - (5 + 3 * t1 + 10 * c1 - 4 * c1 * c1 - 9 * ep2) * d ** 4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1 * t1 - 252 * ep2 - 3 * c1 * c1) * d ** 6 / 720
    )
    lon = _TM_LON0 + (
        d
        - (1 + 2 * t1 + c1) * d ** 3 / 6
        + (5 - 2 * c1 + 28 * t1 - 3 * c1 * c1 + 8 * ep2 + 24 * t1 * t1) * d ** 5 / 120
    ) / math.cos(phi1)
    return round(math.degrees(lat), 6), round(math.degrees(lon), 6)


def brand_name(code: str) -> str:
    return BRANDS.get(str(code or "").strip().upper(), str(code or "").strip())


def to_int(v) -> int:
    try:
        n = int(str(v).strip())
    except (TypeError, ValueError):
        return 0
    return n if n > 0 else 0


def clean(s, limit: int = 120) -> str:
    t = " ".join(str(s if s is not None else "").split())
    return t[:limit]


def area_of(addr: str, sgg: str = "", lot: str = "") -> str:
    """표시용 동네 이름: 주소의 읍·면·동·구 (예: 경남 함안군 가야읍 → 가야읍, 창원시 마산회원구 → 마산회원구).

    도로명주소에 없으면 지번주소의 동·리 이름을 쓴다.
    """
    for token in reversed(str(addr or "").split()):
        if token == sgg:
            continue
        if token.endswith(("읍", "면", "동", "구")) and not token.endswith("동리") and 2 <= len(token) <= 8:
            return token
    for token in str(lot or "").split():
        if token.endswith(("동", "리", "읍", "면", "가")) and 2 <= len(token) <= 6:
            return token
    return ""


def lot_short(lot_full: str) -> str:
    """지번주소 끝의 '리/동 + 번지'만 짧게. (예: 경남 함안군 가야읍 검암리 1053 → 검암리 1053)"""
    import re
    m = re.search(r"(\S+[리동가]\s*\d+(?:-\d+)?)\s*$", str(lot_full or ""))
    return m.group(1) if m else ""


def _oil_rows(payload):
    """오피넷 JSON 응답에서 RESULT.OIL 배열을 꺼낸다."""
    if not isinstance(payload, dict):
        return []
    result = payload.get("RESULT")
    if isinstance(result, list):
        result = result[0] if result else {}
    if not isinstance(result, dict):
        return []
    oil = result.get("OIL")
    if oil is None:
        return []
    if isinstance(oil, dict):
        # 비어 있는 응답({"OIL":{}})이나 단일 객체
        return [oil] if oil else []
    if isinstance(oil, list):
        return [o for o in oil if isinstance(o, dict)]
    return []


def parse_low_top(payload, area_code: str, area_name: str, fuel_key: str) -> list[dict]:
    """lowTop10.do 응답을 주유소 레코드 목록으로 바꾼다."""
    out = []
    for row in _oil_rows(payload):
        uid = clean(row.get("UNI_ID"), 20)
        if not uid:
            continue
        price = to_int(row.get("PRICE"))
        addr = clean(row.get("NEW_ADR")) or clean(row.get("VAN_ADR"))
        lot = clean(row.get("VAN_ADR"))
        x_raw, y_raw = row.get("GIS_X_COOR"), row.get("GIS_Y_COOR")
        try:
            x, y = float(x_raw), float(y_raw)
        except (TypeError, ValueError):
            x = y = 0.0
        lat = lon = None
        if x > 0 and y > 0:
            lat, lon = katec_to_wgs84(x, y)
        st = {
            "id": uid,
            "name": clean(row.get("OS_NM"), 60) or "이름 없는 주유소",
            "brand": brand_name(row.get("POLL_DIV_CD") or row.get("POLL_DIV_CO")),
            "addr": addr,
            "lot": lot_short(lot) if lot and lot != addr else "",
            "area": area_of(addr, area_name, lot),
            "area_code": area_code,
            "sgg": area_name,
            "x": round(x, 2) if x else None,
            "y": round(y, 2) if y else None,
            "lat": lat,
            "lon": lon,
            "oil1": 0,
            "oil3": 0,
            "oil_times": {},
        }
        if fuel_key in ("oil1", "oil3") and price > 0:
            st[fuel_key] = price
        out.append(st)
    return out


def parse_detail(payload) -> dict | None:
    """detailById.do 응답(주유소 1곳 상세)을 레코드로 바꾼다."""
    rows = _oil_rows(payload)
    if not rows:
        return None
    row = rows[0]
    uid = clean(row.get("UNI_ID"), 20)
    if not uid:
        return None
    addr = clean(row.get("NEW_ADR")) or clean(row.get("VAN_ADR"))
    lot = clean(row.get("VAN_ADR"))
    try:
        x, y = float(row.get("GIS_X_COOR") or 0), float(row.get("GIS_Y_COOR") or 0)
    except (TypeError, ValueError):
        x = y = 0.0
    lat = lon = None
    if x > 0 and y > 0:
        lat, lon = katec_to_wgs84(x, y)
    tags = []
    if str(row.get("CAR_WASH_YN", "")).upper() == "Y":
        tags.append("세차")
    if str(row.get("MAINT_YN", "")).upper() == "Y":
        tags.append("정비")
    if str(row.get("CVS_YN", "")).upper() == "Y":
        tags.append("편의점")
    if str(row.get("KPETRO_YN", "")).upper() == "Y":
        tags.append("품질인증")
    prices = {}
    times = {}
    oil_price = row.get("OIL_PRICE")
    if isinstance(oil_price, dict):
        oil_price = [oil_price]
    for p in oil_price or []:
        if not isinstance(p, dict):
            continue
        key = PRODUCT_NAMES.get(clean(p.get("PRODCD"), 8))
        if not key:
            continue
        pr = to_int(p.get("PRICE"))
        if pr > 0:
            prices[key] = pr
        dt = clean(p.get("TRADE_DT"), 8)
        tm = clean(p.get("TRADE_TM"), 6)
        if len(dt) == 8 and dt.isdigit():
            stamp = f"{dt[0:4]}.{dt[4:6]}.{dt[6:8]}"
            if len(tm) >= 4 and tm.isdigit():
                stamp += f" {tm[0:2]}:{tm[2:4]}"
            times[key] = stamp
    sigun = clean(row.get("SIGUNCD"), 8)
    sgg = next((n for c, n in AREAS if c == sigun), "")
    return {
        "id": uid,
        "name": clean(row.get("OS_NM"), 60) or "이름 없는 주유소",
        "brand": brand_name(row.get("POLL_DIV_CD") or row.get("POLL_DIV_CO")),
        "addr": addr,
        "lot": lot_short(lot) if lot and lot != addr else "",
        "area": area_of(addr, sgg, lot),
        "area_code": sigun if sgg else "",
        "sgg": sgg,
        "x": round(x, 2) if x else None,
        "y": round(y, 2) if y else None,
        "lat": lat,
        "lon": lon,
        "tel": clean(row.get("TEL"), 24),
        "oil1": prices.get("oil1", 0),
        "oil3": prices.get("oil3", 0),
        "oil_times": {k: v for k, v in times.items() if k in FUEL_NAMES},
        "tags": tags,
    }


def merge_station(old: dict, new: dict) -> dict:
    """같은 주유소의 유종별 레코드를 하나로 합친다. 값이 있는 쪽을 우선한다."""
    out = dict(old)
    for k, v in new.items():
        if k in ("oil1", "oil3"):
            if to_int(v) > 0:
                out[k] = to_int(v)
        elif k == "oil_times":
            merged = dict(old.get("oil_times") or {})
            for fk, fv in (v or {}).items():
                if fv:
                    merged[fk] = fv
            out["oil_times"] = merged
        elif k == "tags":
            merged_tags = list(old.get("tags") or [])
            for t in v or []:
                if t not in merged_tags:
                    merged_tags.append(t)
            out["tags"] = merged_tags
        elif v not in (None, "", 0, []):
            out[k] = v
    return out


def build_dataset(area_rows: dict, details: dict, updated_at: datetime, calls: int, errors: list[str]) -> dict:
    """area_rows: {area_code: [station,...]}, details: {id: station} → 캐시 JSON 구조."""
    by_id: dict[str, dict] = {}
    order: list[str] = []
    for code, name in AREAS:
        for st in area_rows.get(code, []):
            uid = st["id"]
            st = dict(st)
            st.setdefault("sgg", name)
            if uid in by_id:
                by_id[uid] = merge_station(by_id[uid], st)
            else:
                st.setdefault("tags", [])
                st.setdefault("tel", "")
                by_id[uid] = st
                order.append(uid)
    for uid, d in details.items():
        d = dict(d)
        if uid in by_id:
            merged = merge_station(by_id[uid], d)
            # detail 의 가격·시각이 가장 최신이므로 우선
            for k in ("oil1", "oil3"):
                if to_int(d.get(k)) > 0:
                    merged[k] = to_int(d[k])
            merged["oil_times"] = dict(merged.get("oil_times") or {})
            for fk, fv in (d.get("oil_times") or {}).items():
                if fv:
                    merged["oil_times"][fk] = fv
            merged["tel"] = d.get("tel") or merged.get("tel") or ""
            merged["tags"] = d.get("tags") if d.get("tags") is not None else merged.get("tags", [])
            merged["addr"] = d.get("addr") or merged.get("addr")
            merged["lot"] = d.get("lot") or merged.get("lot") or ""
            merged["area"] = d.get("area") or merged.get("area") or ""
            merged["sgg"] = d.get("sgg") or merged.get("sgg") or ""
            merged["area_code"] = d.get("area_code") or merged.get("area_code") or ""
            merged["lat"] = d.get("lat") or merged.get("lat")
            merged["lon"] = d.get("lon") or merged.get("lon")
            merged["x"] = d.get("x") or merged.get("x")
            merged["y"] = d.get("y") or merged.get("y")
            by_id[uid] = merged
        else:
            d.setdefault("tags", [])
            d.setdefault("tel", "")
            if not d.get("area_code"):
                d["area_code"] = by_id_area_code(d.get("sgg")) or ""
            by_id[uid] = d
            order.append(uid)

    stations = []
    for uid in order:
        st = by_id[uid]
        st["zeropay"] = uid in ZEROPAY_IDS
        # 없는 필드 정리
        st.pop("oil_times", None) if not st.get("oil_times") else None
        stations.append(st)

    # 시·군 순서 → 휘발유 가격 → 경유 가격 → 이름
    area_rank = {code: i for i, (code, _) in enumerate(AREAS)}
    stations.sort(key=lambda s: (
        area_rank.get(s.get("area_code", ""), 99),
        s.get("oil1") or 10 ** 6,
        s.get("oil3") or 10 ** 6,
        s.get("name", ""),
    ))

    counts = {}
    for code, name in AREAS:
        counts[name] = sum(1 for s in stations if s.get("area_code") == code)
    priced1 = sum(1 for s in stations if to_int(s.get("oil1")) > 0)
    priced3 = sum(1 for s in stations if to_int(s.get("oil3")) > 0)

    return {
        "schema": 1,
        "updated_at": updated_at.isoformat(timespec="seconds"),
        "updated_label": updated_at.strftime("%Y-%m-%d %H:%M"),
        "source": SOURCE,
        "source_url": SOURCE_URL,
        "notice": NOTICE,
        "province": "경남",
        "fuel_codes": {"oil1": "B027", "oil3": "D047"},
        "areas": [{"code": c, "name": n} for c, n in AREAS],
        "counts": {
            "areas": sum(1 for n in counts if counts[n] > 0),
            "stations": len(stations),
            "priced_oil1": priced1,
            "priced_oil3": priced3,
            "calls": calls,
        },
        "api_errors": errors,
        "stations": stations,
    }


def by_id_area_code(sgg: str) -> str:
    for code, name in AREAS:
        if name == sgg:
            return code
    return ""


class OpinetClient:
    def __init__(self, key: str, base: str = API_BASE, timeout: float = 20.0):
        self._key = key
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.calls = 0

    def get(self, path: str, params: dict) -> dict:
        q = dict(params)
        q["out"] = "json"
        q["certkey"] = self._key
        url = f"{self.base}/{path}?{urllib.parse.urlencode(q)}"
        last_err = None
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "pickle-gas-price-cache/1.0"})
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = resp.read().decode("utf-8", "replace")
                self.calls += 1
                try:
                    return json.loads(body)
                except json.JSONDecodeError as e:
                    raise RuntimeError(f"{path}: JSON 아님 ({e})") from None
            except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as e:
                last_err = e
                # 인증키가 URL 에 들어가므로 오류 문자열에 키가 섞이지 않게 가린다
                msg = str(e).replace(self._key, "[secret]")
                if attempt == 0 and not isinstance(e, RuntimeError):
                    time.sleep(1.5)
                    continue
                raise RuntimeError(f"{path}: {msg}") from None
        raise RuntimeError(f"{path}: {last_err}")

    def low_top(self, area_code: str, prodcd: str, cnt: int = 20) -> dict:
        return self.get("lowTop10.do", {"prodcd": prodcd, "area": area_code, "cnt": str(cnt)})

    def detail(self, station_id: str) -> dict:
        return self.get("detailById.do", {"id": station_id})


def fetch_all(client: OpinetClient, log=print) -> tuple[dict, list[str]]:
    area_rows: dict[str, list[dict]] = {}
    errors: list[str] = []
    for code, name in AREAS:
        rows_for_area: list[dict] = []
        for fuel_key, prodcd in PRODUCTS:
            try:
                payload = client.low_top(code, prodcd, 20)
                rows = parse_low_top(payload, code, name, fuel_key)
                if not rows:
                    errors.append(f"lowTop10 {name}({code}) {FUEL_NAMES[fuel_key]}: 결과 없음")
                log(f"  {name} {FUEL_NAMES[fuel_key]}: {len(rows)}곳")
            except RuntimeError as e:
                errors.append(str(e))
                log(f"  {name} {FUEL_NAMES[fuel_key]}: 실패")
                continue
            rows_for_area.extend(rows)
        area_rows[code] = rows_for_area

    details: dict[str, dict] = {}
    for sid in DETAIL_STATIONS:
        try:
            d = parse_detail(client.detail(sid))
            if d:
                details[sid] = d
                log(f"  상세 {sid}: {d['name']} (휘발유 {d['oil1'] or '-'}, 경유 {d['oil3'] or '-'})")
            else:
                errors.append(f"detailById {sid}: 결과 없음")
        except RuntimeError as e:
            errors.append(str(e))
            log(f"  상세 {sid}: 실패")
    return {"area_rows": area_rows, "details": details}, errors


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="오피넷 경남 유가 캐시 생성")
    parser.add_argument("--out", default=None, help="출력 JSON 경로 (기본: <repo>/data/gyeongnam-prices.json)")
    parser.add_argument("--api-base", default=API_BASE, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    key = os.environ.get("OPINET_API_KEY", "").strip()
    if not key:
        print("error: 환경변수 OPINET_API_KEY 가 비어 있습니다.", file=sys.stderr)
        return 2

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_path = args.out or os.path.join(root, "data", "gyeongnam-prices.json")

    client = OpinetClient(key, base=args.api_base)
    print("오피넷 경남 유가 캐시 수집 시작 (18개 시·군 × 2유종 + 상세 1곳)")
    started = time.time()
    try:
        fetched, errors = fetch_all(client)
    except Exception as e:  # noqa: BLE001
        print("error: " + str(e).replace(key, "[secret]"), file=sys.stderr)
        return 1

    if not fetched["area_rows"] or not any(fetched["area_rows"].values()):
        print("error: 수집된 주유소 데이터가 없습니다. 기존 파일을 유지합니다.", file=sys.stderr)
        for e in errors:
            print("  - " + e.replace(key, "[secret]"), file=sys.stderr)
        return 1

    now = datetime.now(KST).replace(microsecond=0)
    dataset = build_dataset(fetched["area_rows"], fetched["details"], now, client.calls, errors)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    tmp_path = out_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(dataset, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp_path, out_path)

    c = dataset["counts"]
    print(f"완료: {dataset['updated_label']} KST · 시·군 {c['areas']}곳 · 주유소 {c['stations']}곳 "
          f"(휘발유 {c['priced_oil1']}, 경유 {c['priced_oil3']}) · API 호출 {c['calls']}콜 · "
          f"{time.time() - started:.1f}초")
    print("저장:", out_path)
    if errors:
        print(f"주의: {len(errors)}건의 경고가 있습니다.", file=sys.stderr)
        for e in errors[:10]:
            print("  - " + e.replace(key, "[secret]"), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

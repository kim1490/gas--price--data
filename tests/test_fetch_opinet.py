#!/usr/bin/env python3
"""fetch_opinet.py 단위 테스트 (오피넷 API 호출 없음 — 실측 응답 fixture 사용).

    python3 -m unittest tests/test_fetch_opinet.py -v
"""
import importlib.util
import json
import math
import os
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(REPO))  # workspace
SCRIPT = os.path.join(REPO, "scripts", "fetch_opinet.py")
FIX = os.path.join(HERE, "fixtures")
CACHE = os.path.join(REPO, "data", "gyeongnam-prices.json")

spec = importlib.util.spec_from_file_location("fetch_opinet", SCRIPT)
fo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fo)


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f)


def hav_m(lat1, lon1, lat2, lon2):
    r = 6371008.8
    rad = math.pi / 180
    dlat = (lat2 - lat1) * rad
    dlon = (lon2 - lon1) * rad
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1 * rad) * math.cos(lat2 * rad) * math.sin(dlon / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, a)))


class KatecTest(unittest.TestCase):
    def test_katec_to_wgs84_known_points(self):
        # (오피넷 KATEC 좌표, 카카오맵 WGS84 좌표) — 함안군 실제 주유소
        cases = [
            ((436723.01668, 297638.70743), (35.277055, 128.401356)),  # 도항주유소
            ((435155.13098, 296744.60504), (35.269069, 128.384207)),  # 대천주유소
            ((438184.0, 297352.0), (35.274516, 128.417556)),          # 삼화주유소
        ]
        for (x, y), (lat, lon) in cases:
            la, lo = fo.katec_to_wgs84(x, y)
            self.assertLess(hav_m(la, lo, lat, lon), 20, (x, y, la, lo))

    def test_rounding_6_decimals(self):
        la, lo = fo.katec_to_wgs84(436723.01668, 297638.70743)
        self.assertEqual(round(la, 6), la)
        self.assertEqual(round(lo, 6), lo)


class ParseTest(unittest.TestCase):
    def test_parse_low_top_fixture(self):
        rows = fo.parse_low_top(fixture("lowTop10_0923_B027.json"), "0923", "함안군", "oil1")
        self.assertEqual(len(rows), 20)
        first = rows[0]
        self.assertEqual(first["id"], "A0027888")
        self.assertEqual(first["name"], "경남주유소")
        self.assertEqual(first["brand"], "SK에너지")
        self.assertEqual(first["oil1"], 1749)
        self.assertEqual(first["oil3"], 0)
        self.assertEqual(first["addr"], "경남 함안군 칠원면 경남대로 1612")
        self.assertEqual(first["lot"], "용정리 207-2")
        self.assertEqual(first["area"], "칠원면")
        self.assertEqual(first["sgg"], "함안군")
        self.assertEqual(first["area_code"], "0923")
        self.assertAlmostEqual(first["lat"], 35.284, places=3)
        self.assertAlmostEqual(first["lon"], 128.529, places=3)
        # 삼화주유소는 TOP20에 없다 (가격이 비싸서) → detailById 로 보강해야 하는 이유
        self.assertFalse(any("삼화" in r["name"] for r in rows))

    def test_parse_detail_fixture(self):
        d = fo.parse_detail(fixture("detail_A0028152.json"))
        self.assertIsNotNone(d)
        self.assertEqual(d["id"], "A0028152")
        self.assertEqual(d["name"], "삼화주유소")
        self.assertEqual(d["brand"], "GS칼텍스")
        self.assertEqual(d["tel"], "055-585-0090")
        self.assertEqual(d["addr"], "경남 함안군 가야읍 말산로 100")
        self.assertEqual(d["lot"], "검암리 1053")
        self.assertEqual(d["area"], "가야읍")
        self.assertEqual(d["area_code"], "0923")
        self.assertEqual(d["oil1"], 1885)
        self.assertEqual(d["oil3"], 1865)
        self.assertEqual(d["oil_times"]["oil1"], "2026.12.24 18:29")
        self.assertEqual(d["oil_times"]["oil3"], "2026.12.24 19:20")
        self.assertEqual(d["tags"], ["세차"])

    def test_parse_empty_and_bad(self):
        self.assertEqual(fo.parse_low_top({"RESULT": {"OIL": []}}, "0923", "함안군", "oil1"), [])
        self.assertEqual(fo.parse_low_top({"RESULT": {"OIL": {}}}, "0923", "함안군", "oil1"), [])
        self.assertEqual(fo.parse_low_top({}, "0923", "함안군", "oil1"), [])
        self.assertIsNone(fo.parse_detail({"RESULT": {"OIL": []}}))
        self.assertIsNone(fo.parse_detail(None))

    def test_parse_around_all_fixture(self):
        rows = fo._oil_rows(fixture("aroundAll_samhwa_B027.json"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["UNI_ID"], "A0028152")
        self.assertEqual(rows[0]["PRICE"], 1885)

    def test_area_code_fixture(self):
        rows = fo._oil_rows(fixture("areaCode_09_certkey.json"))
        self.assertEqual(len(rows), 18)
        names = [r["AREA_NM"] for r in rows]
        self.assertIn("함안군", names)
        self.assertIn("창원시", names)
        self.assertEqual(rows[9]["AREA_CD"], "0923")

    def test_area_of(self):
        self.assertEqual(fo.area_of("경남 함안군 가야읍 말산로 100", "함안군"), "가야읍")
        self.assertEqual(fo.area_of("경남 창원시 마산회원구 팔용로 96", "창원시"), "마산회원구")
        self.assertEqual(fo.area_of("경남 진주시 동진로 1", "진주시", "상대동 1-2"), "상대동")
        self.assertEqual(fo.lot_short("경남 함안군 가야읍 검암리 1053"), "검암리 1053")
        self.assertEqual(fo.area_of("", "함안군"), "")


class BuildTest(unittest.TestCase):
    def test_merge_two_fuels_and_detail(self):
        area_rows = {
            "0923": fo.parse_low_top(fixture("lowTop10_0923_B027.json"), "0923", "함안군", "oil1"),
        }
        # 같은 목록을 경유 유종으로 한 번 더 받았다고 가정 (같은 UNI_ID 병합 확인)
        base = area_rows["0923"]
        oil3_rows = []
        for r in base:
            c = dict(r)
            c["oil1"] = 0
            c["oil3"] = r["oil1"] - 10
            oil3_rows.append(c)
        area_rows["0923"] = base + oil3_rows
        details = {"A0028152": fo.parse_detail(fixture("detail_A0028152.json"))}
        now = datetime(2026, 12, 25, 8, 5, tzinfo=fo.KST)
        ds = fo.build_dataset(area_rows, details, now, calls=37, errors=[])

        self.assertEqual(len(ds["stations"]), 21)  # TOP20 + 상세 1곳
        self.assertEqual(ds["counts"]["stations"], 21)
        self.assertEqual(ds["counts"]["calls"], 37)
        self.assertEqual(ds["updated_label"], "2026-12-25 08:05")
        self.assertEqual(ds["updated_at"], "2026-12-25T08:05:00+09:00")
        self.assertEqual(ds["source"], "한국석유공사 오피넷")
        self.assertEqual(ds["source_url"], "https://www.opinet.co.kr")
        self.assertEqual(len(ds["areas"]), 18)

        by_id = {s["id"]: s for s in ds["stations"]}
        # 두 유종 목록 병합: oil1 은 원래 값, oil3 는 두 번째 목록 값
        k = by_id["A0027888"]
        self.assertEqual(k["oil1"], 1749)
        self.assertEqual(k["oil3"], 1739)
        # 삼화: 상세 보강 + 제로페이 + area_code
        s = by_id["A0028152"]
        self.assertEqual(s["name"], "삼화주유소")
        self.assertEqual(s["oil1"], 1885)
        self.assertEqual(s["oil3"], 1865)
        self.assertTrue(s["zeropay"])
        self.assertEqual(s["area_code"], "0923")
        self.assertEqual(s["sgg"], "함안군")
        self.assertIn("세차", s["tags"])
        # 다른 주유소는 zeropay False
        self.assertFalse(by_id["A0027888"]["zeropay"])
        # 정렬: 함안군 첫 주유소는 휘발유 최저 1749
        self.assertEqual(ds["stations"][0]["id"], "A0027888")

    def test_errors_recorded(self):
        now = datetime(2026, 12, 25, 8, 5, tzinfo=fo.KST)
        ds = fo.build_dataset({"0923": fo.parse_low_top(fixture("lowTop10_0923_B027.json"), "0923", "함안군", "oil1")},
                              {}, now, calls=1, errors=["lowTop10 함안군 경유: 실패"])
        self.assertEqual(ds["api_errors"], ["lowTop10 함안군 경유: 실패"])


class CacheFileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(CACHE, encoding="utf-8") as f:
            cls.data = json.load(f)
        cls.text = open(CACHE, encoding="utf-8").read()

    def test_structure(self):
        d = self.data
        self.assertEqual(d["schema"], 1)
        self.assertEqual(d["source"], "한국석유공사 오피넷")
        self.assertEqual(d["source_url"], "https://www.opinet.co.kr")
        self.assertEqual(d["province"], "경남")
        self.assertEqual(d["fuel_codes"], {"oil1": "B027", "oil3": "D047"})
        self.assertEqual(len(d["areas"]), 18)
        self.assertIn("비영리", d["notice"])
        # updated_at 은 KST ISO
        dt = datetime.fromisoformat(d["updated_at"])
        self.assertEqual(dt.utcoffset(), timedelta(hours=9))
        self.assertRegex(d["updated_label"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")

    def test_stations(self):
        d = self.data
        stations = d["stations"]
        self.assertEqual(len(stations), d["counts"]["stations"])
        self.assertGreaterEqual(len(stations), 300)
        ids = [s["id"] for s in stations]
        self.assertEqual(len(ids), len(set(ids)))
        codes = {a["code"] for a in d["areas"]}
        for s in stations:
            self.assertRegex(s["id"], r"^A\d{7}$")
            self.assertIn(s["area_code"], codes)
            self.assertTrue(s["name"])
            self.assertTrue(s["addr"].startswith(("경남", "경상남도")), s["addr"])
            # 경남 범위 좌표 (KATEC→WGS84 변환 정상)
            self.assertTrue(34.5 < s["lat"] < 36.2, (s["name"], s["lat"]))
            self.assertTrue(127.4 < s["lon"] < 129.5, (s["name"], s["lon"]))
            self.assertGreater(max(s["oil1"], s["oil3"]), 0)
        # 18개 시·군 모두 데이터가 있다
        for a in d["areas"]:
            self.assertTrue(any(s["area_code"] == a["code"] for s in stations), a["name"])

    def test_samhwa(self):
        sam = [s for s in self.data["stations"] if s["id"] == "A0028152"]
        self.assertEqual(len(sam), 1)
        s = sam[0]
        self.assertEqual(s["name"], "삼화주유소")
        self.assertTrue(s["zeropay"])
        self.assertEqual(s["addr"], "경남 함안군 가야읍 말산로 100")
        self.assertGreater(s["oil1"], 0)
        self.assertGreater(s["oil3"], 0)
        self.assertIn("oil1", s["oil_times"])

    def test_no_secret_or_key_in_cache(self):
        self.assertNotIn("certkey", self.text)
        self.assertNotIn("OPINET_API_KEY", self.text)
        key = os.environ.get("OPINET_API_KEY")
        if key:
            self.assertNotIn(key, self.text)


if __name__ == "__main__":
    unittest.main(verbosity=2)

# gas--price--data — 경남 주유소 유가 캐시

한국석유공사 **오피넷(Opinet) 무료 오픈 API**로 경남 18개 시·군의 최저가 주유소 목록을 모아 두는 공개 데이터 저장소입니다.
비영리 목적의 경남 지역 주유소 최저가 비교 앱(`주유소 최저가` / 패키지 `com.pickleapps.gaspricefinder`)이 이 파일을 읽습니다.

- **데이터 출처: 한국석유공사 오피넷** (https://www.opinet.co.kr)
- 비영리 정보 제공용이며, 표시 가격은 각 주유소가 오피넷에 고시한 가격으로 현장 가격과 다를 수 있습니다.
- 오피넷 API 인증키는 이 저장소 어디에도 들어 있지 않습니다. GitHub Actions Secret `OPINET_API_KEY` 로만 사용합니다.

## 파일

| 경로 | 설명 |
| --- | --- |
| `data/gyeongnam-prices.json` | 앱이 읽는 최신 캐시. 하루 3회 갱신 |
| `scripts/fetch_opinet.py` | 오피넷 API 호출 → 캐시 JSON 생성 (표준 라이브러리만 사용) |
| `.github/workflows/update-opinet.yml` | 06:00 / 12:00 / 18:00 KST 자동 갱신 + 수동 실행 |
| `tests/test_fetch_opinet.py` | 실측 응답 fixture 기반 오프라인 단위 테스트 |

앱의 기본 원격 캐시 URL:

```
https://raw.githubusercontent.com/kim1490/gas--price--data/main/data/gyeongnam-prices.json
```

## 데이터 구조 (`data/gyeongnam-prices.json`)

```json
{
  "schema": 1,
  "updated_at": "2026-12-25T08:05:49+09:00",
  "updated_label": "2026-12-25 08:05",
  "source": "한국석유공사 오피넷",
  "source_url": "https://www.opinet.co.kr",
  "notice": "비영리 경남 지역 주유소 최저가 비교용 정보입니다. ...",
  "province": "경남",
  "fuel_codes": { "oil1": "B027", "oil3": "D047" },
  "areas": [ { "code": "0902", "name": "창원시" } ],
  "counts": { "areas": 18, "stations": 404, "priced_oil1": 358, "priced_oil3": 358, "calls": 37 },
  "api_errors": [],
  "stations": [
    {
      "id": "A0028152", "name": "삼화주유소", "brand": "GS칼텍스",
      "addr": "경남 함안군 가야읍 말산로 100", "lot": "검암리 1053",
      "area": "가야읍", "area_code": "0923", "sgg": "함안군",
      "x": 438184.0, "y": 297352.0, "lat": 35.274425, "lon": 128.417465,
      "oil1": 1885, "oil3": 1865,
      "oil_times": { "oil1": "2026.12.24 18:29", "oil3": "2026.12.24 19:20" },
      "tel": "055-585-0090", "tags": ["세차"], "zeropay": true
    }
  ]
}
```

- `oil1` = 보통휘발유(B027), `oil3` = 자동차경유(D047), 단위 원/리터. 0이면 그 유종 가격 없음.
- `x`, `y` 는 오피넷 원본 KATEC 좌표, `lat`, `lon` 은 WGS84 로 변환한 좌표(약 ±10m 오차)입니다.
- `zeropay: true` 는 사용자가 제로페이 가맹을 확인한 함안 삼화주유소(A0028152) 한 곳뿐입니다. 오피넷 API에는 결제수단·셀프 여부 필드가 없습니다.
- `tags`(세차·정비·편의점·품질인증)와 `tel`, `oil_times` 는 `detailById.do` 로 상세를 받은 삼화주유소에만 있습니다.

## 사용하는 오피넷 API와 호출 수

| 엔드포인트 | 용도 | 1회 실행당 |
| --- | --- | --- |
| `lowTop10.do` (`area=시군코드`, `prodcd=B027/D047`, `cnt=20`) | 경남 18개 시·군 최저가 TOP 20 × 2유종 | 36콜 |
| `detailById.do` (`id=A0028152`) | 삼화주유소 주소·전화·가격 시각·부가시설·유종별 가격 | 1콜 |
| **합계** | | **37콜** |

하루 3회 자동 실행 = **약 111콜/일** (무료 한도 300콜/일, 여유 있음). 수동 실행(`workflow_dispatch`)마다 37콜이 추가됩니다.

참고: `areaCode.do` 로 확인한 경남(시도 코드 `09`) 시·군 코드입니다.
창원시 0902 · 진주시 0904 · 통영시 0906 · 사천시 0907 · 김해시 0908 · 밀양시 0909 · 거제시 0910 · 양산시 0911 ·
의령군 0922 · 함안군 0923 · 창녕군 0924 · 고성군 0932 · 남해군 0934 · 하동군 0935 · 산청군 0936 · 함양군 0937 · 거창군 0938 · 합천군 0939

## 로컬 실행

```bash
OPINET_API_KEY=... python3 scripts/fetch_opinet.py          # data/gyeongnam-prices.json 갱신 (37콜)
python3 -m unittest tests/test_fetch_opinet.py              # 오프라인 단위 테스트 (API 호출 없음)
```

## 처음 저장소를 만들 때 (관리자용)

```bash
gh repo create kim1490/gas--price--data --public --description "경남 지역 오피넷 유가 정보 캐시 (비영리, 출처: 한국석유공사 오피넷)"
git init -b main && git add . && git commit -m "init: Opinet Gyeongnam gas price cache"
git remote add origin https://github.com/kim1490/gas--price--data.git && git push -u origin main
# 금고의 키를 환경변수로 읽어 stdin 으로만 전달 (값은 출력/파일에 남기지 않는다)
printf '%s' "$OPINET_API_KEY" | gh secret set OPINET_API_KEY --repo kim1490/gas--price--data
gh workflow run update-opinet.yml --repo kim1490/gas--price--data
```

## 범위와 한계

- 무료 API 중 **지역별 최저가 TOP 20** 만 제공하므로, 시·군마다 가장 싼 20곳(유종별)과 삼화주유소 상세만 담깁니다. 군 단위(예: 함안군)는 사실상 전체에 가깝지만, 창원시처럼 주유소가 많은 도시는 전체 주유소 중 일부만 들어 있습니다.
- 가격은 오피넷이 주유소 신고를 받아 공개하는 값이며, 실제 주유기 가격·할인 전후 가격과 다를 수 있습니다.
- 이 저장소는 정보 제공용이며 상업적 판매·재배포를 목적으로 하지 않습니다.

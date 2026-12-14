"""건축물대장(국토교통부 건축HUB)에서 단지별 용적률·대지면적·세대수·용도지역 받기 → data/bldg.csv

- 대상: 25년 넘은 아파트 단지 + 정비구역(zones.csv) 단지 (재건축 사업성 판단에 필요한 곳)
- 주소 → 카카오 주소검색으로 법정동코드·본번·부번을 얻고 → 건축물대장 총괄표제부(없으면 표제부)·지역지구 조회
- GitHub Actions가 매일 실행: 새 단지를 먼저 받고, 남은 여유로 오래전에 확인한 단지부터 다시 확인해 최신으로 바꿉니다
  (하루 최대 PER_RUN곳: 지금 대상 약 2,300곳이라 매일 전부 갱신)
실행: python bldg.py            (필요: DATA_GO_KR_KEY, KAKAO_REST_KEY / 건축물대장 API 활용신청)
"""
import os
import time
import xml.etree.ElementTree as ET
from datetime import date

import pandas as pd
import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

import geo
import scoring

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
BLDG_PATH = os.path.join(DATA_DIR, "bldg.csv")
BASES = ["https://apis.data.go.kr/1613000/BldRgstHubService",   # 건축HUB 건축물대장정보 (2024~)
         "https://apis.data.go.kr/1613000/BldRgstService_v2"]   # 예전 주소 (혹시 몰라서 예비로)
COLS = ["주소", "법정동코드", "대지면적", "연면적", "용적률", "건폐율", "세대수", "동수", "용도지역", "사용승인일", "상태", "조회일"]
MIN_AGE = 25
TIME_BUDGET = 75 * 60   # 이 시간(초)이 지나면 받은 만큼 저장하고 끝 (Actions 단계 시간 제한 90분보다 짧게)
SAVE_EVERY = 100        # 100곳마다 중간 저장 (중간에 멈춰도 받은 만큼은 남도록)
PER_RUN = 2500          # 하루에 조회할 단지 수 (대상 약 2,300곳을 매일 전부 갱신. API마다 하루 1만 회 한도 안)
RETRY_DAYS = 30         # 주소를 못 찾았거나 대장이 없던 곳은 30일 뒤 다시 시도


class AuthError(RuntimeError):
    pass


def load_bldg():
    if os.path.exists(BLDG_PATH):
        return pd.read_csv(BLDG_PATH, dtype={"주소": str, "법정동코드": str, "용도지역": str, "사용승인일": str, "상태": str})
    return pd.DataFrame(columns=COLS)


def parcel_from_code(code):
    """저장해 둔 법정동코드(시군구5+법정동5+대지구분1+본번4+부번4) → 조회용 튜플 (카카오 호출 아끼기)"""
    c = str(code or "")
    return (c[:5], c[5:10], c[10], c[11:15], c[15:19]) if len(c) == 19 else None


def kakao_parcel(key, query):
    """'서울 마포구 성산동 446' → (시군구코드, 법정동코드, 대지구분, 본번, 부번) 또는 None"""
    r = requests.get(geo.URL_ADDR, params={"query": query, "size": 1},
                     headers={"Authorization": f"KakaoAK {key}"}, timeout=10)
    r.raise_for_status()
    docs = r.json().get("documents", [])
    a = (docs[0].get("address") or {}) if docs else {}
    if not a.get("b_code") or not a.get("main_address_no"):
        return None
    return (a["b_code"][:5], a["b_code"][5:], "1" if a.get("mountain_yn") == "Y" else "0",
            a["main_address_no"].zfill(4), (a.get("sub_address_no") or "0").zfill(4))


# 건축물대장 서버가 연결을 자주 끊어서(RemoteDisconnected) 연결이 끊기면 잠깐 쉬고 다시 시도
SESSION = requests.Session()
SESSION.mount("https://", HTTPAdapter(max_retries=Retry(
    total=4, connect=4, read=4, backoff_factor=1.5, status_forcelist=(500, 502, 503, 504),
    allowed_methods=("GET",), raise_on_status=False)))


def call(base, op, key, parcel):
    sg, bj, gb, bun, ji = parcel
    r = SESSION.get(f"{base}/{op}", params={"serviceKey": key, "sigunguCd": sg, "bjdongCd": bj, "platGbCd": gb,
                                            "bun": bun, "ji": ji, "numOfRows": 100, "pageNo": 1}, timeout=15)
    if r.status_code in (401, 403):
        raise AuthError(f"건축물대장 인증 오류 {r.status_code} (활용신청 승인 확인)")
    r.raise_for_status()
    try:
        root = ET.fromstring(r.text)
    except ET.ParseError:
        raise AuthError(f"건축물대장 응답을 읽을 수 없어요: {r.text[:120]}")
    code = root.findtext(".//resultCode") or root.findtext(".//returnReasonCode")
    if code not in (None, "00", "000"):
        msg = root.findtext(".//resultMsg") or root.findtext(".//returnAuthMsg") or ""
        raise AuthError(f"건축물대장 오류 {code}: {msg}")
    return [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def summarize_register(recap, title, jijigu):
    """총괄표제부(여러 동 단지 전체) 우선, 없으면 표제부 동들을 합쳐서 계산."""
    zone = ", ".join(sorted({j.get("jijiguCdNm", "") for j in jijigu if "지역" in j.get("jijiguCdNm", "")
                             and ("주거" in j.get("jijiguCdNm", "") or "상업" in j.get("jijiguCdNm", "")
                                  or "공업" in j.get("jijiguCdNm", ""))}))
    if recap:
        x = max(recap, key=lambda i: _f(i.get("totArea")))
        plat, tot = _f(x.get("platArea")), _f(x.get("totArea"))
        far = _f(x.get("vlRat")) or (_f(x.get("vlRatEstmTotArea")) / plat * 100 if plat else 0)
        return {"대지면적": plat, "연면적": tot, "용적률": round(far, 1), "건폐율": _f(x.get("bcRat")),
                "세대수": _f(x.get("hhldCnt")), "동수": _f(x.get("mainBldCnt")), "용도지역": zone,
                "사용승인일": x.get("useAprDay", ""), "상태": "총괄표제부"}
    if title:
        main = [t for t in title if "주택" in t.get("mainPurpsCdNm", "")] or title
        plat = max(_f(t.get("platArea")) for t in main)
        est = sum(_f(t.get("vlRatEstmTotArea")) for t in main)
        far = est / plat * 100 if plat and est else max(_f(t.get("vlRat")) for t in main)
        return {"대지면적": plat, "연면적": sum(_f(t.get("totArea")) for t in main), "용적률": round(far, 1),
                "건폐율": max(_f(t.get("bcRat")) for t in main), "세대수": sum(_f(t.get("hhldCnt")) for t in main),
                "동수": len(main), "용도지역": zone, "사용승인일": min(t.get("useAprDay", "") or "9" for t in main),
                "상태": "표제부"}
    return {"상태": "없음", "용도지역": zone}


def targets(trades):
    """건축물대장을 받을 단지: 25년 넘은 아파트 + 정비구역 단지."""
    t = trades[trades["종류"] == "아파트"].copy()
    t["연식"] = date.today().year - t["건축년도"]
    t = t.fillna({"지번": "", "이름": ""}).drop_duplicates(["구", "동", "지번"])
    pick = t["연식"] >= MIN_AGE
    zone_hit = pd.Series(False, index=t.index)
    for _, z in scoring.load_zones().iterrows():
        keys = [k for k in str(z["단지키워드"]).split("|") if k]
        if keys:
            hit = (t["구"] == z["구"]) & (t["동"] == z["동"]) & t["이름"].str.contains("|".join(keys))
            pick |= hit
            zone_hit |= hit
    t = t[pick & (t["지번"] != "")].copy()
    t["우선"] = (t["구"] == "마포구").astype(int) + zone_hit.astype(int) * 2  # 정비구역 단지 → 마포구 → 나머지 순
    t = t.assign(주소=[geo.addr_key(g, d, j) for g, d, j in zip(t["구"], t["동"], t["지번"])])
    return t.sort_values(["우선", "연식"], ascending=False)


def main():
    load_dotenv()
    key, kakao = os.getenv("DATA_GO_KR_KEY"), os.getenv("KAKAO_REST_KEY")
    if not key or not kakao:
        raise SystemExit("DATA_GO_KR_KEY, KAKAO_REST_KEY 가 필요합니다.")
    trades = pd.read_parquet(os.path.join(DATA_DIR, "trades.parquet"))
    known = load_bldg()
    tg = targets(trades)
    new_t = tg[~tg["주소"].isin(set(known["주소"]))]
    # 다시 확인할 곳: 오래전에 확인한 순서. 못 찾았던 곳은 RETRY_DAYS 지나야 다시
    k = known.copy()
    k["조회일"] = pd.to_datetime(k["조회일"], errors="coerce")
    ok = k["상태"].isin(["총괄표제부", "표제부"])
    due = ok | (k["조회일"].isna()) | (k["조회일"] < pd.Timestamp.today() - pd.Timedelta(days=RETRY_DAYS))
    old_t = tg.merge(k[due & k["주소"].isin(set(tg["주소"]))][["주소", "조회일"]], on="주소")
    old_t = old_t[old_t["조회일"].isna() | (old_t["조회일"] < pd.Timestamp(date.today()))]
    old_t = old_t.sort_values("조회일", na_position="first").drop(columns="조회일")
    todo = pd.concat([new_t, old_t]).head(PER_RUN)
    codes = dict(zip(known["주소"], known.get("법정동코드", pd.Series(dtype=str))))
    print(f"건축물대장: 새 단지 {min(len(new_t), PER_RUN)}곳 + 다시 확인 {len(todo) - min(len(new_t), PER_RUN)}곳 (저장된 곳 {len(known)})", flush=True)
    base, new, fails = None, [], 0
    started = time.time()
    for i, r in enumerate(todo.itertuples(), 1):
        try:
            parcel = parcel_from_code(codes.get(r.주소)) or kakao_parcel(kakao, r.주소)
            if parcel is None:
                new.append({"주소": r.주소, "상태": "주소 못 찾음", "조회일": date.today().isoformat()})
                continue
            if base:
                recap = call(base, "getBrRecapTitleInfo", key, parcel)
            else:  # 처음 한 번: 쓸 수 있는 주소 찾기
                for b in BASES:
                    try:
                        recap = call(b, "getBrRecapTitleInfo", key, parcel)
                        base = b
                        break
                    except (AuthError, requests.HTTPError) as e:
                        err = e
                else:
                    raise AuthError(f"건축물대장 API를 쓸 수 없어요: {err}")
            title = [] if recap else call(base, "getBrTitleInfo", key, parcel)
            jijigu = call(base, "getBrJijiguInfo", key, parcel)
            row = summarize_register(recap, title, jijigu)
        except AuthError as e:
            print(f"중단: {e}", flush=True)  # 승인 전이면 기록하지 않고 내일 다시
            break
        except requests.RequestException as e:
            # 서버 일시 오류(503 등)는 그 단지만 건너뛰고 계속. 연속 30번이면 오늘은 그만 (내일 다시)
            fails += 1
            print(f"{r.주소}: 일시 오류, 건너뜀 ({str(e)[:80]})", flush=True)
            if fails >= 30:
                print("일시 오류가 계속돼서 오늘은 여기까지 저장합니다", flush=True)
                break
            continue
        fails = 0
        new.append({"주소": r.주소, "법정동코드": "".join(parcel), **row, "조회일": date.today().isoformat()})
        if len(new) % SAVE_EVERY == 0:
            print(f"{i}/{len(todo)}", flush=True)
            save(known, new)
        if time.time() - started > TIME_BUDGET:
            print("시간 제한이 가까워서 오늘은 여기까지 (내일 이어서)", flush=True)
            break
        time.sleep(0.3)  # 서버 부담을 줄여 연결 끊김 줄이기
    save(known, new)


def save(known, new):
    """같은 주소는 오늘 받은 것으로 바꿔서 저장 (매일 갱신)"""
    if not new:
        return
    out = (pd.concat([known, pd.DataFrame(new)], ignore_index=True).reindex(columns=COLS)
             .drop_duplicates("주소", keep="last"))
    out.to_csv(BLDG_PATH, index=False)
    print(f"저장: 오늘 확인 {len(new)}곳, 전체 {len(out)}곳", flush=True)

if __name__ == "__main__":
    main()

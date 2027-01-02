"""건축물대장(국토교통부 건축HUB)에서 단지별 용적률·대지면적·세대수·용도지역 받기 → data/bldg.csv

- 대상: 25년 넘은 아파트 단지 + 정비구역(zones.csv) 단지 (재건축 사업성 판단에 필요한 곳)
- 법정동코드: 실거래가 API(sggCd·umdCd)로 구마다 한 번 받아 data/bjdong.csv 에 저장 (카카오는 못 찾은 동에만 예비로)
- 본번·부번은 지번("718-18")에서 바로 → 건축물대장 총괄표제부(없으면 표제부)·지역지구 조회
- GitHub Actions가 매일 실행: 새 단지를 먼저 받고, 남은 시간에 REFRESH_DAYS 지난 단지를 다시 확인
- 여러 곳을 동시에(WORKERS) 조회하고, SAVE_EVERY곳마다 중간 저장 + 시간(BLDG_MINUTES) 되면 스스로 멈춰서
  Actions 시간초과로 받은 것을 잃지 않게 합니다
실행: python bldg.py            (필요: DATA_GO_KR_KEY, KAKAO_REST_KEY / 건축물대장 API 활용신청)
"""
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date

import pandas as pd
import requests
from dotenv import load_dotenv

import collect
import geo
import scoring

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
BLDG_PATH = os.path.join(DATA_DIR, "bldg.csv")
BJDONG_PATH = os.path.join(DATA_DIR, "bjdong.csv")
LOG_PATH = os.path.join(DATA_DIR, "bldg_log.csv")   # 매일 실행 결과 기록 (몇 곳 받았는지, 멈춘 이유)
BASE = "https://apis.data.go.kr/1613000/BldRgstHubService"   # 건축HUB 건축물대장정보 (예전 BldRgstService_v2 는 400 오류라 안 씀)
COLS = ["주소", "법정동코드", "대지면적", "연면적", "용적률", "건폐율", "세대수", "동수", "용도지역", "사용승인일", "상태", "조회일"]
MIN_AGE = 25
PER_RUN = 2500          # 하루에 조회할 단지 수 상한 (API마다 하루 1만 회 한도 안)
REFRESH_DAYS = 30       # 받은 곳은 30일마다 다시 확인 (건축물대장은 자주 안 바뀜)
RETRY_DAYS = 30         # 주소를 못 찾았거나 대장이 없던 곳은 30일 뒤 다시 시도
WORKERS = 3             # 동시에 조회할 곳 수 (4곳은 서버가 연결을 자주 끊음)
SAVE_EVERY = 50         # 이만큼 받을 때마다 중간 저장
MINUTES = float(os.getenv("BLDG_MINUTES", "80"))  # 이 시간이 지나면 저장하고 멈춤 (Actions 시간초과 전에)


class AuthError(RuntimeError):
    pass


class TempError(requests.RequestException):
    """빈 응답 등 잠깐의 서버 문제 (그 단지만 건너뜀)"""


def load_bldg():
    if os.path.exists(BLDG_PATH):
        return pd.read_csv(BLDG_PATH, dtype={"주소": str, "법정동코드": str, "용도지역": str, "사용승인일": str, "상태": str})
    return pd.DataFrame(columns=COLS)


def parcel_from_code(code):
    """저장해 둔 법정동코드(시군구5+법정동5+대지구분1+본번4+부번4) → 조회용 튜플 (카카오 호출 아끼기)"""
    c = str(code or "")
    return (c[:5], c[5:10], c[10], c[11:15], c[15:19]) if len(c) == 19 else None


def load_bjdong():
    if os.path.exists(BJDONG_PATH):
        d = pd.read_csv(BJDONG_PATH, dtype=str)
        return {(g, n): c for g, n, c in zip(d["구"], d["동"], d["법정동코드"])}
    return {}


def build_bjdong(key, need, known):
    """필요한 (구, 동)의 10자리 법정동코드를 실거래가 API 응답(sggCd+umdCd)에서 모읍니다."""
    codes = dict(known)
    for gu in sorted({g for g, d in need if (g, d) not in codes}):
        want = {d for g, d in need if g == gu}
        for ymd in collect.recent_months(12):
            if want <= {d for g, d in codes if g == gu}:
                break
            try:
                rows = collect.fetch("아파트", collect.GU[gu], ymd, key)
            except Exception as e:
                print(f"법정동코드 {gu} {ymd}: {str(e)[:80]}", flush=True)
                continue
            for x in rows:
                sg, um, nm = (x.get("sggCd") or "").strip(), (x.get("umdCd") or "").strip(), (x.get("umdNm") or "").strip()
                if len(sg) == 5 and len(um) == 5 and nm:
                    codes[(gu, nm)] = sg + um
    if len(codes) > len(known):
        pd.DataFrame([{"구": g, "동": d, "법정동코드": c} for (g, d), c in sorted(codes.items())]).to_csv(BJDONG_PATH, index=False)
    return codes


def parcel_from_jibun(code10, jibun):
    """10자리 법정동코드 + '718-18' / '산12' → 조회용 튜플"""
    m = re.fullmatch(r"(산\s*)?(\d+)(?:-(\d+))?", str(jibun or "").strip())
    if not code10 or len(code10) != 10 or not m:
        return None
    return (code10[:5], code10[5:], "1" if m.group(1) else "0", m.group(2).zfill(4), (m.group(3) or "0").zfill(4))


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


def call(base, op, key, parcel):
    sg, bj, gb, bun, ji = parcel
    for attempt in range(4):  # 공공데이터포털이 연결을 끊거나 503 등을 내면 조금 쉬었다 다시
        try:
            r = requests.get(f"{base}/{op}", params={"serviceKey": key, "sigunguCd": sg, "bjdongCd": bj, "platGbCd": gb,
                                                     "bun": bun, "ji": ji, "numOfRows": 100, "pageNo": 1}, timeout=(5, 20))
        except (requests.ConnectionError, requests.Timeout):
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code < 500 or attempt == 3:
            break
        time.sleep(3 * (attempt + 1))
    if r.status_code in (401, 403):
        raise AuthError(f"건축물대장 인증 오류 {r.status_code} (활용신청 승인 확인)")
    r.raise_for_status()
    text = r.text.strip()
    if not text:
        raise TempError("빈 응답")
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        if "SERVICE_KEY" in text or "SERVICE KEY" in text:
            raise AuthError(f"건축물대장 인증 오류: {text[:120]}")
        raise TempError(f"응답을 읽을 수 없음: {text[:80]}")
    code = root.findtext(".//resultCode") or root.findtext(".//returnReasonCode")
    if code not in (None, "00", "000"):
        msg = root.findtext(".//resultMsg") or root.findtext(".//returnAuthMsg") or ""
        if code in ("01", "02", "03", "04", "05", "1", "2", "3", "4", "5"):  # 서버 쪽 일시 오류
            raise TempError(f"건축물대장 오류 {code}: {msg}")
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
    for _, z in scoring.load_zones().iterrows():
        keys = [k for k in str(z["단지키워드"]).split("|") if k]
        if keys:
            pick |= (t["구"] == z["구"]) & (t["동"] == z["동"]) & t["이름"].str.contains("|".join(keys))
    t = t[pick & (t["지번"] != "")]
    t = t.assign(주소=[geo.addr_key(g, d, j) for g, d, j in zip(t["구"], t["동"], t["지번"])])
    return t.sort_values("연식", ascending=False)


def fetch_one(base, key, parcel):
    recap = call(base, "getBrRecapTitleInfo", key, parcel)
    title = [] if recap else call(base, "getBrTitleInfo", key, parcel)
    jijigu = call(base, "getBrJijiguInfo", key, parcel)
    row = summarize_register(recap, title, jijigu)
    if recap and not row.get("용적률"):
        # 큰 단지는 총괄표제부에 대지면적·용적률이 비어 있는 경우가 많아서 동별 표제부로 다시 계산
        alt = summarize_register([], call(base, "getBrTitleInfo", key, parcel), jijigu)
        for k in ("대지면적", "용적률", "건폐율", "사용승인일"):
            if alt.get(k) and not row.get(k):
                row[k] = alt[k]
        if not row.get("세대수") and alt.get("세대수"):
            row["세대수"] = alt["세대수"]
    return row


def save(known, new):
    """같은 주소는 새로 받은 것으로 바꿔서 저장"""
    out = (pd.concat([known, pd.DataFrame(new)], ignore_index=True).reindex(columns=COLS)
             .drop_duplicates("주소", keep="last"))
    out.to_csv(BLDG_PATH, index=False)
    return len(out)


def write_log(info):
    """실행 결과 한 줄을 data/bldg_log.csv 에 쌓기 (한국 시간)"""
    row = {"실행시각": (pd.Timestamp.utcnow() + pd.Timedelta(hours=9)).strftime("%Y-%m-%d %H:%M"),
           "대상": info.get("대상", 0), "코드준비": info.get("코드준비", 0), "받음": info.get("받음", 0),
           "일시오류": info.get("일시오류", 0), "저장된곳": info.get("저장된곳", 0), "걸린분": info.get("걸린분", 0),
           "결과": info.get("결과", "")}
    old = pd.read_csv(LOG_PATH) if os.path.exists(LOG_PATH) else pd.DataFrame()
    pd.concat([old, pd.DataFrame([row])], ignore_index=True).tail(365).to_csv(LOG_PATH, index=False)
    print("기록:", row, flush=True)


def main():
    info = {"결과": "정상"}
    start = time.time()
    try:
        run(info, start)
    except BaseException as e:
        info["결과"] = f"오류로 멈춤: {str(e)[:150]}"
        raise
    finally:
        info["걸린분"] = round((time.time() - start) / 60, 1)
        if "저장된곳" not in info:
            info["저장된곳"] = len(load_bldg())
        write_log(info)


def run(info, start):
    load_dotenv()
    key, kakao = os.getenv("DATA_GO_KR_KEY"), os.getenv("KAKAO_REST_KEY")
    if not key:
        raise SystemExit("DATA_GO_KR_KEY 가 필요합니다.")
    trades = pd.read_parquet(os.path.join(DATA_DIR, "trades.parquet"))
    known = load_bldg()
    tg = targets(trades)
    new_t = tg[~tg["주소"].isin(set(known["주소"]))]
    # 다시 확인할 곳: REFRESH_DAYS(받은 곳)/RETRY_DAYS(못 찾은 곳) 지난 곳, 오래된 순서
    k = known.copy()
    k["조회일"] = pd.to_datetime(k["조회일"], errors="coerce")
    ok = k["상태"].isin(["총괄표제부", "표제부"])
    today = pd.Timestamp(date.today())
    due = k["조회일"].isna() | (k["조회일"] <= today - pd.to_timedelta(ok.map({True: REFRESH_DAYS, False: RETRY_DAYS}), unit="D"))
    # 표제부로 다시 계산하는 기능(2026-12-21) 전에 받은 곳 중 용적률이 빈 곳은 바로 다시
    due |= ok & (pd.to_numeric(k["용적률"], errors="coerce").fillna(0) <= 0) & (k["조회일"] < pd.Timestamp("2026-12-22"))
    old_t = tg.merge(k[due & k["주소"].isin(set(tg["주소"]))][["주소", "조회일"]], on="주소")
    old_t = old_t.sort_values("조회일", na_position="first").drop(columns="조회일")
    todo = pd.concat([new_t, old_t]).head(PER_RUN)
    info["대상"] = len(todo)
    print(f"건축물대장: 새 단지 {min(len(new_t), PER_RUN)}곳 + 다시 확인 {len(todo) - min(len(new_t), PER_RUN)}곳 (저장된 곳 {len(known)})", flush=True)
    if todo.empty:
        return

    # 주소 → 조회 코드 (저장된 코드 → 법정동코드표+지번 → 카카오 순)
    saved = dict(zip(known["주소"], known.get("법정동코드", pd.Series(dtype=str))))
    bj = build_bjdong(key, set(zip(todo["구"], todo["동"])), load_bjdong())
    jobs, missing = [], 0
    for r in todo.itertuples():
        parcel = parcel_from_code(saved.get(r.주소)) or parcel_from_jibun(bj.get((r.구, r.동)), r.지번)
        if parcel is None and kakao:
            try:
                parcel = kakao_parcel(kakao, r.주소)
            except requests.RequestException:
                kakao = None  # 카카오가 안 되면 오늘은 더 묻지 않음
                print("카카오 주소검색 접속 실패: 오늘은 카카오 없이 진행", flush=True)
        if parcel is None:
            missing += 1
            continue
        jobs.append((r.주소, parcel))
    info["코드준비"] = len(jobs)
    print(f"조회 코드 준비: {len(jobs)}곳 (코드 못 찾음 {missing}곳은 다음에)", flush=True)
    if not jobs:
        return

    base = BASE
    new, lock = [], threading.Lock()
    stop = threading.Event()
    stats = {"fail": 0, "streak": 0, "done": 0}

    def work(addr, parcel):
        if stop.is_set():
            return
        if (time.time() - start) / 60 > MINUTES:
            stop.set()
            return
        try:
            row = fetch_one(base, key, parcel)
        except AuthError as e:
            print(f"중단: {e}", flush=True)
            info["결과"] = f"중단: {str(e)[:150]}"
            stop.set()
            return
        except requests.RequestException as e:
            with lock:
                stats["fail"] += 1
                stats["streak"] += 1
                if stats["streak"] >= 40:
                    print("일시 오류가 계속돼서 오늘은 여기까지 저장합니다", flush=True)
                    info["결과"] = "일시 오류가 40번 연속이라 멈춤"
                    stop.set()
            print(f"{addr}: 일시 오류, 건너뜀 ({str(e)[:80]})", flush=True)
            return
        with lock:
            stats["streak"] = 0
            stats["done"] += 1
            new.append({"주소": addr, "법정동코드": "".join(parcel), **row, "조회일": date.today().isoformat()})
            if stats["done"] % SAVE_EVERY == 0:
                n = save(known, new)
                print(f"{stats['done']}/{len(jobs)} 중간 저장 (전체 {n}곳, {(time.time() - start) / 60:.0f}분)", flush=True)

    with ThreadPoolExecutor(WORKERS) as ex:
        for f in as_completed([ex.submit(work, a, p) for a, p in jobs]):
            f.result()
    if stop.is_set() and (time.time() - start) / 60 > MINUTES:
        print(f"{MINUTES:.0f}분이 지나서 오늘은 여기까지 (남은 곳은 내일 이어서)", flush=True)
        info["결과"] = f"{MINUTES:.0f}분 시간 제한으로 멈춤 (남은 곳은 내일)"
    info["받음"], info["일시오류"] = len(new), stats["fail"]
    if new:
        n = save(known, new)
        info["저장된곳"] = n
        print(f"저장: 오늘 확인 {len(new)}곳 (일시 오류 {stats['fail']}곳), 전체 {n}곳", flush=True)


if __name__ == "__main__":
    main()

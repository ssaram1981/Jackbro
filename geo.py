"""위치(위도·경도) 찾기. 카카오 로컬 API 사용.

- data/regions.csv : 구·동 중심 좌표 (지도에서 서울/구 단계 말풍선 위치)
- data/geo.csv     : 단지 좌표 (주소 기준)
GitHub Actions가 매일 새 단지만 찾아서 추가합니다. 실행: python geo.py
"""
import os
import time

import pandas as pd
import requests
from dotenv import load_dotenv

URL_ADDR = "https://dapi.kakao.com/v2/local/search/address.json"
URL_KEYWORD = "https://dapi.kakao.com/v2/local/search/keyword.json"
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
GEO_PATH = os.path.join(DATA_DIR, "geo.csv")
REGION_PATH = os.path.join(DATA_DIR, "regions.csv")


def addr_key(gu, dong, jibun):
    return f"서울 {gu} {dong} {jibun}".strip()


def _search(key, url, query):
    r = requests.get(url, params={"query": query, "size": 1},
                     headers={"Authorization": f"KakaoAK {key}"}, timeout=10)
    if r.status_code in (401, 403):
        raise RuntimeError(f"카카오 인증 오류({r.status_code}): REST API 키와 '카카오맵 사용 설정'을 확인하세요.")
    if r.status_code == 400 and "-10" in r.text:
        raise RuntimeError("카카오 무료 사용량을 다 썼어요. 내일 다시 시도됩니다.")
    r.raise_for_status()
    docs = r.json().get("documents", [])
    return (float(docs[0]["y"]), float(docs[0]["x"])) if docs else None


def _read(path, cols):
    return pd.read_csv(path) if os.path.exists(path) else pd.DataFrame(columns=cols)


def load_geo():
    return _read(GEO_PATH, ["주소", "위도", "경도"])


def load_regions():
    return _read(REGION_PATH, ["구", "동", "위도", "경도"])


def locate_places(key, places, known, limit=None, log=print):
    """places: 구, 동, 지번, 이름. known 에 없는 주소만 찾아서 새 행 목록을 돌려줍니다."""
    places = places.fillna("").astype(str).drop_duplicates(["구", "동", "지번"])
    places = places.assign(주소=[addr_key(g, d, j) for g, d, j in zip(places["구"], places["동"], places["지번"])])
    todo = places[~places["주소"].isin(set(known["주소"]))]
    if limit:
        todo = todo.head(limit)
    new = []
    for i, r in enumerate(todo.itertuples(), 1):
        pos = _search(key, URL_ADDR, r.주소) if r.지번 else None
        if pos is None and r.이름:
            pos = _search(key, URL_KEYWORD, f"서울 {r.구} {r.동} {r.이름}")
        # 못 찾은 곳도 빈 좌표로 기록해서 다음에 다시 묻지 않습니다
        new.append({"주소": r.주소, "위도": pos[0] if pos else None, "경도": pos[1] if pos else None})
        if i % 200 == 0:
            log(f"단지 위치 {i}/{len(todo)}")
        time.sleep(0.03)
    return pd.DataFrame(new, columns=["주소", "위도", "경도"])


def build_regions(key, trades, log=print):
    known = load_regions()
    have = set(zip(known["구"].astype(str), known["동"].fillna("").astype(str)))
    need = {(g, "") for g in trades["구"].unique()} | set(zip(trades["구"], trades["동"]))
    new = []
    for g, d in sorted(need - have):
        pos = _search(key, URL_ADDR, f"서울 {g} {d}".strip())
        if pos:
            new.append({"구": g, "동": d, "위도": pos[0], "경도": pos[1]})
    log(f"지역 좌표 새로 {len(new)}곳")
    out = pd.concat([known, pd.DataFrame(new)], ignore_index=True)
    out.to_csv(REGION_PATH, index=False)


def main():
    load_dotenv()
    key = os.getenv("KAKAO_REST_KEY")
    if not key:
        raise SystemExit("KAKAO_REST_KEY 가 없습니다.")
    trades = pd.read_parquet(os.path.join(DATA_DIR, "trades.parquet"))
    build_regions(key, trades)
    # 아파트는 미리 모두 찾아 둡니다 (빌라·단독은 앱에서 동을 고를 때 찾음)
    apts = trades[trades["종류"] == "아파트"][["구", "동", "지번", "이름"]]
    known = load_geo()
    total = 0
    while True:  # 500곳씩 찾고 바로 저장 (중간에 멈춰도 남도록)
        new = locate_places(key, apts, known, limit=500)
        if new.empty:
            break
        known = pd.concat([known, new], ignore_index=True)
        known.to_csv(GEO_PATH, index=False)
        total += len(new)
        print(f"단지 좌표 새로 {total}곳 (전체 {len(known)})", flush=True)


if __name__ == "__main__":
    main()

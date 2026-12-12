"""단지 주소를 지도 좌표(위도, 경도)로 바꿉니다. 카카오 로컬 API 사용.

찾은 좌표는 data/trades.db 의 geo 표에 저장해 두고 다시 묻지 않습니다.
"""
import sqlite3
import time

import pandas as pd
import requests

URL_ADDR = "https://dapi.kakao.com/v2/local/search/address.json"
URL_KEYWORD = "https://dapi.kakao.com/v2/local/search/keyword.json"
SIDO_GU = "서울 마포구"


def _addr_key(dong, jibun):
    return f"{SIDO_GU} {dong} {jibun}".strip()


def load(db_path):
    try:
        with sqlite3.connect(db_path) as con:
            return pd.read_sql("select * from geo", con)
    except Exception:
        return pd.DataFrame(columns=["주소", "위도", "경도"])


def _search(key, url, query):
    r = requests.get(url, params={"query": query, "size": 1},
                     headers={"Authorization": f"KakaoAK {key}"}, timeout=10)
    if r.status_code in (401, 403):
        raise RuntimeError(f"카카오 인증 오류({r.status_code}): REST API 키와 '카카오맵 사용 설정'을 확인하세요.")
    r.raise_for_status()
    docs = r.json().get("documents", [])
    return (float(docs[0]["y"]), float(docs[0]["x"])) if docs else None


def locate(key, places, db_path, log=print):
    """places: 동, 지번, 이름 칸이 있는 표. 아직 좌표가 없는 곳만 찾아서 저장합니다."""
    known = load(db_path)
    done = set(known["주소"])
    todo = places.drop_duplicates(["동", "지번"])
    todo = todo[~todo.apply(lambda r: _addr_key(r["동"], r["지번"]) in done, axis=1)]
    new = []
    for i, (_, r) in enumerate(todo.iterrows(), 1):
        addr = _addr_key(r["동"], r["지번"])
        pos = _search(key, URL_ADDR, addr) if r["지번"] else None
        if pos is None and r.get("이름"):
            pos = _search(key, URL_KEYWORD, f"{SIDO_GU} {r['동']} {r['이름']}")
        if pos:
            new.append({"주소": addr, "위도": pos[0], "경도": pos[1]})
        if i % 20 == 0:
            log(f"위치 찾는 중... {i}/{len(todo)}")
        time.sleep(0.05)
    if new:
        with sqlite3.connect(db_path) as con:
            pd.DataFrame(new).to_sql("geo", con, if_exists="append", index=False)
    return len(new), len(todo)


def attach(df, geo_df):
    """단지 표(동, 지번)에 위도·경도를 붙입니다."""
    df = df.copy()
    df["주소"] = [_addr_key(d, j) for d, j in zip(df["동"], df["지번"])]
    return df.merge(geo_df.drop_duplicates("주소"), on="주소", how="left")

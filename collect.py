"""1단계: 마포구 매매 실거래가를 공공데이터포털에서 받아 data/trades.db 에 저장합니다.

실행: python collect.py            (최근 24개월)
      python collect.py --months 6 (최근 6개월만)
"""
import argparse
import os
import sqlite3
import time
import xml.etree.ElementTree as ET
from datetime import date

import pandas as pd
import requests
from dotenv import load_dotenv

LAWD_CD = "11440"  # 서울 마포구 법정동코드 앞 5자리
BASE = "https://apis.data.go.kr/1613000"
# 매물 종류별 API (모두 공공데이터포털에서 활용신청 필요)
APIS = {
    "아파트": "RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev",
    "연립다세대": "RTMSDataSvcRHTrade/getRTMSDataSvcRHTrade",
    "단독다가구": "RTMSDataSvcSHTrade/getRTMSDataSvcSHTrade",
}
DB_PATH = os.path.join(os.path.dirname(__file__), "data", "trades.db")


def recent_months(n):
    """오늘 기준 최근 n개월을 'YYYYMM' 문자열 목록으로 돌려줍니다."""
    y, m = date.today().year, date.today().month
    out = []
    for _ in range(n):
        out.append(f"{y}{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


def parse_items(xml_text):
    """API 응답(XML)에서 거래 목록을 꺼냅니다. 오류 응답이면 예외를 냅니다."""
    root = ET.fromstring(xml_text)
    code = root.findtext(".//resultCode")
    if code not in (None, "00", "000"):
        raise RuntimeError(f"API 오류 {code}: {root.findtext('.//resultMsg')}")
    rows = [{c.tag: (c.text or "").strip() for c in item} for item in root.iter("item")]
    total = int(root.findtext(".//totalCount") or 0)
    return rows, total


def fetch(kind, ymd, key):
    rows, page = [], 1
    while True:
        r = requests.get(
            f"{BASE}/{APIS[kind]}",
            params={"serviceKey": key, "LAWD_CD": LAWD_CD, "DEAL_YMD": ymd,
                    "pageNo": page, "numOfRows": 1000},
            timeout=30,
        )
        r.raise_for_status()
        items, total = parse_items(r.text)
        rows += items
        if len(rows) >= total or not items:
            return rows
        page += 1


def tidy(df, kind):
    """원본 칸 이름을 알아보기 쉬운 이름으로 정리하고 숫자로 바꿉니다."""
    def col(*names):
        for n in names:
            if n in df.columns:
                return df[n]
        return pd.Series([None] * len(df), index=df.index)

    out = pd.DataFrame({
        "종류": kind,
        "동": col("umdNm", "법정동"),
        "지번": col("jibun", "지번"),
        "이름": col("aptNm", "mhouseNm", "아파트", "연립다세대"),
        "거래금액_만원": pd.to_numeric(col("dealAmount", "거래금액").astype(str).str.replace(",", ""), errors="coerce"),
        "전용면적": pd.to_numeric(col("excluUseAr", "전용면적"), errors="coerce"),
        "대지면적": pd.to_numeric(col("plottageAr", "landAr", "대지권면적", "대지면적"), errors="coerce"),
        "층": col("floor", "층"),
        "건축년도": pd.to_numeric(col("buildYear", "건축년도"), errors="coerce"),
        "계약일": pd.to_datetime(
            col("dealYear", "년").astype(str) + "-" + col("dealMonth", "월").astype(str) + "-" + col("dealDay", "일").astype(str),
            errors="coerce"),
        "해제여부": col("cdealType", "해제여부"),
    })
    return out


def collect_all(key, months=24, log=print):
    """모든 매물 종류 x 최근 months개월을 받아 하나의 표로 돌려줍니다."""
    frames = []
    for kind in APIS:
        for ymd in recent_months(months):
            try:
                rows = fetch(kind, ymd, key)
            except Exception as e:  # 한 달 실패해도 나머지는 계속
                log(f"[{kind} {ymd}] 실패: {e}")
                continue
            log(f"[{kind} {ymd}] {len(rows)}건")
            if rows:
                frames.append(tidy(pd.DataFrame(rows), kind))
            time.sleep(0.2)  # 서버에 부담 주지 않도록 잠깐 쉽니다
    if not frames:
        raise RuntimeError("받은 데이터가 없습니다. 인증키와 활용신청 승인 여부를 확인하세요.")
    df = pd.concat(frames, ignore_index=True)
    return df[df["해제여부"].fillna("").str.strip().isin(["", "None"])]  # 취소된 거래 제외


def save(df):
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with sqlite3.connect(DB_PATH) as con:
        df.to_sql("trades", con, if_exists="replace", index=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--months", type=int, default=24)
    args = ap.parse_args()

    load_dotenv()
    key = os.getenv("DATA_GO_KR_KEY")
    if not key or "여기에" in key:
        raise SystemExit(".env 파일에 DATA_GO_KR_KEY 를 먼저 넣어주세요 (README 참고).")
    df = collect_all(key, args.months)
    save(df)
    print(f"완료: {len(df)}건을 {DB_PATH} 에 저장했습니다.")


if __name__ == "__main__":
    main()

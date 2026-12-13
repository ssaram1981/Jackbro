"""서울 25개 구 매매 실거래가를 공공데이터포털에서 받아 data/trades.parquet 에 저장합니다.

GitHub Actions가 매일 자동으로 실행합니다 (.github/workflows/update-data.yml).
직접 실행: python collect.py                 (구·종류별로 처음엔 24개월, 이후엔 최근 3개월만 새로 받음)
          python collect.py --gu 마포구 --months 3
"""
import argparse
import os
import time
import xml.etree.ElementTree as ET
from datetime import date

import pandas as pd
import requests
from dotenv import load_dotenv

GU = {
    "종로구": "11110", "중구": "11140", "용산구": "11170", "성동구": "11200", "광진구": "11215",
    "동대문구": "11230", "중랑구": "11260", "성북구": "11290", "강북구": "11305", "도봉구": "11320",
    "노원구": "11350", "은평구": "11380", "서대문구": "11410", "마포구": "11440", "양천구": "11470",
    "강서구": "11500", "구로구": "11530", "금천구": "11545", "영등포구": "11560", "동작구": "11590",
    "관악구": "11620", "서초구": "11650", "강남구": "11680", "송파구": "11710", "강동구": "11740",
}
BASE = "https://apis.data.go.kr/1613000"
APIS = {
    "아파트": "RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev",
    "연립다세대": "RTMSDataSvcRHTrade/getRTMSDataSvcRHTrade",
    "단독다가구": "RTMSDataSvcSHTrade/getRTMSDataSvcSHTrade",
}
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
TRADES_PATH = os.path.join(DATA_DIR, "trades.parquet")


def recent_months(n):
    y, m = date.today().year, date.today().month
    out = []
    for _ in range(n):
        out.append(f"{y}{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


def parse_items(xml_text):
    root = ET.fromstring(xml_text)
    code = root.findtext(".//resultCode")
    if code not in (None, "00", "000"):
        raise RuntimeError(f"API 오류 {code}: {root.findtext('.//resultMsg')}")
    rows = [{c.tag: (c.text or "").strip() for c in item} for item in root.iter("item")]
    return rows, int(root.findtext(".//totalCount") or 0)


def fetch(kind, lawd, ymd, key):
    rows, page = [], 1
    while True:
        for attempt in range(3):
            try:
                r = requests.get(f"{BASE}/{APIS[kind]}",
                                 params={"serviceKey": key, "LAWD_CD": lawd, "DEAL_YMD": ymd,
                                         "pageNo": page, "numOfRows": 1000}, timeout=15)
                r.raise_for_status()
                items, total = parse_items(r.text)
                break
            except requests.RequestException:
                if attempt == 2:
                    raise
                time.sleep(3)
        rows += items
        if len(rows) >= total or not items:
            return rows
        page += 1


def tidy(df, kind, gu):
    def col(*names):
        for n in names:
            if n in df.columns:
                return df[n]
        return pd.Series([None] * len(df), index=df.index)

    return pd.DataFrame({
        "종류": kind,
        "구": gu,
        "동": col("umdNm", "법정동").astype(str).str.strip(),
        "지번": col("jibun", "지번").fillna("").astype(str).str.strip(),
        "이름": col("aptNm", "mhouseNm", "아파트", "연립다세대").fillna("").astype(str).str.strip(),
        "거래금액_만원": pd.to_numeric(col("dealAmount", "거래금액").astype(str).str.replace(",", ""), errors="coerce"),
        "전용면적": pd.to_numeric(col("excluUseAr", "전용면적", "totalFloorAr", "연면적"), errors="coerce"),
        "대지면적": pd.to_numeric(col("plottageAr", "landAr", "대지권면적", "대지면적"), errors="coerce"),
        "층": col("floor", "층").astype(str),
        "건축년도": pd.to_numeric(col("buildYear", "건축년도"), errors="coerce"),
        "계약일": pd.to_datetime(
            col("dealYear", "년").astype(str) + "-" + col("dealMonth", "월").astype(str) + "-" + col("dealDay", "일").astype(str),
            errors="coerce"),
        "해제여부": col("cdealType", "해제여부").fillna("").astype(str).str.strip(),
    })


def collect_all(key, months, gus=None, log=print, kinds=None):
    gus = gus or list(GU)
    frames, fails = [], 0
    for gu in gus:
        for kind in (kinds or list(APIS)):
            n = 0
            for i, ymd in enumerate(recent_months(months)):
                try:
                    rows = fetch(kind, GU[gu], ymd, key)
                except Exception as e:
                    fails += 1
                    log(f"[{gu} {kind} {ymd}] 실패: {e}")
                    if i == 0:  # 첫 달부터 실패하면 활용신청이 안 된 API일 가능성이 커서 건너뜀
                        log(f"{gu} {kind}: 첫 요청 실패, 이 종류는 건너뜁니다 (활용신청 확인)")
                        break
                    continue
                n += len(rows)
                if rows:
                    frames.append(tidy(pd.DataFrame(rows), kind, gu))
                time.sleep(0.1)
            log(f"{gu} {kind}: {n}건")
    if not frames:
        raise RuntimeError("받은 데이터가 없습니다. 인증키와 활용신청 승인 여부를 확인하세요.")
    df = pd.concat(frames, ignore_index=True)
    df = df[df["해제여부"].isin(["", "None", "nan"])].drop(columns="해제여부")
    log(f"총 {len(df)}건, 실패 {fails}회")
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--months", type=int, default=None, help="받을 개월 수 (기본: 처음 24, 이후 3)")
    ap.add_argument("--keep", type=int, default=24, help="보관할 개월 수")
    ap.add_argument("--gu", nargs="*", help="특정 구만 (예: 마포구 용산구)")
    args = ap.parse_args()

    load_dotenv()
    key = os.getenv("DATA_GO_KR_KEY")
    if not key or "여기에" in key:
        raise SystemExit("DATA_GO_KR_KEY 가 없습니다 (.env 또는 GitHub Secrets).")

    data = pd.read_parquet(TRADES_PATH) if os.path.exists(TRADES_PATH) else None
    cutoff = pd.Timestamp(recent_months(args.keep)[-1] + "01")
    os.makedirs(DATA_DIR, exist_ok=True)
    # 구·종류 하나를 받을 때마다 바로 저장 (중간에 멈춰도 받은 만큼은 남도록)
    for gu in (args.gu or list(GU)):
        for kind in APIS:
            # 처음 받는 구·종류(예: 새로 승인된 빌라·단독)는 전체 기간, 이미 있으면 최근 3개월만
            have = data is not None and ((data["구"] == gu) & (data["종류"] == kind)).any()
            months = args.months or (3 if have else args.keep)
            start = pd.Timestamp(recent_months(months)[-1] + "01")
            try:
                new = collect_all(key, months, [gu], kinds=[kind])
            except RuntimeError as e:
                print(f"{gu} {kind}: {e}", flush=True)
                continue
            if data is not None:
                data = data[~((data["구"] == gu) & (data["종류"] == kind) & (data["계약일"] >= start))]
                new = pd.concat([data, new], ignore_index=True)
            data = new[new["계약일"] >= cutoff].sort_values("계약일").reset_index(drop=True)
            data.to_parquet(TRADES_PATH, index=False)
            print(f"저장: {gu} {kind} 포함 전체 {len(data)}건", flush=True)

if __name__ == "__main__":
    main()

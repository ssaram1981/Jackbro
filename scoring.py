"""단지별 투자 점수 계산 (0~100, 가중 평균).

- 정비: 정비사업 단계 (data/zones.csv). 재건축은 단지 이름으로, 재개발은 같은 동 빌라·단독에 일부 반영
- 연식: 20년 이하 0점 ~ 45년 이상 100점
- 저평가: 같은 구·종류 안에서 평당가가 낮을수록 높음
- 가격흐름: 같은 동·종류의 최근 6개월 평당가가 그 전 6개월보다 많이 오를수록 높음
"""
import os
from datetime import date

import pandas as pd

ZONES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "zones.csv")
REDEV_SAME_DONG = 0.6
KEYS = ["종류", "구", "동", "이름", "지번"]


def load_zones():
    z = pd.read_csv(ZONES_PATH, dtype=str).fillna("")
    z["단계점수"] = pd.to_numeric(z["단계점수"], errors="coerce").fillna(0)
    return z


def prepare(df):
    df = df.copy()
    df["평당가_만원"] = df["거래금액_만원"] / (df["전용면적"] / 3.3058)
    df["건축년도"] = df["건축년도"].where(df["건축년도"] >= 1930)  # 1900·1911 등은 '모름' 자리 채움값
    df["연식"] = date.today().year - df["건축년도"]
    for c in ["이름", "지번"]:
        df[c] = df[c].fillna("").astype(str)
    return df


def summarize(df):
    """거래 내역 → 단지별 요약 (점수 계산 전)."""
    df = prepare(df)
    last = df["계약일"].max()
    recent = df[df["계약일"] > last - pd.DateOffset(months=6)]
    prior = df[(df["계약일"] <= last - pd.DateOffset(months=6)) & (df["계약일"] > last - pd.DateOffset(months=12))]
    by = ["종류", "구", "동"]
    trend = (recent.groupby(by)["평당가_만원"].median() / prior.groupby(by)["평당가_만원"].median() - 1).rename("동_상승률")
    g = (df.sort_values("계약일").groupby(KEYS)
           .agg(거래수=("거래금액_만원", "size"), 최근가_만원=("거래금액_만원", "last"),
                최근거래일=("계약일", "last"), 평당가_만원=("평당가_만원", "median"), 연식=("연식", "max"))
           .reset_index())
    g = g.join(trend, on=by)
    g["저평가점수"] = (1 - g.groupby(["구", "종류"])["평당가_만원"].rank(pct=True)) * 100
    g["가격흐름점수"] = g["동_상승률"].rank(pct=True).fillna(0.5) * 100
    g["연식점수"] = (((g["연식"] - 20) / 25).clip(0, 1) * 100).fillna(50)  # 연식을 모르면 중간값

    g["정비점수"], g["정비구역"], g["정비단계"] = 0.0, "", ""
    for _, z in load_zones().iterrows():
        same = (g["구"] == z["구"]) & (g["동"] == z["동"])
        keys = [k for k in z["단지키워드"].split("|") if k]
        if keys:
            mask = same & (g["종류"] == "아파트") & g["이름"].str.contains("|".join(keys), regex=True)
            pts, name = z["단계점수"], z["구역명"]
        else:
            mask = same & (g["종류"] != "아파트")
            pts, name = z["단계점수"] * REDEV_SAME_DONG, z["구역명"] + "(같은 동)"
        upd = mask & (g["정비점수"] < pts)
        g.loc[upd, ["정비점수", "정비구역", "정비단계"]] = [pts, name, z["단계"]]
    return g


def score(g, weights):
    w = {k: max(v, 0) for k, v in weights.items()}
    tw = sum(w.values()) or 1
    g = g.copy()
    g["투자점수"] = (g["정비점수"] * w["정비"] + g["연식점수"] * w["연식"]
                   + g["저평가점수"] * w["저평가"] + g["가격흐름점수"] * w["가격흐름"]) / tw
    return g.sort_values("투자점수", ascending=False).reset_index(drop=True)


ZONE_KIND = "정비구역"


def zone_rows(g):
    """정비구역 자체를 후보 한 줄로 만들기 (summarize 결과 g 를 참고).

    - 재건축: 구역에 속한 아파트 단지의 가격·연식을 씁니다.
    - 재개발: 구역 안 빌라·단독 실거래가 아직 없어서, 가격은 '같은 동 아파트 평당가'를 참고값으로만 보여주고
      연식점수는 100(정비구역 지정 요건이 노후도라서), 저평가점수는 50(모름)으로 둡니다.
      빌라·단독 API가 승인되면 구역 안 매물 가격으로 바꿀 수 있습니다.
    """
    rows = []
    apt = g[g["종류"] == "아파트"]
    for _, z in load_zones().iterrows():
        same_dong = apt[(apt["구"] == z["구"]) & (apt["동"] == z["동"])]
        members = g[(g["정비구역"] == z["구역명"])]
        has_own = len(members) > 0
        src = members if has_own else same_dong
        rows.append({
            "종류": ZONE_KIND, "구": z["구"], "동": z["동"], "이름": z["구역명"], "지번": "",
            "거래수": int(members["거래수"].sum()) if has_own else 0,
            "최근가_만원": members["최근가_만원"].median() if has_own else float("nan"),
            "최근거래일": members["최근거래일"].max() if has_own else pd.NaT,
            "평당가_만원": members["평당가_만원"].median() if has_own else float("nan"),
            "참고평당가_만원": src["평당가_만원"].median() if len(src) else float("nan"),
            "가격기준": "구역 안 단지" if has_own else "같은 동 아파트 참고",
            "연식": members["연식"].max() if has_own else float("nan"),
            "동_상승률": same_dong["동_상승률"].median() if len(same_dong) else float("nan"),
            "저평가점수": members["저평가점수"].mean() if has_own else 50.0,
            "가격흐름점수": same_dong["가격흐름점수"].mean() if len(same_dong) else 50.0,
            "연식점수": members["연식점수"].mean() if has_own else 100.0,
            "정비점수": float(z["단계점수"]), "정비구역": z["구역명"], "정비단계": z["단계"],
            "유형": z["유형"], "기준일": z["기준일"], "출처": z["출처"], "메모": z["메모"],
        })
    return pd.DataFrame(rows)

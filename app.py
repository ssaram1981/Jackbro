"""마포구 재개발·재건축 후보 찾기 (1단계 화면)

실행: streamlit run app.py
"""
import os
import sqlite3
from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

DB_PATH = os.path.join(os.path.dirname(__file__), "data", "trades.db")
st.set_page_config(page_title="마포 투자 후보", layout="centered")
st.title("마포구 투자 후보 찾기")

import collect
import scoring


def get_key():
    """인증키는 Streamlit Cloud의 Secrets 또는 내 PC의 .env 에서만 읽습니다."""
    try:
        if "DATA_GO_KR_KEY" in st.secrets:
            return st.secrets["DATA_GO_KR_KEY"]
    except Exception:
        pass
    from dotenv import load_dotenv
    load_dotenv()
    return os.getenv("DATA_GO_KR_KEY")


with st.expander("데이터 업데이트", expanded=not os.path.exists(DB_PATH)):
    months = st.select_slider("받을 기간 (개월)", [3, 6, 12, 24], value=24)
    if st.button("공공데이터에서 최신 실거래가 받기"):
        key = get_key()
        if not key or "여기에" in key:
            st.error("인증키가 설정되지 않았어요. README의 'Secrets 설정'을 확인하세요.")
            st.stop()
        log = st.empty()
        with st.spinner("받는 중... (24개월은 몇 분 걸려요)"):
            try:
                collect.save(collect.collect_all(key, months, log=lambda m: log.write(m)))
            except Exception as e:
                st.error(f"실패: {e}")
                st.stop()
        log.empty()
        st.success("완료!")

if not os.path.exists(DB_PATH):
    st.info("위의 '데이터 업데이트'에서 먼저 데이터를 받아주세요.")
    st.stop()

with sqlite3.connect(DB_PATH) as con:
    df = pd.read_sql("select * from trades", con, parse_dates=["계약일"])

zones = scoring.load_zones()

# --- 조건 ---
with st.expander("조건", expanded=True):
    kinds = st.multiselect("매물 종류", sorted(df["종류"].unique()), default=sorted(df["종류"].unique()))
    budget = st.slider("예산 상한 (억 원)", 3, 30, 15)
    min_age = st.slider("최소 연식 (년)", 0, 50, 25)

with st.expander("점수 기준 조절 (중요할수록 크게)"):
    weights = {
        "정비": st.slider("정비사업 단계", 0, 10, 5),
        "연식": st.slider("연식(노후도)", 0, 10, 2),
        "저평가": st.slider("주변 대비 저평가", 0, 10, 2),
        "가격흐름": st.slider("최근 가격 흐름", 0, 10, 1),
    }

ranked = scoring.score(df[df["종류"].isin(kinds)], zones, weights)
ranked = ranked[(ranked["최근가_만원"] <= budget * 10000) & (ranked["연식"] >= min_age)].reset_index(drop=True)


def label(r):
    name = r["이름"] or f"{r['동']} {r['지번']}"
    return f"{name} ({r['종류']}, {r['동']})"


tab_rank, tab_detail, tab_zone = st.tabs(["후보 순위", "단지 상세", "정비구역"])

with tab_rank:
    st.caption(f"조건에 맞는 단지·건물 {len(ranked):,}곳 중 상위 20곳")
    for i, r in ranked.head(20).iterrows():
        with st.container(border=True):
            st.markdown(f"**{i + 1}. {label(r)}** · 점수 **{r['투자점수']:.0f}**")
            zone = f"{r['정비구역']} · {r['정비단계']}" if r["정비구역"] else "정비구역 정보 없음"
            st.caption(f"최근 {r['최근가_만원'] / 10000:.2f}억 ({r['최근거래일']:%Y-%m}) · "
                       f"평당 {r['평당가_만원']:,.0f}만 · {r['연식']:.0f}년차 · {zone}")

with tab_detail:
    if ranked.empty:
        st.info("조건에 맞는 후보가 없어요.")
    else:
        idx = st.selectbox("단지 선택", ranked.index[:100], format_func=lambda i: f"{i + 1}. {label(ranked.loc[i])}")
        r = ranked.loc[idx]
        st.metric("투자 점수", f"{r['투자점수']:.0f}점")
        parts = pd.DataFrame({"지표": ["정비사업 단계", "연식", "저평가", "가격 흐름"],
                              "점수": [r["정비점수"], r["연식점수"], r["저평가점수"], r["가격흐름점수"]]})
        st.plotly_chart(px.bar(parts, x="점수", y="지표", orientation="h", range_x=[0, 100]), width="stretch")
        if r["정비구역"]:
            st.write(f"정비구역: **{r['정비구역']}** · {r['정비단계']}")
        if pd.notna(r["동_상승률"]):
            st.write(f"{r['동']} {r['종류']} 최근 6개월 평당가 변화: **{r['동_상승률'] * 100:+.1f}%**")
        hist = scoring.prepare(df)
        hist = hist[(hist["종류"] == r["종류"]) & (hist["동"] == r["동"])
                    & (hist["이름"].fillna("").astype(str) == r["이름"]) & (hist["지번"].fillna("").astype(str) == r["지번"])]
        st.plotly_chart(px.scatter(hist, x="계약일", y="거래금액_만원", size="전용면적",
                                   title="실거래 내역 (점 크기 = 전용면적)"), width="stretch")
        st.dataframe(hist[["계약일", "거래금액_만원", "전용면적", "층"]].sort_values("계약일", ascending=False),
                     width="stretch", hide_index=True)

with tab_zone:
    st.caption("뉴스·고시 기준으로 정리한 목록이에요. 기준일이 오래된 구역은 최신 단계를 꼭 확인하세요. "
               "GitHub의 data/zones.csv 를 고치면 앱에 반영됩니다.")
    st.dataframe(zones[["구역명", "유형", "동", "단계", "기준일", "메모", "출처"]], width="stretch", hide_index=True,
                 column_config={"출처": st.column_config.LinkColumn("출처")})

st.caption("참고용 정보입니다. 정비사업 단계와 규제(토지거래허가 등)는 반드시 따로 확인하세요.")

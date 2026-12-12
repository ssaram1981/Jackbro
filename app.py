"""서울 재개발·재건축 투자 후보 지도

실행: streamlit run app.py
데이터(data/*.parquet, *.csv)는 GitHub Actions가 매일 자동으로 갱신합니다.
"""
import os

import folium
import pandas as pd
import plotly.express as px
import streamlit as st
from streamlit_folium import st_folium

import geo
import scoring

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
TRADES = os.path.join(DATA_DIR, "trades.parquet")

st.set_page_config(page_title="서울 투자 후보 지도", layout="centered")
st.markdown("""<style>
.block-container{padding-top:1.2rem}
div[data-testid="stHorizontalBlock"] button{padding:0.2rem 0.6rem}
</style>""", unsafe_allow_html=True)
st.subheader("서울 투자 후보 지도")


def get_key(name):
    try:
        if name in st.secrets:
            return st.secrets[name]
    except Exception:
        pass
    return os.getenv(name)


def mtime(path):
    return os.path.getmtime(path) if os.path.exists(path) else 0


@st.cache_data(show_spinner="데이터 불러오는 중...")
def load_all(_t):
    trades = pd.read_parquet(TRADES)
    return trades, scoring.summarize(trades)


if not os.path.exists(TRADES):
    st.info("아직 데이터가 없어요. GitHub 저장소의 Actions 탭에서 '실거래가 자동 업데이트'를 실행해 주세요 (README 참고).")
    st.stop()

trades, summary = load_all(mtime(TRADES) + mtime(scoring.ZONES_PATH))
geo_df = pd.concat([geo.load_geo(), st.session_state.get("extra_geo", pd.DataFrame(columns=["주소", "위도", "경도"]))])
regions = geo.load_regions().fillna({"동": ""})

# ---------------- 조건 ----------------
with st.expander("조건 · 점수 기준"):
    kinds = st.multiselect("매물 종류", sorted(summary["종류"].unique()), default=sorted(summary["종류"].unique()))
    budget = st.slider("예산 상한 (억 원)", 3, 50, 15)
    min_age = st.slider("최소 연식 (년)", 0, 50, 25)
    st.caption("점수 비중 (중요할수록 크게)")
    weights = {"정비": st.slider("정비사업 단계", 0, 10, 5), "연식": st.slider("연식(노후도)", 0, 10, 2),
               "저평가": st.slider("주변 대비 저평가", 0, 10, 2), "가격흐름": st.slider("최근 가격 흐름", 0, 10, 1)}

base = summary[summary["종류"].isin(kinds) & (summary["최근가_만원"] <= budget * 10000) & (summary["연식"] >= min_age)]
ranked = scoring.score(base, weights)
ranked["id"] = ranked["종류"] + "|" + ranked["구"] + "|" + ranked["동"] + "|" + ranked["이름"] + "|" + ranked["지번"]
ranked["주소"] = [geo.addr_key(g, d, j) for g, d, j in zip(ranked["구"], ranked["동"], ranked["지번"])]
ranked = ranked.merge(geo_df.drop_duplicates("주소"), on="주소", how="left")

for k in ("gu", "dong", "pick", "last_tip"):
    st.session_state.setdefault(k, None)


def label(r):
    return f"{r['이름'] or r['동'] + ' ' + r['지번']} ({r['종류']}, {r['구']} {r['동']})"


def won(v):
    return f"{v / 10000:.1f}억" if v >= 10000 else f"{v:,.0f}만"


# ---------------- 위치 이동 (서울 > 구 > 동) ----------------
cols = st.columns([1, 1, 1, 3])
if cols[0].button("서울", type="primary" if not st.session_state.gu else "secondary"):
    st.session_state.gu = st.session_state.dong = None
    st.rerun()
if st.session_state.gu and cols[1].button(st.session_state.gu, type="primary" if not st.session_state.dong else "secondary"):
    st.session_state.dong = None
    st.rerun()
if st.session_state.dong:
    cols[2].button(st.session_state.dong, type="primary", disabled=True)

scope = ranked
if st.session_state.gu:
    scope = scope[scope["구"] == st.session_state.gu]
if st.session_state.dong:
    scope = scope[scope["동"] == st.session_state.dong]


def bubble(top, bottom, color, selected=False):
    border = "2px solid #111" if selected else "1px solid rgba(255,255,255,.6)"
    sub = f'<div style="font-size:10px;font-weight:500;opacity:.9">{bottom}</div>' if bottom else ""
    return (f'<div style="transform:translate(-50%,-100%);display:inline-block;text-align:center;'
            f'background:{color};color:#fff;border:{border};border-radius:12px;padding:3px 8px;'
            f'font-size:12px;font-weight:700;line-height:1.25;white-space:nowrap;'
            f'box-shadow:0 2px 6px rgba(0,0,0,.25);font-family:sans-serif">{top}{sub}</div>'
            f'<div style="transform:translate(-50%,-2px);width:0;height:0;border-left:5px solid transparent;'
            f'border-right:5px solid transparent;border-top:6px solid {color};margin-left:0"></div>')


def score_color(s):
    return "#0f9d58" if s >= 60 else "#3b6ef5" if s >= 40 else "#7b8494"


def region_view(df, by, pos, zoom):
    agg = (df.groupby(by).agg(n=("id", "size"), 평당=("평당가_만원", "median"), best=("투자점수", "max"))
             .reset_index().merge(pos, on=by, how="inner"))
    m = folium.Map(location=[agg["위도"].mean(), agg["경도"].mean()], zoom_start=zoom, tiles="OpenStreetMap")
    for r in agg.itertuples():
        name = getattr(r, by[-1])
        html = bubble(f"{name}", f"평당 {r.평당:,.0f}만 · {r.n}곳", score_color(r.best))
        folium.Marker([r.위도, r.경도], icon=folium.DivIcon(html=html, icon_size=(0, 0)),
                      tooltip=f"R|{name}").add_to(m)
    return m, len(agg)


tab_map, tab_rank, tab_detail, tab_zone = st.tabs(["지도", "후보 순위", "단지 상세", "정비구역"])

with tab_map:
    level = "dong" if st.session_state.dong else "gu" if st.session_state.gu else "seoul"
    if level == "seoul":
        m, n = region_view(scope, ["구"], regions[regions["동"] == ""][["구", "위도", "경도"]], 11)
        st.caption("구를 누르면 동별로 볼 수 있어요 · 색: 그 지역 최고 투자점수")
    elif level == "gu":
        m, n = region_view(scope, ["구", "동"], regions[regions["동"] != ""][["구", "동", "위도", "경도"]], 13)
        st.caption("동을 누르면 단지별로 볼 수 있어요")
    else:
        missing = scope[scope["위도"].isna()]
        if len(missing) and get_key("KAKAO_REST_KEY"):
            if st.button(f"위치 없는 {len(missing)}곳(빌라·단독 등) 위치 찾기"):
                with st.spinner("위치 찾는 중..."):
                    new = geo.locate_places(get_key("KAKAO_REST_KEY"), missing[["구", "동", "지번", "이름"]],
                                            geo_df, limit=300, log=lambda _: None)
                st.session_state.extra_geo = pd.concat([st.session_state.get("extra_geo"), new])
                st.rerun()
        pts = scope.dropna(subset=["위도"]).head(400)
        n = len(pts)
        if n:
            m = folium.Map(location=[pts["위도"].mean(), pts["경도"].mean()], zoom_start=16, tiles="OpenStreetMap")
            for r in pts.itertuples():
                html = bubble(won(r.최근가_만원), f"{r.투자점수:.0f}점", score_color(r.투자점수), r.id == st.session_state.pick)
                folium.Marker([r.위도, r.경도], icon=folium.DivIcon(html=html, icon_size=(0, 0)),
                              tooltip=f"C|{r.id}").add_to(m)
            st.caption("말풍선: 최근 거래가 · 투자점수 (초록 60↑, 파랑 40↑) · 누르면 아래에 정보")
    if not n:
        st.info("이 조건에 맞는 곳이 없거나 아직 위치 정보가 없어요.")
    else:
        out = st_folium(m, height=520, width=None, key=f"map_{level}_{st.session_state.gu}_{st.session_state.dong}",
                        returned_objects=["last_object_clicked_tooltip"])
        tip = (out or {}).get("last_object_clicked_tooltip")
        if tip and tip != st.session_state.last_tip:
            st.session_state.last_tip = tip
            kind, val = tip.split("|", 1)
            if kind == "R" and level == "seoul":
                st.session_state.gu = val
                st.rerun()
            elif kind == "R" and level == "gu":
                st.session_state.dong = val
                st.rerun()
            elif kind == "C":
                st.session_state.pick = val
                st.rerun()
    if level == "dong" and st.session_state.pick in set(scope["id"]):
        r = scope[scope["id"] == st.session_state.pick].iloc[0]
        with st.container(border=True):
            st.markdown(f"**{label(r)}** · 투자점수 **{r['투자점수']:.0f}**")
            zone = f"{r['정비구역']} · {r['정비단계']}" if r["정비구역"] else "정비구역 정보 없음"
            st.caption(f"최근 {won(r['최근가_만원'])} ({r['최근거래일']:%Y-%m}) · 평당 {r['평당가_만원']:,.0f}만 · "
                       f"{r['연식']:.0f}년차 · 거래 {r['거래수']}건 · {zone}")
            st.caption("그래프는 '단지 상세' 탭에서 볼 수 있어요.")

with tab_rank:
    where = " ".join(x for x in [st.session_state.gu, st.session_state.dong] if x) or "서울 전체"
    st.caption(f"{where} · 조건에 맞는 {len(scope):,}곳 중 상위 20곳")
    for i, r in enumerate(scope.head(20).to_dict("records"), 1):
        with st.container(border=True):
            st.markdown(f"**{i}. {label(r)}** · 점수 **{r['투자점수']:.0f}**")
            zone = f"{r['정비구역']} · {r['정비단계']}" if r["정비구역"] else "정비구역 정보 없음"
            st.caption(f"최근 {won(r['최근가_만원'])} ({r['최근거래일']:%Y-%m}) · 평당 {r['평당가_만원']:,.0f}만 · "
                       f"{r['연식']:.0f}년차 · {zone}")

with tab_detail:
    opts = list(scope["id"].head(100))
    if st.session_state.pick in set(ranked["id"]) and st.session_state.pick not in opts:
        opts.insert(0, st.session_state.pick)
    if not opts:
        st.info("조건에 맞는 후보가 없어요.")
    else:
        lab = dict(zip(ranked["id"], ranked.apply(label, axis=1)))
        pid = st.selectbox("단지 선택", opts, format_func=lambda i: lab.get(i, i),
                           index=opts.index(st.session_state.pick) if st.session_state.pick in opts else 0)
        r = ranked[ranked["id"] == pid].iloc[0]
        st.metric("투자 점수", f"{r['투자점수']:.0f}점")
        parts = pd.DataFrame({"지표": ["정비사업 단계", "연식", "저평가", "가격 흐름"],
                              "점수": [r["정비점수"], r["연식점수"], r["저평가점수"], r["가격흐름점수"]]})
        st.plotly_chart(px.bar(parts, x="점수", y="지표", orientation="h", range_x=[0, 100]), width="stretch")
        if r["정비구역"]:
            st.write(f"정비구역: **{r['정비구역']}** · {r['정비단계']}")
        if pd.notna(r["동_상승률"]):
            st.write(f"{r['동']} {r['종류']} 최근 6개월 평당가 변화: **{r['동_상승률'] * 100:+.1f}%**")
        h = scoring.prepare(trades[(trades["구"] == r["구"]) & (trades["동"] == r["동"]) & (trades["종류"] == r["종류"])])
        h = h[(h["이름"] == r["이름"]) & (h["지번"] == r["지번"])]
        st.plotly_chart(px.scatter(h, x="계약일", y="거래금액_만원", size="전용면적",
                                   title="실거래 내역 (점 크기 = 전용면적)"), width="stretch")
        st.dataframe(h[["계약일", "거래금액_만원", "전용면적", "층"]].sort_values("계약일", ascending=False),
                     width="stretch", hide_index=True)

with tab_zone:
    st.caption("뉴스·고시 기준 정비구역 목록이에요 (현재 마포구만). 기준일이 오래된 곳은 최신 단계를 확인하세요. "
               "GitHub의 data/zones.csv 를 고치면 앱에 반영됩니다.")
    zones = scoring.load_zones()
    st.dataframe(zones[["구", "구역명", "유형", "동", "단계", "기준일", "메모", "출처"]], width="stretch", hide_index=True,
                 column_config={"출처": st.column_config.LinkColumn("출처")})

st.caption("참고용 정보입니다. 정비사업 단계와 규제(토지거래허가 등)는 반드시 따로 확인하세요.")

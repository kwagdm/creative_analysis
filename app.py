import os
import time
import requests
import datetime
import pandas as pd
import streamlit as st
import google.generativeai as genai
from dotenv import load_dotenv
from supabase import create_client, Client
from fetch_meta_data import fetch_meta_data

load_dotenv()

@st.cache_resource
def init_supabase() -> Client:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    return create_client(url, key)

supabase = init_supabase()

st.set_page_config(page_title="High-Perf Creative Analyzer", layout="wide")

# --- Custom CSS for Premium Look ---
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;600;700&display=swap');
    
    html, body, [class*="css"] {
        font-family: 'Outfit', sans-serif;
    }
    
    .main {
        background: linear-gradient(135deg, #f5f7fa 0%, #c3cfe2 100%);
    }
    
    div[data-testid="stMetricValue"] {
        font-size: 32px;
        font-weight: 700;
        color: #1E3A8A;
    }
    
    .stMetric {
        background: rgba(255, 255, 255, 0.7);
        padding: 20px;
        border-radius: 15px;
        box-shadow: 0 4px 6px rgba(0, 0, 0, 0.05);
        border: 1px solid rgba(255, 255, 255, 0.3);
        backdrop-filter: blur(10px);
    }
    
    .reportview-container .main .block-container {
        padding-top: 2rem;
    }
    
    .stButton>button {
        width: 100%;
        border-radius: 12px;
        height: 3em;
        background: linear-gradient(90deg, #1E3A8A 0%, #3B82F6 100%);
        color: white;
        font-weight: 600;
        border: none;
        transition: all 0.3s ease;
    }
    
    .stButton>button:hover {
        transform: translateY(-2px);
        box-shadow: 0 10px 20px rgba(59, 130, 246, 0.3);
    }
</style>
""", unsafe_allow_html=True)

st.title("🎯 High-Performance Marketing Creative Analyzer")
st.markdown("특정 타겟에게 **역대 최고의 구매 전환을 일으킨 성과 소재**를 시각적으로 분석합니다.")

def fetch_all_supabase(table_name, select_params='*'):
    limit = 1000
    offset = 0
    all_data = []
    while True:
        res = supabase.table(table_name).select(select_params).range(offset, offset + limit - 1).execute()
        all_data.extend(res.data)
        if len(res.data) < limit:
            break
        offset += limit
    return all_data

@st.cache_data(ttl=60)  
def load_data():
    perf_data = fetch_all_supabase('daily_performance')
    creatives_data = fetch_all_supabase('ad_creatives')
    tags_data = fetch_all_supabase('creative_tags', 'ad_id, tag_id')
    tags_dict_data = fetch_all_supabase('tags', 'tag_id, tag_name')
    
    perf_df = pd.DataFrame(perf_data)
    
    if perf_df.empty:
        return pd.DataFrame(), pd.DataFrame()
        
    perf_df['date'] = pd.to_datetime(perf_df['date']).dt.date
    
    ct_df = pd.DataFrame(tags_data)
    t_df = pd.DataFrame(tags_dict_data)
    c_df = pd.DataFrame(creatives_data)
    
    if not ct_df.empty and not t_df.empty:
        tags_merged = ct_df.merge(t_df, on='tag_id', how='left')
        tags_grouped = tags_merged.groupby('ad_id')['tag_name'].apply(lambda x: ', '.join(x)).reset_index()
    else:
        tags_grouped = pd.DataFrame(columns=['ad_id', 'tag_name'])
        
    merged_df = perf_df.copy()
    if not tags_grouped.empty:
        merged_df = merged_df.merge(tags_grouped, on='ad_id', how='left')
    else:
        merged_df['tag_name'] = '미분석'
        
    merged_df['tag_name'] = merged_df['tag_name'].fillna('미분석')

    if not c_df.empty:
        merged_df = merged_df.merge(c_df, on='ad_id', how='left')
    else:
        merged_df['creative_url'] = ''
        
    return merged_df, tags_merged if 'tags_merged' in locals() else pd.DataFrame()

df, raw_tags_df = load_data()

if df.empty:
    st.warning("데이터가 없습니다. (참고: Supabase에 'campaign_name', 'adset_name' 컬럼을 추가한 뒤 추출 스크립트를 재실행해주세요!)")
    st.stop()

st.sidebar.header("🧭 필터 설정 (Filters)")

# 📅 날짜 범위 필터링 추가
min_date = df['date'].min()
# UI 비활성화 문제를 방지하기 위해 범위를 2027년까지 넉넉하게 설정
max_date = datetime.date(2027, 12, 31)

date_range = st.sidebar.date_input(
    "성과 집계 기간",
    value=(min_date, datetime.date.today()), # 기본값은 오늘까지
    min_value=datetime.date(2023, 1, 1),
    max_value=max_date
)

# 🔄 데이터 업데이트 버튼 추가
if st.sidebar.button("🔄 Meta 데이터 최신화 (Fetch)"):
    with st.sidebar:
        with st.spinner("Meta API에서 최신 데이터를 가져오는 중... (1~2분 소요)"):
            try:
                # 🚀 최적화: 전체 과거 데이터가 아닌 최근 30일 데이터만 빠르게 동기화
                fetch_meta_data(date_preset='last_30_days')
                st.cache_data.clear()
                st.success("✅ 최근 30일 데이터 동기화 완료! 페이지를 새로고침합니다.")
                st.rerun()
            except Exception as e:
                st.error(f"❌ 업데이트 중 오류 발생: {e}")

st.sidebar.markdown("---")
ages = st.sidebar.multiselect("연령 (Age)", options=sorted(df['age'].unique()), default=sorted(df['age'].unique()))
genders = st.sidebar.multiselect("성별 (Gender)", options=sorted(df['gender'].unique()), default=sorted(df['gender'].unique()))

st.sidebar.markdown("---")
st.sidebar.subheader("🎯 고효율 통과 기준 (Cut-off)")
min_spend = st.sidebar.number_input("최소 지출액 (₩)", value=10000, step=10000, help="해당 기간 동안 이 금액 이상 지출한 소재만 표시")
min_results = st.sidebar.number_input("최소 구매수 (건)", value=1, step=1, help="해당 기간 동안 구매가 n건 이상 발생한 소재만 표시")
max_cpa = st.sidebar.number_input("최대 허용 CPA (₩)", value=200000, step=10000, help="CPA가 이 금액 이하인 소재만 표시")

# 📅 날짜 범위 필터링 적용
if len(date_range) == 2:
    start_date, end_date = date_range
    filtered_df = df[
        (df['date'] >= start_date) & 
        (df['date'] <= end_date) &
        (df['age'].isin(ages)) & 
        (df['gender'].isin(genders))
    ]
else:
    filtered_df = df[
        (df['age'].isin(ages)) & 
        (df['gender'].isin(genders))
    ]

if filtered_df.empty:
    st.info("선택한 필터 또는 날짜 범위에 해당하는 성과 데이터가 없습니다.")
    st.stop()

# 데이터 정제: groupby 시 NaN 값이 누락되지 않도록 기본값 채우기
filtered_df['tag_name'] = filtered_df['tag_name'].fillna("⚡ 분석 대기 중")
filtered_df['creative_url'] = filtered_df['creative_url'].fillna("")

# 성과 합산: 캠페인명 + 소재명 기준으로 통합하여 중복 제거
ad_agg_df = filtered_df.groupby(['campaign_name', 'ad_name'], dropna=False).agg(
    총_지출액=('spend', 'sum'),
    총_결과수=('results', 'sum'),
    creative_url=('creative_url', 'first'),
    tag_name=('tag_name', 'first')
).reset_index()

# 대표 캠페인 컬럼명 유지 (하단 뷰어 호환용)
ad_agg_df = ad_agg_df.rename(columns={'campaign_name': '대표_캠페인'})

# 💡 통합된 성과(지출액/구매수/CPA) 기준으로 고효율 컷오프 적용
ad_agg_df['CPA'] = ad_agg_df.apply(lambda row: round(row['총_지출액'] / row['총_결과수'], 0) if row['총_결과수'] > 0 else 0, axis=1)

ad_agg_df = ad_agg_df[
    (ad_agg_df['총_지출액'] >= min_spend) & 
    (ad_agg_df['총_결과수'] >= min_results) &
    (ad_agg_df['CPA'] <= max_cpa) & (ad_agg_df['CPA'] > 0)
]

if ad_agg_df.empty:
    st.warning(f"선택하신 조건(지출 {min_spend:,}↑, 구매 {min_results}↑, CPA {max_cpa:,}↓)을 모두 만족하는 소재가 없습니다. 필터를 조정해 보세요!")
    st.stop()
# 결과 많은 순 -> CPA 낮은 순정렬
ad_agg_df = ad_agg_df.sort_values(by=['총_결과수', 'CPA', '총_지출액'], ascending=[False, True, False])

# --- KPI Section ---
st.divider()
total_spend = ad_agg_df['총_지출액'].sum()
total_results = ad_agg_df['총_결과수'].sum()
avg_cpa = round(total_spend / total_results, 0) if total_results > 0 else 0

kpi_c1, kpi_c2, kpi_c3 = st.columns(3)
with kpi_c1:
    st.metric("총 지출액 (Total Spend)", f"₩{total_spend:,.0f}")
with kpi_c2:
    st.metric("총 구매수 (Total Conv.)", f"{total_results:,.0f}건")
with kpi_c3:
    st.metric("평균 CPA", f"₩{avg_cpa:,.0f}")

# --- Top 3 Visual Highlight 제거 ---
# (대표님의 요청으로 '명예의 전당' 섹션을 삭제하였습니다)

st.divider()
st.subheader("📊 소재별 상세 성과 트래킹")

top10_df = ad_agg_df.head(10).copy()

view_df = top10_df[['대표_캠페인', 'ad_name', 'creative_url', 'tag_name', '총_지출액', '총_결과수', 'CPA']]

st.dataframe(
    view_df,
    column_config={
        "대표_캠페인": "대표 캠페인",
        "ad_name": "소재명",
        "creative_url": st.column_config.LinkColumn("소재 원본 링크", display_text="▶️ 클릭해서 보기"),
        "tag_name": "개별 핵심 소구점",
        "총_지출액": st.column_config.NumberColumn("지출액(₩)", format="%d"),
        "총_결과수": st.column_config.NumberColumn("구매수", format="%d"),
        "CPA": st.column_config.NumberColumn("CPA(₩)", format="%d")
    },
    use_container_width=True,
    hide_index=True
)

st.divider()

st.subheader("💡 타겟 전체 종합 소구점 요약")
st.markdown("위 리스트업된 **소재들에 공통적으로 관통하는 1등 핵심 소구점 트렌드** 요약 표입니다.")

if not raw_tags_df.empty:
    base_ad_perf = filtered_df.groupby('ad_id').agg({'spend':'sum', 'results':'sum'}).reset_index()
    tag_perf_df = raw_tags_df.merge(base_ad_perf, on='ad_id', how='inner')
    
    tag_agg = tag_perf_df.groupby('tag_name').agg(
        총_지출액=('spend', 'sum'),
        총_결과수=('results', 'sum'),
        연결된_소재수=('ad_id', 'nunique')
    ).reset_index()
    
    tag_agg['평균_CPA'] = tag_agg.apply(lambda row: round(row['총_지출액'] / row['총_결과수'], 0) if row['총_결과수'] > 0 else 0, axis=1)
    tag_agg = tag_agg.sort_values(by=['총_결과수', '평균_CPA', '총_지출액'], ascending=[False, True, False])
    
    st.dataframe(
        tag_agg.style.format({
            '총_지출액': '₩{:,.0f}',
            '평균_CPA': '₩{:,.0f}',
            '총_결과수': '{:,.0f}'
        }), 
        use_container_width=True
    )
    
st.divider()
st.subheader("✨ [Phase 10] 이 타겟의 흥행 원인 AI 심층 분석하기")
st.markdown("상위 1위부터 최대 10위까지의 영상/이미지 원본을 하나로 묶어 Gemini 신경망으로 전송합니다.")

if st.button("🚀 위 Top 10 소재 일괄 AI 분석 시작"):
    if top10_df.empty:
        st.warning("분석할 소재가 없습니다.")
    else:
        with st.spinner("Gemini 2.5 Flash가 소재들을 시각적으로 정밀 분석 중입니다. (약 30초~1분 소요)..."):
            api_key = os.environ.get("GEMINI_API_KEY")
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel('gemini-2.5-flash')
            
            uploaded_genai_files = []
            tmp_files = []
            
            progress_text = st.empty()
            
            for idx, row in top10_df.iterrows():
                url = row['creative_url']
                rank = len(uploaded_genai_files) + 1
                if not url or not str(url).startswith('http'):
                    continue
                    
                progress_text.text(f"⏳ [{rank}/10] 랭킹 {rank}위 소재를 전송 중...")
                
                ext = ".mp4" if ".mp4" in url else ".jpg"
                tmp_filename = f"tmp_streamlit_{idx}_{int(time.time())}{ext}"
                try:
                    with requests.get(url, stream=True, timeout=60) as r:
                        r.raise_for_status()
                        with open(tmp_filename, 'wb') as f:
                            for chunk in r.iter_content(chunk_size=8192): 
                                f.write(chunk)
                                
                    uploaded_file = genai.upload_file(path=tmp_filename)
                    while uploaded_file.state.name == "PROCESSING":
                        time.sleep(2)
                        uploaded_file = genai.get_file(uploaded_file.name)
                        
                    uploaded_genai_files.append(uploaded_file)
                    tmp_files.append(tmp_filename)
                except Exception as e:
                    st.error(f"{rank}위 소재 업로드 중 오류 발생: {e}")
                    if os.path.exists(tmp_filename):
                        os.remove(tmp_filename)
                        
            progress_text.text(f"✅ 총 {len(uploaded_genai_files)}개의 소재가 신경망에 주입되었습니다! 멀티모달 분석을 시작합니다...")
            
            prompt = f"""당신은 세계 최고의 퍼포먼스 마케터입니다. 
첨부된 {len(uploaded_genai_files)}개의 광고 영상 및 이미지들은 현재 선택된 페이스북 광고 타겟 집단에게 **광고 지출 대비 가장 많은 구매(Purchase)를 일으킨 최고 효율의 상위 1위~10위 마케팅 소재들**입니다. (순서대로 1위, 2위... 등수 순으로 나열됨)

마케터의 관점에서 이 시각적 소재들을 한 번에 관통하는 **공통된 흥행 패턴이나 시각적 후킹 요소, 그리고 카피라이팅의 핵심 소구점(USP)**이 무엇인지 날카롭게 분석해주세요.

반드시 다음의 마크다운 형식으로 리포트를 작성하세요:

### 🎯 타겟 맞춤형 핵심 소구점 
- (전체 소재를 아우르는 가장 핵심적인 구매 전환 요인을 한 줄로 강력하게 요약)

### 👁️ 시각적 흥행 패턴 3가지
- (영상/이미지에서 공통적으로 발견되는 시각적 연출, 썸네일, 폰트, 구도 등의 기획적 특징을 3가지 불릿 포인트로 상세히 작성)

### 📝 카피라이팅 및 심리적 설득 요소
- (어떤 심리적 타겟팅이나 문구, 고객의 어떤 결핍이나 욕망을 자극했는지 분석)

### 💡 다음 광고 제작을 위한 최고 마케터(AI)의 제안
- (이 흥행 패턴을 고도화하여 다음에 만들면 무조건 터질만한 '새로운 광고 소재 기획 아이디어' 1가지 구체적 제안)
"""
            
            try:
                response = model.generate_content(uploaded_genai_files + [prompt])
                st.success("🎉 멀티모달 분석이 완료되었습니다!")
                st.markdown("---")
                st.markdown(response.text)
                st.markdown("---")
                
            except Exception as analyze_err:
                st.error(f"AI 분석 중 에러 발생: {analyze_err}")
                
            # Cleanup
            progress_text.text("🧹 리소스 정리 중...")
            for uf in uploaded_genai_files:
                try:
                    genai.delete_file(uf.name)
                except: pass
            for tf in tmp_files:
                if os.path.exists(tf):
                    os.remove(tf)
            progress_text.empty()

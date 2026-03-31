import os
import datetime
import time
from dotenv import load_dotenv
from facebook_business.api import FacebookAdsApi
from facebook_business.adobjects.adaccount import AdAccount
from facebook_business.adobjects.ad import Ad
from supabase import create_client, Client

load_dotenv()

def fetch_meta_data(date_preset='maximum'):
    app_id = os.environ.get("META_APP_ID")
    app_secret = os.environ.get("META_APP_SECRET")
    access_token = os.environ.get("META_ACCESS_TOKEN")
    ad_account_id = os.environ.get("META_AD_ACCOUNT_ID")
    
    supabase_url = os.environ.get("SUPABASE_URL")
    supabase_key = os.environ.get("SUPABASE_KEY")
    supabase: Client = create_client(supabase_url, supabase_key)
    
    FacebookAdsApi.init(app_id, app_secret, access_token)
    account = AdAccount(f'act_{ad_account_id}')
    
    print("🔄 1단계: 역대 총 지출액 10만원 이상인 메인 광고 소재만 1차 스캔합니다...")
    ad_spend_params = {
        'date_preset': date_preset,
        'level': 'ad',
        'limit': 5000
    }
    
    try:
        ads_insights = account.get_insights(fields=['ad_id', 'spend'], params=ad_spend_params)
    except Exception as e:
        print(f"❌ 1차 스캔 오류: {e}")
        return
        
    valid_ad_ids = []
    for insight in ads_insights:
        if float(insight.get('spend', 0)) >= 100000:
            valid_ad_ids.append(insight.get('ad_id'))
            
    print(f"💡 1차 필터링 완료: 10만원 이상 지출한 유의미한 소재 {len(valid_ad_ids)}개 발견!")
    
    if not valid_ad_ids:
        print("✅ 추출할 데이터가 없습니다.")
        return

    print("🔄 2단계: 핵심 소재들의 역대 연령/성별 상세 데이터를 안전하게 가져옵니다...")
    
    aggregated_data = {}  
    ad_name_totals = {}   
    ad_name_to_id = {}    
    
    fields = ['campaign_name', 'adset_name', 'ad_id', 'ad_name', 'spend', 'actions', 'date_start']
    params = {
        'date_preset': date_preset,
        'level': 'ad',  
        'time_increment': 1, # 일별 데이터로 쪼개서 가져오기
        'breakdowns': ['age', 'gender'],
        'limit': 1000
    }

    for idx, ad_id in enumerate(valid_ad_ids):
        print(f"   ▶️ ({idx+1}/{len(valid_ad_ids)}) 소재 [ID: {ad_id}] 성과 추출 중...")
        
        ad = Ad(ad_id)
        all_items = []
        
        try:
            # 1차 시도: 요청된 기간(date_preset) 데이터를 가져오기
            ad_insights = ad.get_insights(fields=fields, params=params)
            all_items = list(ad_insights)
            
            # 만약 date_preset이 maximum이고 1차 시도에서 실패(또는 비어있음)한 거대 소재라면 연도별 쪼개기 수행
            if date_preset == 'maximum' and not all_items:
                raise ValueError("Deep sync required for maximum results")
        except Exception as e:
            # 2차 시도: maximum 모드일 때만 연도별 쪼개기(Chunking)로 강제 구출
            if date_preset == 'maximum':
                print(f"      ⚠️ 데이터가 너무 거대해 메타 서버가 뻗었습니다(503). 연도별 쪼개기(Chunking) 방식으로 강제 로딩합니다...")
                # ... (이후 기존 쪼개기 로직 유지)
            chunk_params = params.copy()
            del chunk_params['date_preset']
            
            try:
                # 37개월 룰(3018 에러) 회피를 위해 최근 연도부터 안전하게 조각으로 가져오고, 각 조각별로 에러를 방어합니다.
                for year in [2026, 2025, 2024, 2023]:
                    chunk_params['time_range'] = {'since': f'{year}-01-01', 'until': f'{year}-12-31'}
                    try:
                        chunk_insights = ad.get_insights(fields=fields, params=chunk_params)
                        all_items.extend(list(chunk_insights))
                    except Exception as inner_e:
                        pass # 37개월 한계나 국지적 타임아웃 발생 시 해당 연도만 스킵하고 다음 연도 진행
            except Exception as e2:
                print(f"      ❌ 소재 {ad_id} 연도별 추출마저 최종 실패 (건너뜀): {e2}")
                continue
                
        for item in all_items:
            campaign_name = item.get('campaign_name', 'Unknown')
            adset_name = item.get('adset_name', 'Unknown')
            ad_name = item.get('ad_name', 'Unknown')
            age = item.get('age', 'unknown')
            gender = item.get('gender', 'unknown')
            
            # 버그 수정: 오늘 날짜가 아닌 메타에서 받은 실제 성과 발생 날짜 사용
            perf_date = item.get('date_start') 
            
            spend = float(item.get('spend', 0))
            results = 0
            if 'actions' in item:
                purchase_types = ['purchase', 'offsite_conversion.fb_pixel_purchase', 'onsite_purchase', 'omni_purchase']
                for action in item['actions']:
                    if action.get('action_type') in purchase_types:
                        results += int(action.get('value', 0))
                        
            ad_name_totals[ad_name] = ad_name_totals.get(ad_name, 0) + spend
            if ad_name not in ad_name_to_id:
                ad_name_to_id[ad_name] = ad_id
            
            key = (perf_date, ad_name, age, gender)
            if key not in aggregated_data:
                aggregated_data[key] = {
                    'spend': 0, 'results': 0,
                    'campaign_name': campaign_name,
                    'adset_name': adset_name
                }
            
            aggregated_data[key]['spend'] += spend
            aggregated_data[key]['results'] += results
            
        time.sleep(0.3)

    print("🔄 3단계: 추출 완료된 데이터를 Supabase DB에 적재합니다...")
    performance_records = []
    unique_valid_ad_ids = set()
    
    for (perf_date, ad_name, age, gender), metrics in aggregated_data.items():
        if perf_date:
            rep_ad_id = ad_name_to_id[ad_name]
            unique_valid_ad_ids.add(rep_ad_id)
            
            spend = metrics['spend']
            results = metrics['results']
            campaign_name = metrics['campaign_name']
            adset_name = metrics['adset_name']
            cpa = round(spend / results, 2) if results > 0 else 0
            
            record = {
                'date': perf_date,
                'ad_id': rep_ad_id,
                'campaign_name': campaign_name,
                'adset_name': adset_name,
                'ad_name': ad_name,
                'age': age,
                'gender': gender,
                'spend': spend,
                'results': results,
                'cpa': cpa
            }
            performance_records.append(record)
            
    if performance_records:
        # 데이터가 너무 크면 Supabase에서 57014(Timeout) 에러가 발생하므로 1000건씩 끊어서 업로드합니다.
        CHUNK_SIZE = 1000
        for i in range(0, len(performance_records), CHUNK_SIZE):
            chunk = performance_records[i : i + CHUNK_SIZE]
            print(f"      ⬆️ Supabase 적재 중... ({i+len(chunk)}/{len(performance_records)})")
            supabase.table('daily_performance').upsert(chunk, on_conflict="date,ad_id,age,gender").execute()
        print(f"✅ Supabase daily_performance 적재 완료: {len(performance_records)}건")
    
    def find_video_ids_recursive(data, found_ids=None):
        if found_ids is None:
            found_ids = set()
        if isinstance(data, dict):
            for k, v in data.items():
                if k == 'video_id' and v:
                    found_ids.add(str(v))
                elif isinstance(v, (dict, list)):
                    find_video_ids_recursive(v, found_ids)
        elif isinstance(data, list):
            for item in data:
                find_video_ids_recursive(item, found_ids)
        return found_ids

    print(f"🔄 총 {len(unique_valid_ad_ids)}개의 핵심 소재 원본(동영상 우선) 주소를 추출합니다...")
    creative_records = []
    from facebook_business.adobjects.adcreative import AdCreative
    from facebook_business.adobjects.advideo import AdVideo
    
    for rep_ad_id in unique_valid_ad_ids:
        try:
            # 1단계: Ad 노드에서 Creative ID만 획득
            ad_node = Ad(rep_ad_id).api_get(fields=['creative'])
            c_id = ad_node.get('creative', {}).get('id')
            if not c_id: continue
            
            # 2단계: AdCreative 노드에 직접 접근하여 모든 상세 스펙 로드 (SDK 중첩 누락 방지)
            creative_res = AdCreative(c_id).api_get(fields=[
                'video_id','image_url','thumbnail_url','object_story_spec','asset_feed_spec'
            ])
            creative_obj = creative_res.export_all_data()
            
            creative_url = ''
            
            # 3단계: 모든 가능한 경로에서 비디오 ID 후보들 재귀적으로 수집
            video_id_candidates = find_video_ids_recursive(creative_obj)
            
            # 4단계: 수집된 비디오 ID들을 순회하며 실제 재생 가능한 mp4 소스 탐색
            for vid_id in sorted(list(video_id_candidates), key=len, reverse=True): 
                try:
                    vid_res = AdVideo(vid_id).api_get(fields=['source'])
                    vid_src = vid_res.get('source')
                    if vid_src:
                        creative_url = vid_src
                        # print(f"      🎥 Video Source Found: Ad {rep_ad_id} -> Video {vid_id}")
                        break
                except Exception:
                    continue
            
            # 5단계: 비디오를 끝내 못 찾았거나 이미지 소재인 경우 (Fallback to Image)
            if not creative_url:
                creative_url = creative_obj.get('image_url') or creative_obj.get('thumbnail_url') or ''
                
            if creative_url and creative_url.startswith('http'):
                creative_records.append({'ad_id': rep_ad_id, 'creative_url': creative_url})
        except Exception as e:
            # print(f"      ⚠️ 소재 {rep_ad_id} 원본 추출 실패: {e}")
            pass
    
    if creative_records:
        supabase.table('ad_creatives').upsert(creative_records, on_conflict="ad_id").execute()
        print(f"✅ Supabase ad_creatives 적재 완료: {len(creative_records)}건")

if __name__ == "__main__":
    fetch_meta_data()

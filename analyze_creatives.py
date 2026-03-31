import os
import time
import json
import requests
import google.generativeai as genai
from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()

# Gemini 세팅
api_key = os.environ.get("GEMINI_API_KEY")
if not api_key:
    print("❌ 에러: .env에 GEMINI_API_KEY가 설정되지 않았습니다.")
    exit(1)
genai.configure(api_key=api_key)

# Supabase 초기화
supabase: Client = create_client(os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_KEY"))

def get_existing_tags():
    """현재 DB에 저장된 기준 태그 사전 전체 조회"""
    result = supabase.table('tags').select('tag_id, tag_name, description').execute()
    return result.data if result.data else []

def get_unprocessed_creatives():
    """태그가 하나도 매핑되지 않은 최신 광고 영상/이미지 목록 추출 (우선 3개만 테스트)"""
    # 매핑 테이블에 존재하는 ID들 필터링
    mapped_res = supabase.table('creative_tags').select('ad_id').execute()
    mapped_ids = [row['ad_id'] for row in mapped_res.data]
    
    # URL이 존재하는 원본 광고 데이터 추출
    creatives_res = supabase.table('ad_creatives').select('*').limit(3).execute() 
    unprocessed = [
        row for row in creatives_res.data 
        if row['ad_id'] not in mapped_ids and row.get('creative_url')
    ]
    return unprocessed

def analyze_and_tag_creatives():
    creatives = get_unprocessed_creatives()
    if not creatives:
        print("✅ 새로 분석할 광고 소재가 없습니다. 파이프라인 종료.")
        return

    existing_tags = get_existing_tags()
    print(f"🔄 분석 대상 최신 광고: {len(creatives)} 개 / 등록된 마스터 태그 카테고리: {len(existing_tags)} 개")

    for ad in creatives:
        ad_id = ad['ad_id']
        url = ad['creative_url']
        print(f"\n▶️ 소재 분석 중: [AD ID: {ad_id}]...")
        
        if not url.startswith('http'):
            print(f"❌ 올바르지 않은 URL 형식입니다 ({url}). 건너뜁니다.")
            continue
            
        # 1. 파일 다운로드 (임시 로컬 저장, Gemini는 Local File Upload 방식을 권장함)
        ext = ".mp4" if ".mp4" in url else ".jpg"
        tmp_filename = f"tmp_creative_{ad_id}{ext}"
        try:
            with requests.get(url, stream=True) as r:
                r.raise_for_status()
                with open(tmp_filename, 'wb') as f:
                    for chunk in r.iter_content(chunk_size=8192): 
                        f.write(chunk)
                        
            # 2. Gemini 영상/이미지 업로드
            print("   ↳ Gemini 서버에 파일 업로드 중...")
            uploaded_file = genai.upload_file(path=tmp_filename)
            
            # 비디오일 경우 처리가 끝날때까지 잠시 대기
            while uploaded_file.state.name == "PROCESSING":
                time.sleep(2)
                uploaded_file = genai.get_file(uploaded_file.name)
                
            print("   ↳ AI 소구점 도출 프롬프트 실행 중...")
            # 3. 프롬프트 작성 및 API 호출 (마스터 태그 통제 기능)
            tag_context = json.dumps(existing_tags, ensure_ascii=False)
            prompt = f"""당신은 능련된 퍼포먼스 마케터입니다. 업로드된 광고 영상/이미지를 분석하여, 타겟 고객을 설득하는 '핵심 마케팅 소구점(USP)'을 도출하고 태깅하세요.
            
[현재 시스템에 등록되어 관리 중인 태그 마스터 목록 (JSON)]
{tag_context}

[준수해야 할 작업 규칙]
1. 위의 '기존 태그 목록(tag_name, description)'을 유심히 읽어보고, 영상의 소구점이 위 목록에 있는 태그의 의미(description)와 일치한다면 **반드시 기존 태그 이름 그대로** 사용해야 합니다.
2. 만약 기존 태그로 표현하기 어려운 **완전히 새롭고 강력한 소구점**이라면 추가할 '신규 태그 이름'과 그 '태그의 설명(사유)'을 제안하십시오. (띄어쓰기 대신 언더바 사용. 예: 사용전후_비교)
3. 추출할 태그는 너무 많으면 데이터 분산이 일어납니다. 핵심 위주로 최대 3개까지만 도출하십시오.
4. 출력 형식은 반드시 아래와 같은 순수한 유효한 JSON 배열(Array) 형식이어야 합니다. 마크다운 백틱(```json)이나 다른 설명은 절대 넣지 마세요.
[
    {{"tag_name": "기존태그_또는_새태그1", "description": "해당 소구점 선택/생성 사유 간략히", "is_new": true/false}},
    ...
]
"""
            model = genai.GenerativeModel('gemini-2.5-flash')
            response = model.generate_content([uploaded_file, prompt])
            
            # 응답 전처리 및 Json 파싱
            result_text = response.text.replace("```json", "").replace("```", "").strip()
            tags_result = json.loads(result_text)
            print(f"🤖 Gemini 태깅 완료: {[tag['tag_name'] for tag in tags_result]}")
            
            # 4. DB 매핑 및 삽입 로직
            for tag_info in tags_result:
                tag_name = tag_info['tag_name']
                is_new = tag_info.get('is_new', True)
                
                # 로컬에 들고있던 기준 태그 목록과 맵핑 시도
                matching_tag = next((t for t in existing_tags if t['tag_name'] == tag_name), None)
                tag_id = None
                
                if matching_tag:
                    # 기존 태그 재활용
                    tag_id = matching_tag['tag_id']
                else:
                    # 마스터 태그 사전에 신규 Insert
                    new_tag_res = supabase.table('tags').insert({
                        "tag_name": tag_name,
                        "description": tag_info.get('description', ''),
                        "is_ai_generated": True
                    }).execute()
                    tag_id = new_tag_res.data[0]['tag_id']
                    
                    # 방금 추가된 태그를 기존 목록에 올려 바로 다음 연산에서 중복 추가 방지
                    existing_tags.append(new_tag_res.data[0]) 
                    print(f"   ✨ 신규 마스터 태그 시스템 등록됨: [{tag_name}]")
                
                # M:N 매핑 테이블(creative_tags)에 연결
                supabase.table('creative_tags').upsert({
                    "ad_id": ad_id,
                    "tag_id": tag_id,
                    "confidence_score": 1.0 # 필요시 차후 AI 예측 확률 값 연동
                }, on_conflict="ad_id,tag_id").execute()
            
            # 임시 파일들 정리
            genai.delete_file(uploaded_file.name)
            os.remove(tmp_filename)
            
            print(f"✅ [{ad_id}] 소재의 태그 매핑 DB 연동 완료!")
            
        except Exception as e:
            print(f"❌ 분석 실패 (AD_ID: {ad_id}): {e}")
            if os.path.exists(tmp_filename):
                os.remove(tmp_filename)

if __name__ == "__main__":
    analyze_and_tag_creatives()

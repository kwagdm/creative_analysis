-- Supabase 프로젝트의 [SQL Editor] 메뉴에 복사-붙여넣기 한 뒤 RUN 하시면 됩니다!

-- 1. ad_creatives (광고 소재 마스터)
CREATE TABLE IF NOT EXISTS public.ad_creatives (
    ad_id TEXT PRIMARY KEY,
    creative_url TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

-- 2. tags (★ 소구점 태그 사전 마스터)
CREATE TABLE IF NOT EXISTS public.tags (
    tag_id SERIAL PRIMARY KEY,
    tag_name TEXT UNIQUE NOT NULL,
    description TEXT,
    is_ai_generated BOOLEAN DEFAULT true,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

-- 3. creative_tags (소재별 태그 N:M 매핑)
CREATE TABLE IF NOT EXISTS public.creative_tags (
    ad_id TEXT REFERENCES public.ad_creatives(ad_id) ON DELETE CASCADE,
    tag_id INTEGER REFERENCES public.tags(tag_id) ON DELETE CASCADE,
    confidence_score FLOAT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL,
    PRIMARY KEY (ad_id, tag_id)
);

-- 4. daily_performance (Meta 일별 성과 로그)
CREATE TABLE IF NOT EXISTS public.daily_performance (
    id SERIAL PRIMARY KEY,
    date DATE NOT NULL,
    ad_id TEXT NOT NULL,
    ad_name TEXT,
    age TEXT,
    gender TEXT,
    results INTEGER DEFAULT 0,
    spend FLOAT DEFAULT 0,
    cpa FLOAT DEFAULT 0,
    impressions INTEGER DEFAULT 0,
    reach INTEGER DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL,
    UNIQUE(date, ad_id, age, gender) -- 중복일자/타겟 데이터 축적 방지
);

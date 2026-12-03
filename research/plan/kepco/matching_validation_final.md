# KEPCO-OSM 변전소 매칭 검증 최종 계획

> 작성일: 2026-04-03
> 성격: experiment-first — 일치율 수치를 먼저 확보하고, 결과에 따라 후속 파이프라인을 결정
> 통합 출처: matching_validation_plan.md (속성 정의), matching_validation_plan_v1.md (DB 수치/DDL), matching_validation_experiment_v1.md (실험 설계)

---

## 0. 동기

기존 plan은 "515개 이름 매칭 = 검증 완료"를 전제로 파이프라인을 설계했으나, 핵심 질문에 대한 답이 없다:

> **515개 이름 매칭 중, 실제로 같은 변전소인 것은 몇 개인가?**

이름이 같다고 같은 시설이 아닐 수 있다. 동명이명, 송전/배전 혼동, 1:N 모호 매칭 등의 문제가 있으며, 이 숫자를 모른 채 파이프라인을 짜는 것은 의미가 없다. **먼저 multi-attribute 일치율을 측정하고, 그 결과에 따라 연구 방향을 결정한다.**

### 핵심 발견 (plan 작성 전 확인)

**KEPCO `vol_1`은 전압이 아니라 잔여용량(kVA)이다.**
- `vol_1 = subst_capa - subst_pwr` 임을 데이터로 확인
- 따라서 KEPCO ↔ OSM 전압 직접 크로스체크는 **불가능**
- 검증 전략에서 전압 비교를 제외하고, 대안 속성으로 대체

---

## 1. 데이터 현황

### 1.1 KEPCO (`research.kepco_grid`)
| 항목 | 값 |
|------|------|
| 총 레코드 | 361만건 (주소-변전소 매핑) |
| 고유 변전소 | **681개** (`subst_nm` 기준) |
| SA(배전자동화) | 59개 → 실제 변전소 아님, **제외 대상** |
| 실질 검증 대상 | **622개** |

| 컬럼 | 의미 | 검증 활용 |
|------|------|-----------|
| `subst_nm` | 변전소명 | ★★★ 핵심 매칭키 |
| `subst_cd` | 변전소 코드 | ★ 고유 식별자 |
| `subst_capa` | 정격용량(kVA) | ★★ 용량 합리성 체크 |
| `addr_do` | 시도 | ★★★ 지역 크로스체크 |
| `mtr_no` | 주변압기 번호 | ★ 변압기 수 계산 |
| `dl_cd`/`dl_nm` | 배전선로 코드/명 | ★ feeder 수 계산 |
| ~~`vol_1`~~ | ~~전압~~ 잔여용량 | **사용 불가** |

### 1.2 OSM (`public.substation`)
| 항목 | 값 |
|------|------|
| 총 변전소 | **1,185개** |
| 이름 있는 것 | 817개 |
| distribution(배전) | 638개 (이름 있는 것 625개) |

| 컬럼 | 의미 | 검증 활용 |
|------|------|-----------|
| `name` | 변전소명 | ★★★ 핵심 매칭키 |
| `voltage` | 전압(V) | ★★ 타입 분류 (154000=배전, 345000=송전) |
| `sub_type` | 변전소 유형 | ★★ distribution/transmission/traction |
| `operator` | 운영자 | ★ "한국전력공사" 160건, NULL 628건 |
| `sido` | 시도 | ★★★ 지역 크로스체크 |
| `geom` | 좌표 | ★★★ 위치 GT 후보 |

### 1.3 현재까지 확인된 매칭률 (DB 쿼리 실측)

| 전략 | 매칭 수 | 매칭률 | 비고 |
|------|---------|--------|------|
| 이름만 | 515/681 | 75.6% | 1:N 중복, 오매칭 포함 |
| 이름 + distribution | 459/681 | 67.4% | transmission/traction 56건 제거 |
| 이름 + distribution + 시도 | 450/681 | 66.1% | 가장 보수적 |
| **SA 제외 기준 (622개 대상)** | **450/622** | **72.3%** | **실질 baseline** |

### 1.4 이미 발견된 문제

- **1:N 중복**: "시화"→7개, "울산"→7개, "안산"→5개, "계양"→4개, "상암"→4개
- **시도 불일치 82건**: 대부분 인접시도 경계 (서울-경기, 대구-경북, 세종-충남)
- **비distribution 매칭 56건**: transmission 30, 미분류 21, 기타 5

---

## 2. 실험 설계: 4단계 속성 크로스체크

### 실험 흐름

```
Exp-1: 이름 매칭 정밀 재현 (매칭 유형별 분류)
  ↓
Exp-2: sub_type 크로스체크 (배전 여부 판정)
  ↓
Exp-3: 시도 크로스체크 (지역 일치 판정)
  ↓
Exp-4: 종합 등급 부여 (A~F) + 의사결정 분기
```

### Exp-1: 이름 매칭 정밀 재현

**목적**: "515개"의 정확한 구성을 파악. 1:1 vs 1:N, exact vs contains 분리.

| 매칭 유형 | SQL 조건 | 성격 |
|-----------|----------|------|
| A. exact_suffix | `osm.name = kepco.subst_nm \|\| '변전소'` | 정확 매칭 |
| B. exact_space | `osm.name = kepco.subst_nm \|\| ' 변전소'` | 공백 포함 |
| C. contains | `osm.name LIKE '%' \|\| kepco.subst_nm \|\| '%'` AND NOT A/B | 부분 매칭 (오매칭 다수) |

**핵심 측정값**:
- exact_suffix 1:1 매칭 수 (중복 제외)
- exact_suffix 1:N 매칭 수 (동일 이름에 복수 OSM)
- contains 오매칭 후보 수

**위험 사례** (데이터로 확인됨):
- "시화" → {시화, 남시화, 동시화, 북시화, 서시화, 신시화, 중시화} 7개
- 이런 경우 exact_suffix 매칭은 "시화변전소" 1개에만 매칭되지만, contains는 7개에 매칭

### Exp-2: sub_type 크로스체크

**목적**: KEPCO 배전변전소가 OSM에서도 distribution인지 확인.

| OSM sub_type | 판정 |
|--------------|------|
| distribution | **Confirmed** — KEPCO 배전변전소와 일치 |
| distribution;traction | **Confirmed** — 배전+철도 겸용 |
| NULL / '' | **Probable** — 미분류, voltage=154000이면 Confirmed으로 승격 |
| transmission | **Suspect** — 오매칭 의심. voltage=345kV면 False |
| traction | **False** — 철도변전소 오매칭 |

**KEPCO에 전압 정보가 없으므로** OSM 측 속성으로만 판별:
- `subst_capa` 100k~200k + OSM voltage=154000 → 배전변전소 확실
- OSM voltage=345000 → 송전변전소일 수 있음 (오매칭 의심)

### Exp-3: 시도 크로스체크

**목적**: KEPCO `addr_do`와 OSM `sido` 일치 여부 확인.

**KEPCO 대표 시도 결정**: 1개 변전소가 복수 시도에 걸치는 경우 → 주소 수 최다 시도를 대표로 선정.

**인접 시도 쌍 정의** (경계 변전소 허용):
세종-충남, 세종-충북, 서울-경기, 대구-경북, 대전-충남, 광주-전남, 부산-경남, 울산-경남, 인천-경기

| 판정 | 조건 |
|------|------|
| **exact** | kepco_sido = osm_sido |
| **adjacent** | 인접 시도 쌍에 해당 |
| **mismatch** | 완전 불일치 → 오매칭 강력 의심 |

### Exp-4: 종합 등급 부여

| 등급 | 조건 | 신뢰도 |
|------|------|--------|
| **A (Confirmed)** | exact_suffix 1:1 + distribution + 시도 exact | 0.95 |
| **B (High)** | exact_suffix 1:1 + distribution + 시도 adjacent | 0.85 |
| **C (Probable)** | exact_suffix 1:1 + distribution + 시도 mismatch | 0.60 |
| **D (Ambiguous)** | exact_suffix 1:N (disambiguation 필요) | 0.50 |
| **E (Suspect)** | contains 매칭 or transmission/traction | 0.20 |
| **F (False)** | 시도 완전 불일치 + 타입 불일치 | 0.00 |

---

## 3. 평가 지표

### 3.1 매칭 품질 지표

| 지표 | 정의 | 목표 |
|------|------|------|
| **Confirmed Rate** | Grade A / 622 | > 60% |
| **Effective Match Rate** | (Grade A + B) / 622 | > 70% |
| **False Match Rate** | Grade F / 515 (기존 매칭) | < 5% |
| **1:N Ambiguity Rate** | Grade D / 515 | < 10% |

### 3.2 Ground Truth 검증 (표본)

| 항목 | 값 |
|------|------|
| 표본 크기 | 50개 (시도별 비례 층화추출) |
| GT 소스 | 카카오맵/네이버 "OO변전소" 검색 좌표 |
| 판정 기준 | OSM ↔ GT 거리 200m 이내 = 유효 |
| 목표 | 유효율 > 90% (OSM을 GT로 신뢰 가능) |

**표본 추출 전략**: Grade A 30개, Grade B 10개, Grade D 10개 (시도별 최소 1개)

---

## 4. 의사결정 분기

### 분기 1: Confirmed Rate >= 60%, False Match < 5%
→ **최선**: 이름 매칭 신뢰 가능
- Grade A+B를 확정 좌표로 사용
- Grade D는 시도+거리 disambiguation 후 편입
- 미매칭 + Grade E/F → 송전선 끝점 클러스터링(Stage 2)으로 이관
- 논문: "multi-attribute validation으로 X개(Y%)가 3중 일치 확인"

### 분기 2: Confirmed Rate 40~60%, False Match 5~15%
→ **보통**: 이름 매칭에 조건부 필터 필요
- Stage 1을 "이름 + distribution + 시도" 3중 조건으로 강화
- 기존 "75.6% 매칭률"은 "precision 미보정 수치"로 정정
- Grade C 이하 → Stage 2로 이관
- 논문: "이름 매칭 단독으로는 부족, 필터 적용 시 precision 향상"

### 분기 3: Confirmed Rate < 40% 또는 False Match >= 15%
→ **악화**: 이름 매칭 자체가 위험
- 이름 매칭을 "초기 후보 생성" 단계로 격하
- 모든 매칭에 송전선 끝점 거리 검증 필수 추가
- 연구 초점을 끝점 클러스터링 중심으로 전환
- paper_plan_v2.md 전면 개정 필요

---

## 5. 실행 SQL

### Exp-1: 이름 매칭 유형 분류

```sql
-- SA 제외 KEPCO 변전소 목록
WITH kepco AS (
  SELECT DISTINCT subst_nm, subst_cd,
    CASE WHEN subst_nm LIKE '%SA' OR subst_cd LIKE 'S%' THEN TRUE ELSE FALSE END as is_sa,
    (SELECT addr_do FROM research.kepco_grid g2 
     WHERE g2.subst_nm = g1.subst_nm 
     GROUP BY addr_do ORDER BY COUNT(*) DESC LIMIT 1) as kepco_sido,
    MAX(subst_capa) as subst_capa
  FROM research.kepco_grid g1
  GROUP BY subst_nm, subst_cd
),
-- 매칭 유형별 분류
matches AS (
  SELECT k.subst_nm, k.subst_cd, k.is_sa, k.kepco_sido, k.subst_capa,
    s.id as osm_id, s.name as osm_name, s.sub_type, s.voltage, s.sido as osm_sido,
    CASE 
      WHEN s.name = k.subst_nm || '변전소' THEN 'exact_suffix'
      WHEN s.name = k.subst_nm || ' 변전소' THEN 'exact_space'
      WHEN s.name LIKE '%' || k.subst_nm || '%' THEN 'contains'
    END as match_type
  FROM kepco k
  LEFT JOIN substation s ON (
    s.name = k.subst_nm || '변전소'
    OR s.name = k.subst_nm || ' 변전소'
    OR (s.name LIKE '%' || k.subst_nm || '%' AND length(k.subst_nm) >= 2)
  )
  WHERE k.is_sa = FALSE
)
SELECT match_type,
  COUNT(DISTINCT subst_nm) as kepco_count,
  COUNT(*) as total_pairs,
  COUNT(*) FILTER (WHERE sub_type = 'distribution') as distribution_count
FROM matches
GROUP BY match_type
ORDER BY match_type;
```

### Exp-2: sub_type 크로스체크

```sql
-- 매칭된 OSM 변전소의 sub_type 분포
SELECT s.sub_type, s.voltage, COUNT(*)
FROM substation s
WHERE s.name IN (
  SELECT DISTINCT subst_nm || '변전소' 
  FROM research.kepco_grid
  WHERE subst_nm NOT LIKE '%SA'
)
GROUP BY s.sub_type, s.voltage
ORDER BY COUNT(*) DESC;
```

### Exp-3: 시도 일치율

```sql
-- KEPCO 대표 시도 vs OSM 시도 비교
WITH kepco_sido AS (
  SELECT subst_nm,
    (SELECT addr_do FROM research.kepco_grid g2 
     WHERE g2.subst_nm = g1.subst_nm 
     GROUP BY addr_do ORDER BY COUNT(*) DESC LIMIT 1) as kepco_sido
  FROM (SELECT DISTINCT subst_nm FROM research.kepco_grid 
        WHERE subst_nm NOT LIKE '%SA') g1
),
matched AS (
  SELECT k.subst_nm, k.kepco_sido, s.sido as osm_sido
  FROM kepco_sido k
  JOIN substation s ON s.name = k.subst_nm || '변전소'
  WHERE s.sub_type = 'distribution'
)
SELECT 
  COUNT(*) as total,
  COUNT(*) FILTER (WHERE kepco_sido = osm_sido) as exact_match,
  COUNT(*) FILTER (WHERE kepco_sido != osm_sido) as mismatch
FROM matched;
```

### Exp-4: 종합 등급 부여

```sql
-- 전체 결과를 등급별로 집계 (Python 스크립트에서 실행)
-- Grade A: exact_suffix 1:1 + distribution + sido exact
-- Grade B: exact_suffix 1:1 + distribution + sido adjacent  
-- Grade C: exact_suffix 1:1 + distribution + sido mismatch
-- Grade D: exact_suffix 1:N
-- Grade E: contains or non-distribution
-- Grade F: sido mismatch + type mismatch
```

---

## 6. 결과 테이블 스키마

### `research.kepco_osm_match`

```sql
CREATE TABLE research.kepco_osm_match (
    id              SERIAL PRIMARY KEY,
    -- KEPCO 측
    subst_nm        TEXT NOT NULL,
    subst_cd        TEXT,
    subst_capa      NUMERIC,
    kepco_sido      TEXT,
    kepco_addr_cnt  INTEGER,
    is_sa           BOOLEAN DEFAULT FALSE,
    -- OSM 측
    osm_id          INTEGER,
    osm_name        TEXT,
    osm_sub_type    TEXT,
    osm_voltage     TEXT,
    osm_sido        TEXT,
    -- 매칭 결과
    match_type      TEXT,          -- exact_suffix / exact_space / contains / NULL
    match_grade     CHAR(1),       -- A / B / C / D / E / F / NULL(미매칭)
    confidence      NUMERIC(3,2),  -- 0.00 ~ 1.00
    sido_match      TEXT,          -- exact / adjacent / mismatch / NULL
    type_verdict    TEXT,          -- confirmed / probable / suspect / false / NULL
    -- 좌표 (확정 후)
    geom            GEOMETRY(POINT, 4326),
    -- 메타
    notes           TEXT,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_match_subst ON research.kepco_osm_match(subst_nm);
CREATE INDEX idx_match_grade ON research.kepco_osm_match(match_grade);
CREATE INDEX idx_match_geom ON research.kepco_osm_match USING GIST(geom);
```

---

## 7. 산출물

| 단계 | 산출물 | 형식 | 용도 |
|------|--------|------|------|
| Exp-1 | 이름 매칭 유형별 분포 | 콘솔 출력 | 내부 분석 |
| Exp-2 | sub_type 판정 결과 | CSV + DB | 내부 분석 |
| Exp-3 | 시도 일치율 | CSV + DB | 내부 분석 |
| Exp-4 | **등급별 카운트 테이블** | CSV + DB | **논문 Table 1** |
| GT | 50개 샘플 거리 검증 | CSV | 논문 본문/Appendix |
| 분기판정 | 의사결정 기록 | MD | plan 후속 버전 |
| 시각화 | 등급별 공간 분포 지도 | PNG | 논문 Figure 후보 |

### 논문 Table 1 (예상 형태)

```
Table 1: Multi-attribute validation of KEPCO-OSM name matching (n=622)

Grade | Criteria                          | Count |    %  | Confidence
------+-----------------------------------+-------+-------+-----------
  A   | name + distribution + sido exact  |  ???  |  ???  |   0.95
  B   | name + distribution + sido adj.   |  ???  |  ???  |   0.85
  C   | name + distribution + sido miss.  |  ???  |  ???  |   0.60
  D   | name 1:N ambiguous                |  ???  |  ???  |   0.50
  E   | contains / non-distribution       |  ???  |  ???  |   0.20
  F   | type + sido both mismatch         |  ???  |  ???  |   0.00
  -   | No OSM match found                |  ???  |  ???  |    -
------+-----------------------------------+-------+-------+-----------
Total |                                   |  622  | 100%  |
```

---

## 8. 실행 일정

| 순서 | 작업 | 방법 | 소요 |
|------|------|------|------|
| 1 | DDL 생성 (`kepco_osm_match`) | SQL | 1분 |
| 2 | Exp-1~3 실행 | SQL/Python | 30분 |
| 3 | Exp-4 등급 집계 | Python | 30분 |
| 4 | 결과 해석 + 분기 판정 | 수동 | 15분 |
| 5 | GT 50개 샘플 추출 | SQL | 10분 |
| 6 | GT 좌표 수집 (카카오맵) | 수동 | 2~3시간 |
| 7 | GT 검증 + 최종 수치 확정 | Python | 30분 |
| **합계** | | | **~4~5시간** |

**Day 1**: 순서 1~4 (등급 부여 + 분기 판정) — SQL만으로 즉시 실행 가능
**Day 2**: 순서 5~7 (GT 검증) — 카카오맵 수동 작업 포함

---

## 9. 성공 기준

이 실험이 완료되려면 아래 4가지가 모두 충족되어야 한다:

1. **숫자가 나온다**: 622개 각각에 등급(A~F)이 매겨진다
2. **분기가 결정된다**: 3개 시나리오 중 하나가 선택된다
3. **논문 Table 1이 작성된다**: 등급별 카운트가 확정된다
4. **paper_plan에 반영된다**: 검증 결과를 기반으로 Stage 1 정의가 수정된다

---

## 10. 후속 작업 (분기 판정 이후)

분기 결과에 따라 아래 파이프라인 단계를 설계한다. **분기 판정 전에는 착수하지 않는다.**

| 단계 | 작업 | 선행조건 |
|------|------|----------|
| Stage 2 | 1:N disambiguation (시도+거리) | Exp-4 Grade D 목록 |
| Stage 3 | 타입 완화 매칭 (transmission 허용) | Stage 2 미매칭 목록 |
| Stage 4 | 송전선 끝점 클러스터링 | Stage 3 미매칭 목록 |
| Stage 5 | 주소 centroid fallback (도서지역) | Stage 4 미매칭 목록 |
| 최종 | `kepco_osm_match` 좌표 확정 + 논문 반영 | 전체 완료 |

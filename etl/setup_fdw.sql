-- Energy Hub FDW 설정
-- demand-postgres (sdb:5433) + pv-data-postgres (sdc:5436) 외래 테이블 매핑
--
-- 실행: docker exec -i energy-hub-db psql -U energy_user -d energy_hub \
--         -v demand_pw="$DEMAND_DB_PASSWORD" -v pv_pw="$PV_DATA_DB_PASSWORD" < etl/setup_fdw.sql
-- 비밀번호는 .env 값을 psql 변수로 주입한다. 이 파일에 평문을 적지 않는다.
\if :{?demand_pw} \else \echo 'demand_pw 변수 필요 (-v demand_pw=...)' \quit \endif
\if :{?pv_pw} \else \echo 'pv_pw 변수 필요 (-v pv_pw=...)' \quit \endif
SELECT set_config('fdw.demand_pw', :'demand_pw', false), set_config('fdw.pv_pw', :'pv_pw', false) \gset

-- ══════════════════════════════════════════════════════════════
-- 1. demand-postgres (sdb) 연결
-- ══════════════════════════════════════════════════════════════
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_foreign_server WHERE srvname = 'demand_server') THEN
        -- Docker 내부 네트워크 (weather-pipeline_prefect-new) 경유
        EXECUTE $sql$
            CREATE SERVER demand_server
                FOREIGN DATA WRAPPER postgres_fdw
                OPTIONS (
                    host 'demand-postgres',
                    port '5432',
                    dbname 'demand'
                )
        $sql$;
        RAISE NOTICE 'demand_server 생성 완료';
    ELSE
        RAISE NOTICE 'demand_server 이미 존재';
    END IF;
END $$;

-- 사용자 매핑
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_user_mappings
        WHERE srvname = 'demand_server' AND usename = current_user
    ) THEN
        EXECUTE format(
            'CREATE USER MAPPING FOR %I SERVER demand_server OPTIONS (user ''demand'', password %L)',
            current_user, current_setting('fdw.demand_pw')
        );
        RAISE NOTICE 'demand_server 사용자 매핑 완료';
    ELSE
        RAISE NOTICE 'demand_server 사용자 매핑 이미 존재';
    END IF;
END $$;

-- 외래 테이블 가져오기 (기존 테이블 있으면 스킵)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'demand_5min' AND table_type = 'FOREIGN') THEN
        IMPORT FOREIGN SCHEMA public
            LIMIT TO (demand_5min, demand_weather_1h, heat_demand, heat_demand_location)
            FROM SERVER demand_server
            INTO public;
        RAISE NOTICE 'demand 외래 테이블 4개 매핑 완료';
    ELSE
        RAISE NOTICE 'demand 외래 테이블 이미 존재';
    END IF;
END $$;

-- 제주 수급 5분(jeju_supply_demand): 옛 로컬 테이블(jeju_supply_demand_local_bak로 백업)에서
-- demand-postgres FDW로 전환 — Energy-Data-pipeline의 jeju-supply-demand-db-sync(10분)가 적재.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'jeju_supply_demand' AND table_type = 'FOREIGN') THEN
        IMPORT FOREIGN SCHEMA public
            LIMIT TO (jeju_supply_demand)
            FROM SERVER demand_server
            INTO public;
        RAISE NOTICE '제주 수급 외래 테이블 매핑 완료';
    ELSE
        RAISE NOTICE '제주 수급 외래 테이블 이미 존재';
    END IF;
END $$;

-- ══════════════════════════════════════════════════════════════
-- 2. pv-data-postgres (sdc) 연결
-- ══════════════════════════════════════════════════════════════
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_foreign_server WHERE srvname = 'pv_data_server') THEN
        -- Docker 내부 네트워크 (pv-pipeline-network) 경유
        EXECUTE $sql$
            CREATE SERVER pv_data_server
                FOREIGN DATA WRAPPER postgres_fdw
                OPTIONS (
                    host 'pv-data-postgres',
                    port '5432',
                    dbname 'pv'
                )
        $sql$;
        RAISE NOTICE 'pv_data_server 생성 완료';
    ELSE
        RAISE NOTICE 'pv_data_server 이미 존재';
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_user_mappings
        WHERE srvname = 'pv_data_server' AND usename = current_user
    ) THEN
        EXECUTE format(
            'CREATE USER MAPPING FOR %I SERVER pv_data_server OPTIONS (user ''pv'', password %L)',
            current_user, current_setting('fdw.pv_pw')
        );
        RAISE NOTICE 'pv_data_server 사용자 매핑 완료';
    ELSE
        RAISE NOTICE 'pv_data_server 사용자 매핑 이미 존재';
    END IF;
END $$;

-- pv 신규 코어로 전환(pv 스키마 리팩터 P5): plants(마스터) + v_generation_hourly(시계열 노출 뷰).
-- 구 테이블(nambu_generation/namdong_generation/*_plants/wind_*) 직접 import 폐지.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'v_generation_hourly' AND table_type = 'FOREIGN') THEN
        IMPORT FOREIGN SCHEMA public
            LIMIT TO (plants, v_generation_hourly)
            FROM SERVER pv_data_server
            INTO public;
        RAISE NOTICE 'pv 코어 외래 테이블(plants, v_generation_hourly) 매핑 완료';
    ELSE
        RAISE NOTICE 'pv 코어 외래 테이블 이미 존재';
    END IF;
END $$;

-- 구 외래 테이블 정리(신규 코어로 전환됨). 매핑만 제거(원격 데이터는 무관).
DROP FOREIGN TABLE IF EXISTS nambu_generation;
DROP FOREIGN TABLE IF EXISTS nambu_plants;
DROP FOREIGN TABLE IF EXISTS namdong_generation;
DROP FOREIGN TABLE IF EXISTS namdong_plants;
DROP FOREIGN TABLE IF EXISTS wind_hangyoung;
DROP FOREIGN TABLE IF EXISTS wind_namdong;
DROP FOREIGN TABLE IF EXISTS wind_seobu;

-- ── SMP 외래 테이블 (제주 디지털 트윈용, pv_data_server) ──
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'smp_hourly' AND table_type = 'FOREIGN') THEN
        IMPORT FOREIGN SCHEMA public
            LIMIT TO (smp_hourly, smp_realtime_jeju, smp_weighted_avg)
            FROM SERVER pv_data_server
            INTO public;
        RAISE NOTICE 'SMP 외래 테이블 3개 매핑 완료';
    ELSE
        RAISE NOTICE 'SMP 외래 테이블 이미 존재';
    END IF;
END $$;

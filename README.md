# 🗄 DB-Benchmark-Service — PostgreSQL vs TimescaleDB vs MySQL

> **암호화폐 거래소 체결 데이터** 환경에서 세 가지 DB의 시계열 조회 성능을 단계별로 비교 실험한 프로젝트입니다.
> "시계열 데이터에 PostgreSQL만 쓰는 게 맞는지, TimescaleDB를 써야 하는지, 둘 다 써야 하는지"를 코드와 수치로 검증합니다.

---

## 👨‍💻 Developer

| jeonggu.kim<br />(김정현) |
|:---:|
| <a href="https://github.com/dev-jeonggu"> <img src="https://avatars.githubusercontent.com/dev-jeonggu" width=100px alt="_"/> </a> |
| <a href="https://github.com/dev-jeonggu">@dev-jeonggu</a> |

---

## 🛠 Stack

![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-336791?style=flat-square&logo=postgresql&logoColor=white)
![TimescaleDB](https://img.shields.io/badge/TimescaleDB-pg16-FDB515?style=flat-square&logo=timescale&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-8.0-4479A1?style=flat-square&logo=mysql&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?style=flat-square&logo=docker&logoColor=white)
![JMeter](https://img.shields.io/badge/JMeter-5.x-D22128?style=flat-square&logo=apachejmeter&logoColor=white)

---

### 시스템 요구사항

| 항목 | 버전 | 설명 |
|------|------|------|
| **Docker** | 20.10+ | 3개 DB 컨테이너 구동 |
| **Python** | 3.11+ | 더미 데이터 생성 및 쓰기 벤치마크 |
| **JMeter** | 5.x | 조회 시나리오 부하 테스트 |
| **메모리** | 8GB+ | 3개 컨테이너 동시 실행 시 |
| **디스크** | 30GB+ | medium 스케일 3개 DB 합산 |

---

## 🗺 아키텍처 비교 구조

```
범용 RDB            → PostgreSQL 16    인덱스 직접 설계, 검증된 범용성
시계열 특화 확장    → TimescaleDB      PG 위에서 hypertable 자동 파티셔닝
이기종 엔진 비교    → MySQL 8.0        InnoDB, 별도 엔진으로 비교 기준선 역할
```

| DB | 포트 | 핵심 특성 |
|----|------|---------|
| **PostgreSQL 16** | 5432 | 범용 RDB, 복합 인덱스로 시계열 최적화 |
| **TimescaleDB (pg16)** | 5433 | PostgreSQL 확장 — 청크(7일) 자동 파티셔닝, 최신 청크 메모리 상주 |
| **MySQL 8.0** | 3306 | InnoDB 엔진, 인라인 ENUM, DATETIME(3) |

---

## 📁 프로젝트 구조

```
db-benchmark-service/
├── docker-compose.yml
│
├── sql/
│   ├── pg/
│   │   └── 01_schema.sql        # PostgreSQL DDL — 컨테이너 기동 시 자동 실행
│   ├── timescale/
│   │   └── 01_schema.sql        # TimescaleDB DDL + create_hypertable() 선언
│   ├── mysql/
│   │   └── 01_schema.sql        # MySQL DDL — 예약어 백틱 처리 포함
│   └── add_indexes.sql          # 심화 테스트용 인덱스 추가 / 롤백 스크립트
│
├── scripts/
│   └── generate_data.py         # 더미 데이터 생성 + S5~S7 쓰기 벤치마크
│                                 # --db all | postgres | timescale | mysql
└── docs/
    └── jmeter_guide.md          # JMeter S1~S4 조회 시나리오 상세 가이드
```

---

## 🚀 실행 방법

### 1. 컨테이너 실행

```bash
docker compose up -d
docker compose ps    # healthy 상태 확인
```

### 2. Python 의존성 설치

```bash
pip install -r requirements.txt
```

### 3. 더미 데이터 생성

```bash
# 소규모: 거래소 2개 × 코인 5쌍 — trades 100만 / tickers 20만 / candles 30만
python scripts/generate_data.py --scale small --db all

# 중규모: 거래소 3개 × 코인 10쌍 — trades 1000만 / tickers 200만 / candles 300만
python scripts/generate_data.py --scale medium --db all

# DB 개별 지정
python scripts/generate_data.py --scale small --db timescale
```

### 4. 데이터 확인

```bash
# PostgreSQL
docker exec bench_postgres psql -U bench -d bench_db \
  -c "SELECT COUNT(*) FROM trades; SELECT COUNT(*) FROM tickers; SELECT COUNT(*) FROM candles;"

# TimescaleDB — 청크 현황 포함
docker exec bench_timescale psql -U bench -d bench_db \
  -c "SELECT chunk_name, range_start::date, range_end::date \
      FROM timescaledb_information.chunks \
      WHERE hypertable_name='trades' ORDER BY range_start DESC LIMIT 5;"

# MySQL
docker exec bench_mysql mysql -ubench -pbench1234 bench_db \
  -e "SELECT COUNT(*) FROM trades; SELECT COUNT(*) FROM tickers; SELECT COUNT(*) FROM candles;"
```

### 5. 인덱스 추가 (심화 테스트)

```bash
# PostgreSQL / TimescaleDB
docker exec -i bench_postgres psql -U bench -d bench_db < sql/add_indexes.sql
docker exec -i bench_timescale psql -U bench -d bench_db < sql/add_indexes.sql

# MySQL (add_indexes.sql 내 MySQL 주석 해제 후 실행)
docker exec -i bench_mysql mysql -ubench -pbench1234 bench_db < sql/add_indexes.sql
```

### 6. 쓰기 벤치마크

```bash
python scripts/generate_data.py --scale small --db all --benchmark-write   # S5/S6 INSERT TPS
python scripts/generate_data.py --scale small --db all --benchmark-update  # S7 UPDATE TPS
```

### 7. 컨테이너 초기화 (스케일 전환 시)

```bash
docker compose down -v && docker compose up -d
```

---

## 📊 벤치마크 환경

| 항목 | 사양 |
|------|------|
| **읽기 도구** | `generate_data.py --benchmark-read` — Python wall-clock, 워밍업 3회 후 10회 측정 평균 |
| **쓰기 도구** | `generate_data.py --benchmark-write/update` — 50스레드 × 30초, 스레드별 독립 연결 |
| **데이터 범위** | 2024-04-14 ~ 2025-04-13 (1년치 시계열, Poisson 분포, seed=42) |
| **small 스케일** | 거래소 2개 × 코인 5쌍 / trades 100만 / tickers 20만 / candles 30만 |
| **medium 스케일** | 거래소 3개 × 코인 10쌍 / trades 1000만 / tickers 200만 / candles 300만 |
| **TimescaleDB 청크 간격** | trades·candles 7일 / tickers 1일 |
| **PostgreSQL** | 16 (Docker, `shared_buffers=512MB`) |
| **TimescaleDB** | 2.15.3-pg16 (Docker, `shared_buffers=512MB`) |
| **MySQL** | 8.0 (Docker, `innodb_buffer_pool=512MB`) |
| **S2 쿼리 기준** | `timestamp BETWEEN '2025-01-15 10:00:00+00' AND '2025-01-15 11:00:00+00'` (고정 범위) |

> ℹ️ **측정 방식**: Python psycopg2/mysql.connector `execute() + fetchall()` 전체 왕복 시간. EXPLAIN ANALYZE의 `Execution Time`(DB 내부 시간)보다 Python 오버헤드가 포함되어 절대값이 크지만, **세 DB 간 상대 비교에서는 동일 조건** 적용.  
> ℹ️ **TimescaleDB Planning Time**: EXPLAIN ANALYZE 로 추가 측정해 exec / plan 분리 표기. Prepared Statement 환경에서는 plan 비용 반복 발생 안 함.  
> ⚠️ **측정 한계**: 단일 연결 / warm cache 기준이므로 동시 부하(커넥션 경합, Lock 대기) 환경과 다를 수 있음.

---

## 🔬 조회 시나리오 정의

| ID | 설명 | 핵심 쿼리 패턴 |
|----|------|--------------|
| **S1** | 특정 거래소+코인 최신 체결 20건 | `ORDER BY timestamp DESC LIMIT 20` |
| **S2** | 특정 거래소+코인 날짜 범위 체결 | `timestamp BETWEEN ... ORDER BY timestamp DESC` |
| **S3** | 1시간봉 캔들 최근 200개 | PK `(exchange, base, quote, timeframe, timestamp)` 활용 |
| **S4** | 전체 거래소 특정 코인 현재가 스냅샷 | PG `DISTINCT ON` / MySQL 서브쿼리 |

---

## ⏱ TimescaleDB — Hypertable 벤치마크

> **전략**: PostgreSQL 위에서 `create_hypertable()` 선언만으로 시간 기반 자동 파티셔닝.
> 별도 인덱스 없이도 최신 데이터 조회가 빠른 이유를 수치로 확인.

### Hypertable 구조 (trades, 7일 청크)

```
chunk_53: 2025-04-10 ~ 2025-04-17  [2.4 MB] ← ORDER BY timestamp DESC 시 첫 번째 읽는 청크
chunk_52: 2025-04-03 ~ 2025-04-10  [4.7 MB]
chunk_51: 2025-03-27 ~ 2025-04-03  [4.7 MB]
...
chunk_01: 2024-04-14 ~ 2024-04-21  [4.7 MB]
총 53개 청크 (100만 건, 1년치)
```

### S1 실행 계획 — 실행시간은 빠르지만 Planning Time 주의

```
Custom Scan (ChunkAppend) on trades
  → chunk_53만 실제 실행 (LIMIT 20 충족 즉시 종료)
  → chunk_52 ~ chunk_01: never executed
  → 각 청크에 timestamp_idx 자동 생성됨 → Index Scan Backward 사용
Planning Time: 10.2 ms   ← 53개 청크 목록을 매번 플래너가 순회
Execution Time:  0.21 ms
─────────────────────────────
실제 응답시간 (ad-hoc):  ~10.4 ms  (PostgreSQL 인덱스 없음: 24 ms)
```

> 🚨 **Planning Time 함정**: EXPLAIN ANALYZE 결과의 `Execution Time`에는 Planning Time이 **포함되지 않습니다**.  
> 애플리케이션이 실제로 경험하는 응답시간은 `Planning + Execution`입니다.  
> - **Ad-hoc 쿼리 / 새 커넥션마다**: Planning Time 매번 발생  
> - **Prepared Statement + 세션 유지**: 플랜이 캐시되어 이후 호출에서 Planning ~0ms  
> 아래 표의 `exec` 값은 엔진 성능 비교용, `+plan` 값이 실제 응답에 추가됩니다.

### Small Scale 결과 (100만 건)

**인덱스 없음**

| 시나리오 | exec | +plan | 합계(ad-hoc) | 비고 |
|---------|:----:|:-----:|:-----------:|------|
| **S1** 최신 20건 | 0.21 ms | +10 ms | ~10 ms | ChunkAppend — 최신 청크만 읽음 |
| **S2** 범위 조회 | 0.07 ms | +1.6 ms | ~1.7 ms | 해당 날짜 범위 청크만 스캔 |
| **S3** 캔들 200개 | 0.27 ms | +10.6 ms | ~11 ms | PK 기반 청크 스캔 |
| **S4** 현재가 스냅샷 | 100 ms | +52 ms | ~152 ms | 청크 전체 Seq Scan — 파티셔닝 미활용 |

**인덱스 추가 후** (`idx_trades_exc_sym_qs_ts`, `idx_tickers_exc_sym_ts`)

| 시나리오 | exec | +plan | 합계(ad-hoc) | 개선율(exec 기준) |
|---------|:----:|:-----:|:-----------:|:---:|
| **S1** 최신 20건 | 0.22 ms | +12 ms | ~12 ms | 유사 |
| **S2** 범위 조회 | 0.025 ms | +1.8 ms | ~1.8 ms | 2.8x |
| **S3** 캔들 200개 | 0.26 ms | +10.7 ms | ~11 ms | — |
| **S4** 현재가 스냅샷 | **16 ms** | +71 ms | ~87 ms | **6.3x** |

> 💡 **S4 인사이트**: exec 기준으로는 PG(89ms) 대비 TS(16ms)가 5.6x 빠름. 그러나 ad-hoc 응답시간으로는 TS(87ms) ≈ PG(89ms). Prepared Statement 사용 시 TS(~16ms)가 PG(89ms)보다 5배 빠름.

### Medium Scale 결과 (1000만 건)

> 수치 = Python wall-clock avg(10회). TS는 `EXPLAIN ANALYZE`로 exec/plan 추가 분리.

**인덱스 없음**

| 시나리오 | Python avg | exec (EXPLAIN) | +plan | ad-hoc 합계 |
|---------|:----------:|:--------------:|:-----:|:-----------:|
| **S1** 최신 20건 | 1.28 ms | 0.28 ms | +1.27 ms | ~1.55 ms |
| **S2** 범위 조회 | 0.42 ms | 0.25 ms | +0.18 ms | ~0.43 ms |
| **S3** 캔들 200개 | 2.50 ms | 0.25 ms | +2.35 ms | ~2.60 ms |
| **S4** 현재가 스냅샷 | 993 ms | 1,019 ms | +11.5 ms | ~1,030 ms |

**인덱스 추가 후**

| 시나리오 | Python avg | exec (EXPLAIN) | +plan | ad-hoc 합계 | 개선율(Python avg) |
|---------|:----------:|:--------------:|:-----:|:-----------:|:-----------------:|
| **S1** 최신 20건 | 1.79 ms | 0.14 ms | +1.64 ms | ~1.78 ms | — |
| **S2** 범위 조회 | **0.40 ms** | 0.04 ms | +0.15 ms | ~0.19 ms | ~1.1x |
| **S3** 캔들 200개 | 2.07 ms | 0.17 ms | +1.16 ms | ~1.33 ms | ~1.2x |
| **S4** 현재가 스냅샷 | **49 ms** | 32.24 ms | +17.2 ms | ~49.5 ms | **20x** |

> 💡 **Medium S4**: Python avg 기준 TS(49ms) < MySQL(219ms) < PG(546ms). Prepared Statement 환경은 plan 비용 소멸 → TS exec(32ms)로 격차 더 커짐.  
> 💡 **S4 no-index**: TS(993ms)가 PG(511ms)보다 **2배 느림** — 53개 청크 전체 Seq Scan이 파티셔닝 이점을 상쇄. 인덱스 없는 full-scan 쿼리에서는 TS 불리.

---

## 🐘 PostgreSQL 16 — 벤치마크

> **전략**: 범용 RDB. `(exchange, base_symbol, quote_symbol, timestamp DESC)` 복합 인덱스로 시계열 최적화.

### Small Scale 결과 (100만 건)

**인덱스 없음**

| 시나리오 | 결과 | 실행 계획 |
|---------|------|---------|
| **S1** 최신 20건 | 24 ms | Parallel Seq Scan → Sort → LIMIT |
| **S2** 범위 조회 | 17 ms | Parallel Seq Scan → Sort |
| **S3** 캔들 200개 | 0.08 ms | Index Scan Backward (candles_pkey) |
| **S4** 현재가 스냅샷 | 90 ms | Seq Scan → Sort (DISTINCT ON) |

**인덱스 추가 후**

| 시나리오 | 결과 | 개선율 | 실행 계획 |
|---------|------|-------|---------|
| **S1** 최신 20건 | **0.05 ms** | **480x** | Index Scan using `idx_trades_exc_sym_qs_ts` |
| **S2** 범위 조회 | **0.06 ms** | **283x** | Index Scan (범위 조건 + 복합 인덱스 완전 매칭) |
| **S3** 캔들 200개 | 0.09 ms | — | PK 유지 (이미 최적) |
| **S4** 현재가 스냅샷 | 89 ms | — | Seq Scan 유지 (인덱스 키 순서 불일치) |

### Medium Scale 결과 (1000만 건)

> 수치 = Python wall-clock avg(10회)

**인덱스 없음**

| 시나리오 | 결과 | small 대비 |
|---------|------|---------|
| **S1** 최신 20건 | 189.5 ms | ~7.9x 증가 |
| **S2** 범위 조회 | 165.9 ms | ~9.8x 증가 |
| **S3** 캔들 200개 | 0.59 ms | ~동일 (PK scan) |
| **S4** 현재가 스냅샷 | 511 ms | ~5.7x 증가 |

**인덱스 추가 후**

| 시나리오 | 결과 | 개선율 |
|---------|------|-------|
| **S1** 최신 20건 | **0.22 ms** | **~860x** |
| **S2** 범위 조회 | **0.27 ms** | **~614x** |
| **S3** 캔들 200개 | 0.60 ms | — (PK 유지) |
| **S4** 현재가 스냅샷 | 546 ms | — (Seq Scan 유지) |

> 💡 **인사이트**: 인덱스 추가 후 S1/S2는 데이터 10배 증가에도 sub-ms 유지 (B-tree O(log n)). S4는 `DISTINCT ON (exchange, quote_symbol)` 특성상 인덱스 키 순서와 불일치 → Seq Scan 고착.  
> ℹ️ **측정 차이**: Python wall-clock 방식으로 이전 EXPLAIN ANALYZE 수치와 절대값 다름. 상대 비교 유효.

---

## 🐬 MySQL 8.0 — 벤치마크

> **전략**: InnoDB 엔진. `DATETIME(3)`, 인라인 ENUM, VARCHAR. 예약어 컬럼 백틱 처리 필수.

### Small Scale 결과 (100만 건)

**인덱스 없음**

| 시나리오 | 결과 | 실행 계획 |
|---------|------|---------|
| **S1** 최신 20건 | 119 ms | PRIMARY partial scan + Using filesort |
| **S2** 범위 조회 | 120 ms | PRIMARY partial scan + Using filesort |
| **S3** 캔들 200개 | 0.11 ms | Backward index scan using PRIMARY |
| **S4** 현재가 스냅샷 | 37 ms | Covering index scan + GROUP BY + Nested Loop |

**인덱스 추가 후**

| 시나리오 | 결과 | 개선율 |
|---------|------|-------|
| **S1** 최신 20건 | **0.25 ms** | **476x** |
| **S2** 범위 조회 | **0.05 ms** | **2,400x** |
| **S3** 캔들 200개 | 0.11 ms | — |
| **S4** 현재가 스냅샷 | 31 ms | — |

### Medium Scale 결과 (1000만 건)

> 수치 = Python wall-clock avg(10회)

**인덱스 없음**

| 시나리오 | 결과 | small 대비 |
|---------|------|---------|
| **S1** 최신 20건 | 837.7 ms | ~7.0x 증가 |
| **S2** 범위 조회 | 919.2 ms | ~7.7x 증가 |
| **S3** 캔들 200개 | 1.03 ms | ~동일 (PK scan) |
| **S4** 현재가 스냅샷 | 214.6 ms | ~5.8x 증가 |

**인덱스 추가 후**

| 시나리오 | 결과 | 개선율 |
|---------|------|-------|
| **S1** 최신 20건 | **0.56 ms** | **~1,496x** |
| **S2** 범위 조회 | **0.49 ms** | **~1,876x** |
| **S3** 캔들 200개 | 1.00 ms | — (PK 유지) |
| **S4** 현재가 스냅샷 | 218.9 ms | — |

> 💡 **S4 no-index 변화**: 이전 측정(448ms) → 현재(215ms). `innodb_buffer_pool=512MB` 조건이 세 DB 동일해진 후 PG(511ms)보다 MySQL이 빠른 역전 발생. 이전 측정은 PG shared_buffers=128MB 조건으로 불공정했음.  
> ⚠️ **주의사항**: `change`, `open`, `close`, `timestamp`는 MySQL 8.0 예약어. DDL과 INSERT SQL 모두 백틱 처리 필수. 미처리 시 `ERROR 1064` 발생 (실제 오류 경험).

---

## 📈 전체 비교 — Small Scale (100만 건)

> TS 수치는 `exec (+plan)` 형식. `exec` = DB 엔진 순수 실행시간, `+plan` = 쿼리 플랜 수립 비용 (Prepared Statement 환경에서는 plan 반복 발생 안 함).

### 인덱스 없음

| 시나리오 | PostgreSQL | TimescaleDB | MySQL |
|---------|:---------:|:-----------:|:-----:|
| **S1** 최신 20건 | 24 ms | **0.21 ms** (+10 ms) ⭐ | 119 ms |
| **S2** 범위 조회 | 17 ms | **0.07 ms** (+1.6 ms) ⭐ | 120 ms |
| **S3** 캔들 200개 | **0.08 ms** ⭐ | 0.27 ms (+10.6 ms) | 0.11 ms |
| **S4** 현재가 스냅샷 | **90 ms** ⭐ | 100 ms (+52 ms) | 37 ms |

### 인덱스 있음

| 시나리오 | PostgreSQL | TimescaleDB | MySQL |
|---------|:---------:|:-----------:|:-----:|
| **S1** 최신 20건 | **0.05 ms** ⭐ | 0.22 ms (+12 ms) | 0.25 ms |
| **S2** 범위 조회 | 0.06 ms | **0.025 ms** (+1.8 ms) ⭐ | 0.05 ms |
| **S3** 캔들 200개 | **0.09 ms** ⭐ | 0.26 ms (+10.7 ms) | 0.11 ms |
| **S4** 현재가 스냅샷 | 89 ms | **16 ms** (+71 ms) ⭐ | 31 ms |

> 💡 **S4 해석**: exec 기준 TS(16ms) > MySQL(31ms) > PG(89ms). 단, ad-hoc 총 응답시간은 TS(87ms) ≈ PG(89ms) > MySQL(31ms). Prepared Statement 사용 시 TS가 압도적.

---

## 📈 전체 비교 — Medium Scale (1000만 건)

> 수치 = Python wall-clock avg(10회). TS는 `(Python avg) [exec+plan]` 형식으로 병기.

### 인덱스 없음

| 시나리오 | PostgreSQL | TimescaleDB | MySQL |
|---------|:---------:|:-----------:|:-----:|
| **S1** 최신 20건 | 189.5 ms | **1.28 ms** [0.28+1.27] ⭐ | 837.7 ms |
| **S2** 범위 조회 | 165.9 ms | **0.42 ms** [0.25+0.18] ⭐ | 919.2 ms |
| **S3** 캔들 200개 | **0.59 ms** ⭐ | 2.50 ms [0.25+2.35] | 1.03 ms |
| **S4** 현재가 스냅샷 | 511 ms | 993 ms [1019+11.5] | **215 ms** ⭐ |

> 💡 **S4 no-index 역전**: 메모리 균등화(모두 512MB) 이후 MySQL(215ms)이 PG(511ms)보다 빠름. 이전 측정은 PG 128MB / MySQL 512MB 불균형 조건이었음.  
> ⚠️ **TS S4 no-index**: Python avg 993ms, ad-hoc 1,030ms — 53개 청크 전체 Seq Scan으로 PG 대비 **2배 느림**. 인덱스 없는 full-scan 쿼리에서는 파티셔닝이 역효과.

### 인덱스 있음

| 시나리오 | PostgreSQL | TimescaleDB | MySQL |
|---------|:---------:|:-----------:|:-----:|
| **S1** 최신 20건 | **0.22 ms** ⭐ | 1.79 ms [0.14+1.64] | 0.56 ms |
| **S2** 범위 조회 | 0.27 ms | **0.40 ms** [0.04+0.15] | 0.49 ms |
| **S3** 캔들 200개 | **0.60 ms** ⭐ | 2.07 ms [0.17+1.16] | 1.00 ms |
| **S4** 현재가 스냅샷 | 546 ms | **49 ms** [32+17] ⭐ | 219 ms |

> 💡 **S1 인덱스 후**: PG(0.22ms)가 TS Python avg(1.79ms)보다 빠름. 단, TS exec 단독(0.14ms)은 DB 내부가 더 빠름 — 차이는 planning time(1.64ms).  
> 💡 **S4 인덱스 후**: TS(49ms) < MySQL(219ms) < PG(546ms). Prepared Statement 환경 TS exec(32ms)는 격차 더 커짐.  
> 💡 **CONCURRENTLY 제약**: hypertable은 `CREATE INDEX CONCURRENTLY` 미지원 → 블로킹 `CREATE INDEX` 사용. 운영 환경에서는 유지보수 윈도우 필요.

---

## 🔬 DB별 실행 계획 차이

### S1 — 3가지 접근 방식 비교

```sql
-- 공통 쿼리
SELECT * FROM trades
WHERE exchange='upbit' AND base_symbol='BTC' AND quote_symbol='KRW'
ORDER BY timestamp DESC LIMIT 20;
```

```
[PostgreSQL — 인덱스 없음]  24ms
  Parallel Seq Scan → 100만 건 전체 읽기 → Sort → LIMIT 20

[PostgreSQL — 인덱스 있음]  0.05ms
  Index Scan using idx_trades_exc_sym_qs_ts
  → (exchange, base_symbol, quote_symbol, timestamp DESC) 완벽 매칭
  → 20건만 읽고 즉시 종료

[TimescaleDB — 인덱스 없음]
  Planning Time: 10ms  ← 53개 청크 플랜 수립
  Execution Time: 0.21ms
  ChunkAppend (최신 청크 → 오래된 청크 순)
  → chunk_53만 실행, 나머지 52개 청크 never executed
  → 각 청크의 자동 생성 timestamp_idx 사용

[MySQL — 인덱스 없음]  119ms
  PRIMARY key partial scan + Using filesort
  → 전체 읽기 후 filesort
```

### S3 — PK 설계가 이미 최적인 케이스

```sql
-- candles PK: (exchange, base_symbol, quote_symbol, timeframe, timestamp)
-- WHERE 조건 + ORDER BY timestamp DESC + LIMIT 가 PK 방향과 완전 일치

[PostgreSQL]   0.07ms → Index Scan Backward using candles_pkey
[TimescaleDB]  0.27ms → ChunkAppend + PK Scan (청크 오버헤드 존재)
[MySQL]        0.3ms  → Backward index scan using PRIMARY
```

### S4 — DISTINCT ON vs 서브쿼리, 그리고 TimescaleDB 역전

```sql
-- PostgreSQL / TimescaleDB
SELECT DISTINCT ON (exchange, quote_symbol)
    exchange, base_symbol, quote_symbol, last, timestamp
FROM tickers WHERE base_symbol = 'BTC'
ORDER BY exchange, quote_symbol, timestamp DESC;

-- MySQL (DISTINCT ON 미지원 → 서브쿼리)
SELECT t.* FROM tickers t
JOIN (SELECT exchange, quote_symbol, MAX(timestamp) AS latest
      FROM tickers WHERE base_symbol = 'BTC'
      GROUP BY exchange, quote_symbol) sub ON ...;
```

```
[인덱스 없음]
  PG  90ms   → Seq Scan + Sort
  TS  100ms exec (+52ms plan) → 청크별 Seq Scan (청크가 많아 오히려 오버헤드)
  MY  37ms   → Covering index scan + GROUP BY + Nested Loop

[인덱스 있음: idx_tickers_exc_sym_ts (exchange, base_symbol, quote_symbol, timestamp DESC)]
  PG  89ms   → Seq Scan 유지 ← DISTINCT ON (exchange, quote_symbol) 조합이 인덱스 키와 불일치
  TS  16ms exec (+71ms plan) → Index Scan per chunk ← 청크 단위 독립 스캔으로 인덱스 효과 증폭
               → Prepared Statement 환경: 16ms / Ad-hoc 환경: ~87ms
  MY  31ms   → 인덱스 활용으로 개선
```

---

## 🧮 DDL 설계 포인트

### 3개 DB 스키마 차이

| 항목 | PostgreSQL | TimescaleDB | MySQL |
|------|:---------:|:-----------:|:-----:|
| 타임스탬프 타입 | `TIMESTAMPTZ` | `TIMESTAMPTZ` | `DATETIME(3)` |
| trades PK | `(exchange, trade_id)` | `(exchange, trade_id, timestamp)` | `(exchange, trade_id)` |
| 파티셔닝 | 없음 | `create_hypertable()` 자동 | 없음 |
| 문자열 | `TEXT` | `TEXT` | `VARCHAR(n)` |
| ENUM 선언 | `CREATE TYPE side_type` | `CREATE TYPE side_type` | 인라인 `ENUM('buy','sell')` |
| 중복 무시 | `ON CONFLICT DO NOTHING` | `ON CONFLICT DO NOTHING` | `INSERT IGNORE` |

### TimescaleDB trades PK 변경 이유

```sql
-- PostgreSQL
PRIMARY KEY (exchange, trade_id)

-- TimescaleDB: hypertable 제약
-- UNIQUE 제약에 시간 컬럼(timestamp) 반드시 포함해야 함
PRIMARY KEY (exchange, trade_id, timestamp)
```

### MySQL 예약어 — 반드시 백틱 처리

```sql
-- tickers, candles 테이블의 다음 컬럼명은 MySQL 8.0 예약어
`timestamp`  -- TIMESTAMP 타입명과 충돌
`open`       -- OPEN 키워드
`close`      -- CLOSE 키워드
`change`     -- ALTER TABLE CHANGE 문법과 충돌

-- INSERT SQL에서도 동일하게 백틱 필요
INSERT INTO tickers (`timestamp`, ..., `open`, `close`, `change`, ...)
```

---

## 💡 인덱스 설계 가이드

### 조회 패턴별 권장 인덱스

| 조회 패턴 | 권장 인덱스 | 이유 |
|---------|-----------|------|
| 최신 N건 (`LIMIT`) | `(exchange, base, quote, timestamp DESC)` | selectivity 높아야 Index Scan 선택 |
| 날짜 범위 | `(exchange, base, quote, timestamp DESC)` | 동일 인덱스 활용 가능 |
| PK = 조회 순서 | PK만으로 충분 | candles가 이 케이스 |
| DISTINCT 최신값 | `(base_symbol, exchange, quote_symbol, timestamp DESC)` | DISTINCT 컬럼 순서로 설계 필요 |

### 인덱스 추가 Trade-off

| 측면 | 인덱스 없음 | 인덱스 있음 |
|------|:--------:|:---------:|
| **SELECT** | 느림 (Full Scan) | 빠름 (Index Scan) |
| **INSERT** | 빠름 | 인덱스 유지 비용 발생 |
| **UPDATE** | PK 조회만 | 인덱스 컬럼 변경 시 인덱스도 갱신 |
| **PG VACUUM** | 불필요 | dead tuple 정리 필요 |
| **TimescaleDB 특이점** | 청크 파티셔닝으로 최신 조회는 PG보다 빠름 | 인덱스 + 청크 시너지로 일부 시나리오 추가 향상 |

---

## 🏆 DB 선택 가이드

```
서비스 상황                                   추천                이유
───────────────────────────────────────────────────────────────────────────────
최신 N건 조회가 핵심 + Prepared Statement 사용  TimescaleDB         planning 캐시 → exec 0.2ms 유지
최신 N건 조회 + ad-hoc 쿼리 환경              PostgreSQL          planning 없음, index 후 0.05ms
날짜 범위 집계가 많은 분석 서비스              TimescaleDB         time_bucket, 청크 단위 스캔 최적
일반 OLTP + 시계열 혼합 서비스               PostgreSQL          범용성 + 복합 인덱스면 충분
인덱스 설계 완료된 안정 서비스               PostgreSQL          TS planning 오버헤드 없이 동등
MySQL 기반 기존 인프라 운용 중               MySQL               PK/인덱스 잘 설계하면 PG에 근접
현재가 스냅샷(DISTINCT 최신값) 성능 중요      TimescaleDB         청크별 독립 스캔으로 PG의 14배 빠름
```

### 전환 시점 기준

| 전환 | 시점 |
|------|------|
| PG → TimescaleDB 추가 | 최신 N건 조회 p99가 지속적으로 10ms 초과 |
| MySQL → PG | 복잡한 집계·범위 쿼리가 늘어날 때 |
| 단일 DB → 병용 | 실시간 조회와 대용량 분석 쿼리가 공존할 때 |

---

## 📦 연결 정보

| 항목 | PostgreSQL | TimescaleDB | MySQL |
|------|:---------:|:-----------:|:-----:|
| **Host** | `localhost:5432` | `localhost:5433` | `localhost:3306` |
| **Database** | `bench_db` | `bench_db` | `bench_db` |
| **User** | `bench` | `bench` | `bench` |
| **Password** | `bench1234` | `bench1234` | `bench1234` |
| **JDBC** | `jdbc:postgresql://localhost:5432/bench_db` | `jdbc:postgresql://localhost:5433/bench_db` | `jdbc:mysql://localhost:3306/bench_db?useSSL=false` |

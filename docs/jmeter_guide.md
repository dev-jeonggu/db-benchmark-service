# JMeter 테스트 플랜 구성
> PostgreSQL vs MySQL | trades / tickers / candles | 50 Threads 고정

---

## 사전 준비

1. JDBC 드라이버 → JMeter `lib/` 폴더에 복사
   - PostgreSQL: `postgresql-42.x.x.jar`
   - MySQL: `mysql-connector-j-8.x.x.jar`

2. 컨테이너 실행 및 데이터 확인
   ```bash
   docker compose up -d

   # PostgreSQL
   docker exec bench_postgres psql -U bench -d bench_db \
     -c "SELECT COUNT(*) FROM trades; SELECT COUNT(*) FROM tickers; SELECT COUNT(*) FROM candles;"

   # MySQL
   docker exec bench_mysql mysql -ubench -pbench1234 bench_db \
     -e "SELECT COUNT(*) FROM trades; SELECT COUNT(*) FROM tickers; SELECT COUNT(*) FROM candles;"
   ```

---

## JDBC Connection Configuration

| 항목 | PostgreSQL | MySQL |
|------|-----------|-------|
| Variable Name | `pg` | `my` |
| Database URL | `jdbc:postgresql://localhost:5432/bench_db` | `jdbc:mysql://localhost:3306/bench_db?useSSL=false` |
| Driver | `org.postgresql.Driver` | `com.mysql.cj.jdbc.Driver` |
| Username / Password | bench / bench1234 | bench / bench1234 |
| Max Connections | 60 | 60 |

---

## Thread Group 설정

```
Threads  : 50
Ramp-up  : 30초
Duration : 5분 (300초)
```

---

## 조회 시나리오 (S1~S4)

### S1 — 특정 거래소+코인의 최신 체결 조회

```sql
-- PostgreSQL / MySQL 동일
SELECT *
FROM trades
WHERE exchange = 'upbit'
  AND base_symbol = 'BTC'
  AND quote_symbol = 'KRW'
ORDER BY timestamp DESC
LIMIT 20;
```

**면접 포인트**
- 인덱스 없음: trades 전체 Seq Scan → 정렬 → LIMIT
- 인덱스 있음: `idx_trades_exc_sym_ts` → Index Scan으로 20건만 읽고 종료
- **인덱스 효과가 가장 극적으로 나타나는 시나리오**

---

### S2 — 특정 거래소+코인의 최근 1시간 체결 내역

```sql
-- PostgreSQL
SELECT *
FROM trades
WHERE exchange = 'upbit'
  AND base_symbol = 'BTC'
  AND quote_symbol = 'KRW'
  AND timestamp >= NOW() - INTERVAL '1 hour'
ORDER BY timestamp DESC;

-- MySQL (문법만 다름)
SELECT *
FROM trades
WHERE exchange = 'upbit'
  AND base_symbol = 'BTC'
  AND quote_symbol = 'KRW'
  AND timestamp >= NOW() - INTERVAL 1 HOUR
ORDER BY timestamp DESC;
```

**면접 포인트**
- 범위 조회에서 복합 인덱스 `(exchange, base_symbol, timestamp)` 효과
- 인덱스 없음 vs 있음에서 결과 행 수가 많을수록 차이가 더 커짐

---

### S3 — 특정 거래소+코인의 1시간봉 캔들 최근 200개 조회

```sql
-- PostgreSQL / MySQL 동일
SELECT *
FROM candles
WHERE exchange = 'binance'
  AND base_symbol = 'BTC'
  AND quote_symbol = 'USDT'
  AND timeframe = '1h'
ORDER BY timestamp DESC
LIMIT 200;
```

**면접 포인트**
- 5개 컬럼 복합 PK `(exchange, base_symbol, quote_symbol, timeframe, timestamp)` 의 효과
- `idx_candles_lookup` 인덱스가 PK와 중복인지 여부 → EXPLAIN으로 확인
- **인덱스 설계 토론 포인트**: "PK가 이미 있는데 별도 인덱스가 필요한가?"

---

### S4 — 전체 거래소의 특정 코인 현재가 스냅샷 조회

```sql
-- PostgreSQL: DISTINCT ON (거래소별 최신 1건)
SELECT DISTINCT ON (exchange, quote_symbol)
    exchange, base_symbol, quote_symbol, last, timestamp
FROM tickers
WHERE base_symbol = 'BTC'
ORDER BY exchange, quote_symbol, timestamp DESC;

-- MySQL: 서브쿼리로 동일하게
SELECT t.*
FROM tickers t
JOIN (
    SELECT exchange, quote_symbol, MAX(timestamp) AS latest
    FROM tickers
    WHERE base_symbol = 'BTC'
    GROUP BY exchange, quote_symbol
) sub ON t.exchange = sub.exchange
     AND t.quote_symbol = sub.quote_symbol
     AND t.timestamp = sub.latest;
```

**면접 포인트**
- PostgreSQL `DISTINCT ON` vs MySQL 서브쿼리 — 실행 계획 차이
- 이 차이 자체가 **"왜 PostgreSQL을 선택했나"** 의 근거 중 하나

---

## 쓰기 시나리오 (S5~S7)

> JMeter보다 `generate_data.py` 플래그로 직접 측정 권장

### S5 — 단건 INSERT (실시간 체결 저장)

```bash
python generate_data.py --scale small --db all --benchmark-write
```

```sql
-- 벤치마크 내부 실행 쿼리 (참고용)
INSERT INTO trades
  (timestamp, exchange, base_symbol, quote_symbol, trade_id,
   price, amount, cost, side)
VALUES
  (NOW(), 'upbit', 'BTC', 'KRW', 'upbit_BTC_KRW_1714000000000_1',
   90000000.00, 0.005, 450000.00, 'buy');
```

**면접 포인트**: 인덱스 추가 전후 INSERT TPS 비교 → 인덱스 유지 비용

---

### S6 — 배치 INSERT (거래소 수집 주기, 10건/회)

```bash
# --benchmark-write 플래그가 S5/S6 동시 측정
python generate_data.py --scale small --db all --benchmark-write
```

**면접 포인트**
- PG `execute_values` vs MySQL `executemany` 처리 방식 차이
- 실제 서비스에서는 단건보다 배치가 훨씬 현실적

---

### S7 — 단건 UPDATE (가격 보정)

```bash
python generate_data.py --scale small --db all --benchmark-update
```

```sql
-- 벤치마크 내부 실행 쿼리 (참고용)
UPDATE trades
SET price = 90100000.00
WHERE exchange = 'upbit'
  AND trade_id = 'upbit_BTC_KRW_1714000000000_1';
```

**면접 포인트**
- PG MVCC: UPDATE = dead tuple + 새 행 → 반복 시 VACUUM 필요
- MySQL InnoDB: in-place 수정 → 단건 반복 UPDATE는 MySQL이 유리할 수 있음
- "이 트레이드오프를 알기 때문에 VACUUM 정책을 함께 설계했다"

---

## 전체 실행 순서

```
[ 소규모: 거래소 2개, 코인 5쌍 ]

□ 1.  docker compose up -d
□ 2.  python generate_data.py --scale small --db all

  ── 기초 테스트 (인덱스 없음) ──
□ 3.  JMeter → S1~S4 실행 → 결과 저장: small_no_index_{pg|my}.jtl
□ 4.  python generate_data.py --scale small --db all --benchmark-write
□ 5.  python generate_data.py --scale small --db all --benchmark-update
□ 6.  EXPLAIN ANALYZE 캡처 (S1~S4 각 1회씩)

  ── 심화 테스트 (인덱스 추가) ──
□ 7.  sql/add_indexes.sql 실행 (PG + MySQL)
□ 8.  JMeter → S1~S4 재실행 → 결과 저장: small_with_index_{pg|my}.jtl
□ 9.  --benchmark-write / --benchmark-update 재실행 (TPS 변화 비교)
□ 10. EXPLAIN ANALYZE 재캡처 및 비교

[ 중규모: 거래소 3개, 코인 10쌍 ]

□ 11. docker compose down -v
□ 12. docker compose up -d
□ 13. python generate_data.py --scale medium --db all
□ 14~19. 3~10 반복
```

---

## EXPLAIN ANALYZE 수집

```sql
-- PostgreSQL
EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT)
SELECT * FROM trades
WHERE exchange = 'upbit'
  AND base_symbol = 'BTC'
  AND quote_symbol = 'KRW'
ORDER BY timestamp DESC
LIMIT 20;

-- MySQL
EXPLAIN FORMAT=JSON
SELECT * FROM trades
WHERE exchange = 'upbit'
  AND base_symbol = 'BTC'
  AND quote_symbol = 'KRW'
ORDER BY timestamp DESC
LIMIT 20;
```

확인 포인트:
- `Seq Scan` → `Index Scan` 전환 여부
- MySQL `Extra: Using filesort` 제거 여부 (인덱스 있을 때)
- `rows` 예측치가 실제 결과에 근접한지

---

## 측정 지표 요약

| 지표 | 조회 S1~S4 | 쓰기 S5~S7 | 활용        |
|------|-----------|-----------|-----------|
| Average (ms) | JMeter Summary | 스크립트 출력 | 기본 비교     |
| p99 (ms) | JMeter Aggregate | 스크립트 출력 | 최악의 케이스   |
| TPS | JMeter Summary | 스크립트 출력 | 처리 능력     |
| 인덱스 전후 변화 | 조회 ↑ | 쓰기 ↓ | 트레이드오프 핵심 |

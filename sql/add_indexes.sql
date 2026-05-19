-- ============================================================
-- 인덱스 추가/제거 스크립트
-- 기초 테스트(Full Scan / PK Scan) 완료 후 실행
-- ============================================================

-- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
-- PostgreSQL
-- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

-- trades: 최신 체결 조회 (S1) / 거래소+코인+시간 범위 조회 (S2)
-- quote_symbol 포함해야 플래너가 Index Scan 선택 (selectivity 확보)
CREATE INDEX CONCURRENTLY idx_trades_ts
    ON trades(timestamp DESC);

CREATE INDEX CONCURRENTLY idx_trades_exc_sym_ts
    ON trades(exchange, base_symbol, timestamp DESC);

CREATE INDEX CONCURRENTLY idx_trades_exc_sym_qs_ts
    ON trades(exchange, base_symbol, quote_symbol, timestamp DESC);

-- tickers: 거래소+코인+시간 최신 조회 (S4)
CREATE INDEX CONCURRENTLY idx_tickers_exc_sym_ts
    ON tickers(exchange, base_symbol, quote_symbol, timestamp DESC);

-- candles: 거래소+코인+timeframe+시간 범위 조회 (S3)
CREATE INDEX CONCURRENTLY idx_candles_lookup
    ON candles(exchange, base_symbol, quote_symbol, timeframe, timestamp DESC);

-- 통계 갱신 (인덱스 추가 후 필수)
VACUUM ANALYZE trades;
VACUUM ANALYZE tickers;
VACUUM ANALYZE candles;

-- 인덱스 적용 확인
SELECT indexname, indexdef
FROM pg_indexes
WHERE tablename IN ('trades', 'tickers', 'candles')
ORDER BY tablename, indexname;


-- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
-- TimescaleDB (port 5433)
-- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
-- hypertable은 CREATE INDEX CONCURRENTLY 미지원 → 블로킹 CREATE INDEX 사용
-- 운영 환경에서는 유지보수 윈도우 내에 실행 권장

-- CREATE INDEX idx_trades_exc_sym_qs_ts
--     ON trades(exchange, base_symbol, quote_symbol, timestamp DESC);

-- CREATE INDEX idx_tickers_exc_sym_ts
--     ON tickers(exchange, base_symbol, quote_symbol, timestamp DESC);

-- ANALYZE trades;
-- ANALYZE tickers;
-- ANALYZE candles;

-- 롤백
-- DROP INDEX idx_trades_exc_sym_qs_ts;
-- DROP INDEX idx_tickers_exc_sym_ts;


-- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
-- MySQL
-- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

-- ALTER TABLE trades   ADD INDEX idx_trades_ts          (timestamp DESC);
-- ALTER TABLE trades   ADD INDEX idx_trades_exc_sym_ts  (exchange, base_symbol, timestamp DESC);
-- ALTER TABLE tickers  ADD INDEX idx_tickers_exc_sym_ts (exchange, base_symbol, quote_symbol, timestamp DESC);
-- ALTER TABLE candles  ADD INDEX idx_candles_lookup     (exchange, base_symbol, quote_symbol, timeframe, timestamp DESC);

-- ANALYZE TABLE trades;
-- ANALYZE TABLE tickers;
-- ANALYZE TABLE candles;


-- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
-- 롤백
-- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

-- PostgreSQL
-- DROP INDEX CONCURRENTLY idx_trades_ts;
-- DROP INDEX CONCURRENTLY idx_trades_exc_sym_ts;
-- DROP INDEX CONCURRENTLY idx_tickers_exc_sym_ts;
-- DROP INDEX CONCURRENTLY idx_candles_lookup;

-- MySQL
-- ALTER TABLE trades   DROP INDEX idx_trades_ts;
-- ALTER TABLE trades   DROP INDEX idx_trades_exc_sym_ts;
-- ALTER TABLE tickers  DROP INDEX idx_tickers_exc_sym_ts;
-- ALTER TABLE candles  DROP INDEX idx_candles_lookup;


-- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
-- 인덱스 설계 근거
-- ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
-- idx_trades_ts
--   → S1: 최신 체결 조회 (ORDER BY timestamp DESC LIMIT N)
--
-- idx_trades_exc_sym_ts
--   → S2: 특정 거래소+코인의 최근 1시간 체결 조회
--   → 선두 컬럼 exchange, base_symbol 로 먼저 좁히고 timestamp 범위를 읽는 구조
--
-- idx_candles_lookup
--   → S3: 특정 거래소+코인+timeframe의 캔들 범위 조회
--   → exchange, base_symbol, quote_symbol 로 필터링 후 timeframe, timestamp 순으로 좁힘

-- ============================================================
-- TimescaleDB DDL — trades / tickers / candles
-- PostgreSQL DDL과 동일하나 아래 두 가지가 다름:
--   1. trades PK에 timestamp 포함 (hypertable 제약)
--      → hypertable의 시간 컬럼은 모든 UNIQUE 제약에 포함돼야 함
--   2. create_hypertable() 호출로 시간 기반 자동 파티셔닝 적용
-- ============================================================

CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TYPE side_type AS ENUM ('buy', 'sell');

-- ── trades ─────────────────────────────────────────────────
-- PG와 달리 PK에 timestamp 포함: hypertable 제약 때문
CREATE TABLE trades (
    timestamp    TIMESTAMPTZ     NOT NULL,
    exchange     TEXT            NOT NULL,
    base_symbol  TEXT            NOT NULL,
    quote_symbol TEXT            NOT NULL,
    trade_id     TEXT            NOT NULL,
    price        NUMERIC(20, 8)  NOT NULL,
    amount       NUMERIC(30, 12) NOT NULL,
    cost         NUMERIC(30, 12) NOT NULL,
    side         side_type       NOT NULL,
    PRIMARY KEY (exchange, trade_id, timestamp)
);

COMMENT ON TABLE  trades           IS '체결 데이터 — hypertable (chunk: 7일)';
COMMENT ON COLUMN trades.timestamp IS 'UNIX 타임스탬프 밀리초 단위';
COMMENT ON COLUMN trades.exchange  IS 'e.g. binance, upbit';
COMMENT ON COLUMN trades.cost      IS '체결 가격 * 체결 수량';
COMMENT ON COLUMN trades.side      IS 'buy: 매수 / sell: 매도';

SELECT create_hypertable('trades', 'timestamp', chunk_time_interval => INTERVAL '7 days');


-- ── tickers ────────────────────────────────────────────────
CREATE TABLE tickers (
    timestamp      TIMESTAMPTZ     NOT NULL,
    exchange       TEXT            NOT NULL,
    base_symbol    TEXT            NOT NULL DEFAULT 'BTC',
    quote_symbol   TEXT            NOT NULL DEFAULT 'KRW',
    open           NUMERIC(20, 8)  NOT NULL,
    high           NUMERIC(20, 8)  NOT NULL,
    low            NUMERIC(20, 8)  NOT NULL,
    close          NUMERIC(20, 8)  NOT NULL,
    last           NUMERIC(20, 8)  NOT NULL,
    previous_close NUMERIC(20, 8)  NOT NULL,
    change         NUMERIC(20, 8)  NOT NULL,
    percentage     NUMERIC(10, 8)  NOT NULL,
    base_volume    NUMERIC(30, 12) NOT NULL,
    quote_volume   NUMERIC(30, 8)  NOT NULL,
    PRIMARY KEY (exchange, base_symbol, quote_symbol, timestamp)
);

COMMENT ON TABLE tickers IS '현재가 및 24시간 통계 스냅샷 — hypertable (chunk: 1일)';

SELECT create_hypertable('tickers', 'timestamp', chunk_time_interval => INTERVAL '1 day');


-- ── candles ────────────────────────────────────────────────
CREATE TABLE candles (
    timestamp    TIMESTAMPTZ     NOT NULL,
    exchange     TEXT            NOT NULL,
    base_symbol  TEXT            NOT NULL DEFAULT 'BTC',
    quote_symbol TEXT            NOT NULL DEFAULT 'KRW',
    timeframe    TEXT            NOT NULL DEFAULT '1m',
    open         NUMERIC(20, 8)  NOT NULL,
    high         NUMERIC(20, 8)  NOT NULL,
    low          NUMERIC(20, 8)  NOT NULL,
    close        NUMERIC(20, 8)  NOT NULL,
    volume       NUMERIC(30, 12) NOT NULL,
    PRIMARY KEY (exchange, base_symbol, quote_symbol, timeframe, timestamp)
);

COMMENT ON TABLE  candles           IS 'OHLCV 캔들 데이터 — hypertable (chunk: 7일)';
COMMENT ON COLUMN candles.timeframe IS '1m, 5m, 15m, 1h, 4h, 1d';

SELECT create_hypertable('candles', 'timestamp', chunk_time_interval => INTERVAL '7 days');

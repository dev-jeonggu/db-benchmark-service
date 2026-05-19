-- ============================================================
-- MySQL DDL — trades / tickers / candles
-- 예약어 컬럼은 백틱으로 감쌈: `open`, `close`, `change`, `timestamp`
-- ============================================================

USE bench_db;

-- ── trades ─────────────────────────────────────────────────
CREATE TABLE trades (
    `timestamp`    DATETIME(3)        NOT NULL     COMMENT 'UNIX 타임스탬프 밀리초',
    exchange       VARCHAR(50)        NOT NULL     COMMENT 'e.g. binance, upbit',
    base_symbol    VARCHAR(20)        NOT NULL     COMMENT 'e.g. BTC, ETH',
    quote_symbol   VARCHAR(20)        NOT NULL     COMMENT 'e.g. KRW, USDT',
    trade_id       VARCHAR(100)       NOT NULL,
    price          DECIMAL(20, 8)     NOT NULL,
    amount         DECIMAL(30, 12)    NOT NULL,
    cost           DECIMAL(30, 12)    NOT NULL     COMMENT '체결 가격 * 체결 수량',
    side           ENUM('buy','sell') NOT NULL     COMMENT 'buy: 매수 / sell: 매도',
    PRIMARY KEY (exchange, trade_id)
) ENGINE=InnoDB COMMENT='체결 데이터';


-- ── tickers ────────────────────────────────────────────────
CREATE TABLE tickers (
    `timestamp`    DATETIME(3)     NOT NULL     COMMENT 'UNIX 타임스탬프 밀리초',
    exchange       VARCHAR(50)     NOT NULL     COMMENT 'e.g. binance, upbit',
    base_symbol    VARCHAR(20)     NOT NULL     DEFAULT 'BTC',
    quote_symbol   VARCHAR(20)     NOT NULL     DEFAULT 'KRW',
    `open`         DECIMAL(20, 8)  NOT NULL     COMMENT '최근 24시간 시가',
    high           DECIMAL(20, 8)  NOT NULL     COMMENT '최근 24시간 고가',
    low            DECIMAL(20, 8)  NOT NULL     COMMENT '최근 24시간 저가',
    `close`        DECIMAL(20, 8)  NOT NULL     COMMENT '최근 24시간 종가',
    last           DECIMAL(20, 8)  NOT NULL     COMMENT '실시간 현재가',
    previous_close DECIMAL(20, 8)  NOT NULL     COMMENT 'UTC 00:00 기준 전일 종가',
    `change`       DECIMAL(20, 8)  NOT NULL     COMMENT '종가 - 전일 종가',
    percentage     DECIMAL(10, 8)  NOT NULL     COMMENT '가격 변동 / 전일 종가 * 100',
    base_volume    DECIMAL(30, 12) NOT NULL     COMMENT '최근 24시간 코인 거래량',
    quote_volume   DECIMAL(30, 8)  NOT NULL     COMMENT '최근 24시간 KRW/USDT 거래량',
    PRIMARY KEY (exchange, base_symbol, quote_symbol, `timestamp`)
) ENGINE=InnoDB COMMENT='현재가 및 24시간 통계 스냅샷';


-- ── candles ────────────────────────────────────────────────
CREATE TABLE candles (
    `timestamp`  DATETIME(3)     NOT NULL     COMMENT 'UNIX 타임스탬프 밀리초',
    exchange     VARCHAR(50)     NOT NULL     COMMENT 'e.g. binance, upbit',
    base_symbol  VARCHAR(20)     NOT NULL     DEFAULT 'BTC',
    quote_symbol VARCHAR(20)     NOT NULL     DEFAULT 'KRW',
    timeframe    VARCHAR(10)     NOT NULL     DEFAULT '1m' COMMENT '1m, 5m, 15m, 1h, 4h, 1d',
    `open`       DECIMAL(20, 8)  NOT NULL,
    high         DECIMAL(20, 8)  NOT NULL,
    low          DECIMAL(20, 8)  NOT NULL,
    `close`      DECIMAL(20, 8)  NOT NULL,
    volume       DECIMAL(30, 12) NOT NULL     COMMENT '캔들 기간 거래량',
    PRIMARY KEY (exchange, base_symbol, quote_symbol, timeframe, `timestamp`)
) ENGINE=InnoDB COMMENT='OHLCV 캔들 데이터';

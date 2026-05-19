"""
더미 데이터 생성기 — trades / tickers / candles

소규모: 거래소 2개, 코인 5개, 테이블당 ~100만 건
중규모: 거래소 3개, 코인 10개, 테이블당 ~1000만 건

실행:
  pip install psycopg2-binary mysql-connector-python tqdm

  python generate_data.py --scale small --db all          # 소규모 (PG + TimescaleDB + MySQL)
  python generate_data.py --scale medium --db all         # 중규모
  python generate_data.py --scale small --db timescale    # TimescaleDB만

  python generate_data.py --scale small --db all --benchmark-write   # S5/S6 INSERT TPS
  python generate_data.py --scale small --db all --benchmark-update  # S7 UPDATE TPS
  python generate_data.py --scale small --db all --benchmark-read    # S1~S4 SELECT 응답시간
"""

import argparse
import math
import random
import re
import time
import threading
import statistics
from datetime import datetime, timedelta

import psycopg2
import psycopg2.extras
import mysql.connector
from tqdm import tqdm

# ── 연결 설정 ──────────────────────────────────────────────
PG_CONFIG = dict(host="localhost", port=5432,
                 user="bench", password="bench1234", database="bench_db")
TS_CONFIG = dict(host="localhost", port=5433,
                 user="bench", password="bench1234", database="bench_db")
MY_CONFIG = dict(host="localhost", port=3306,
                 user="bench", password="bench1234", database="bench_db")

# ── 스케일 정의 ────────────────────────────────────────────
SCALES = {
    "small": {
        "exchanges":   ["upbit", "binance"],
        "pairs": [                              # (base, quote)
            ("BTC",  "KRW"), ("ETH",  "KRW"),
            ("BTC",  "USDT"), ("ETH", "USDT"),
            ("SOL",  "USDT"),
        ],
        "timeframes":  ["1m", "1h", "1d"],
        "trades_rows": 1_000_000,
        "ticker_rows": 200_000,
        "candle_rows": 300_000,
    },
    "medium": {
        "exchanges":   ["upbit", "binance", "bithumb"],
        "pairs": [
            ("BTC",  "KRW"), ("ETH",  "KRW"), ("SOL",  "KRW"),
            ("XRP",  "KRW"), ("ADA",  "KRW"),
            ("BTC",  "USDT"), ("ETH", "USDT"), ("SOL",  "USDT"),
            ("XRP",  "USDT"), ("ADA", "USDT"),
        ],
        "timeframes":  ["1m", "5m", "15m", "1h", "4h", "1d"],
        "trades_rows": 10_000_000,
        "ticker_rows": 2_000_000,
        "candle_rows": 3_000_000,
    },
}

BASE_PRICES = {
    "BTC": 90000000, "ETH": 5000000, "SOL": 250000,
    "XRP": 850, "ADA": 600,
}
USD_TO_KRW = 1350.0

START_DT   = datetime(2024, 4, 14)
END_DT     = datetime(2025, 4, 14)
BATCH_SIZE = 5_000

BENCH_THREADS  = 50
BENCH_DURATION = 30

# 재현성: 모든 run_* 함수는 이 시드로 random 상태를 초기화
RANDOM_SEED = 42

# ── 읽기 벤치마크 설정 ──────────────────────────────────────
READ_WARMUP = 3    # 워밍업 실행 횟수 (캐시/플랜 안정화 목적, 결과 미포함)
READ_RUNS   = 10   # 실측 횟수

# S2 날짜 범위 — 데이터 생성 기간(2024-04-14 ~ 2025-04-14) 내 고정값
# 모든 DB에서 동일 구간을 사용해야 공정 비교 가능
S2_FROM_PG = "2025-01-15 10:00:00+00"   # TIMESTAMPTZ 형식 (PG / TS)
S2_TO_PG   = "2025-01-15 11:00:00+00"
S2_FROM_MY = "2025-01-15 10:00:00"      # DATETIME 형식 (MySQL, TZ 없음)
S2_TO_MY   = "2025-01-15 11:00:00"

# ── 가격 시뮬레이션 ────────────────────────────────────────
def get_price(base: str, quote: str, krw_price: float) -> float:
    if quote == "KRW":
        return krw_price
    return round(krw_price / USD_TO_KRW, 8)

def random_walk(p: float, pct: float = 0.003) -> float:
    return p * (1 + random.uniform(-pct, pct))

# ── 행 생성 ────────────────────────────────────────────────
def make_trade(exchange, base, quote, ts, krw_price, idx):
    price  = get_price(base, quote, krw_price)
    amount = round(random.uniform(0.0001, 2.0), 12)
    return (
        ts, exchange, base, quote,
        # 마이크로초 사용: 랜덤 타임스탬프 환경에서 밀리초 단위는 충돌 가능
        f"{exchange}_{base}{quote}_{int(ts.timestamp()*1_000_000)}_{idx}",
        round(price, 8),
        amount,
        round(price * amount, 12),
        random.choice(["buy", "sell"]),
    )

def make_ticker(exchange, base, quote, ts, krw_price):
    price  = get_price(base, quote, krw_price)
    high   = round(price * random.uniform(1.0, 1.05), 8)
    low    = round(price * random.uniform(0.95, 1.0), 8)
    prev   = round(price * random.uniform(0.97, 1.03), 8)
    chg    = round(price - prev, 8)
    pct    = round(chg / prev * 100, 8) if prev else 0
    return (
        ts, exchange, base, quote,
        round(price * random.uniform(0.98, 1.0), 8),  # open
        high, low,
        round(price * random.uniform(1.0, 1.02), 8),  # close
        round(price, 8),                               # last
        prev, chg, pct,
        round(random.uniform(100, 50000), 12),         # base_volume
        round(random.uniform(1e8, 1e12), 8),           # quote_volume
    )

def make_candle(exchange, base, quote, timeframe, ts, krw_price):
    price = get_price(base, quote, krw_price)
    high  = round(price * random.uniform(1.0, 1.02), 8)
    low   = round(price * random.uniform(0.98, 1.0), 8)
    return (
        ts, exchange, base, quote, timeframe,
        round(price * random.uniform(0.99, 1.0), 8),  # open
        high, low,
        round(price * random.uniform(1.0, 1.01), 8),  # close
        round(random.uniform(10, 10000), 12),          # volume
    )

# ── 타임스탬프 생성 ────────────────────────────────────────
def gen_ts_list(n: int) -> list:
    """Poisson process 기반 타임스탬프 생성.

    [0, T] 구간에서 n건 이벤트가 발생했다는 조건 하에
    각 이벤트의 위치는 균등 분포(Uniform)를 따름.
    → sorted(Uniform(0, T) × n) 으로 구현.

    이전 방식(step = T//n 고정) 문제점:
      - 완벽하게 균등한 간격이라 실제 체결 패턴과 다름
      - TimescaleDB 청크 경계 접근 빈도가 인위적으로 균등해짐
      - 시계열 DB 특유의 "최근 데이터 집중" 이점/단점이 측정되지 않음
    """
    total_sec = int((END_DT - START_DT).total_seconds())
    offsets = sorted(random.randint(0, total_sec - 1) for _ in range(n))
    return [START_DT + timedelta(seconds=s) for s in offsets]

# ── PostgreSQL INSERT ──────────────────────────────────────
TRADES_SQL_PG = """INSERT INTO trades
    (timestamp,exchange,base_symbol,quote_symbol,trade_id,
     price,amount,cost,side) VALUES %s
    ON CONFLICT (exchange, trade_id) DO NOTHING"""

# TimescaleDB: trades PK가 (exchange, trade_id, timestamp) 이라 충돌 조건 다름
TRADES_SQL_TS = """INSERT INTO trades
    (timestamp,exchange,base_symbol,quote_symbol,trade_id,
     price,amount,cost,side) VALUES %s
    ON CONFLICT (exchange, trade_id, timestamp) DO NOTHING"""

TICKERS_SQL_PG = """INSERT INTO tickers
    (timestamp,exchange,base_symbol,quote_symbol,
     open,high,low,close,last,previous_close,change,percentage,
     base_volume,quote_volume) VALUES %s
    ON CONFLICT (exchange,base_symbol,quote_symbol,timestamp) DO NOTHING"""

CANDLES_SQL_PG = """INSERT INTO candles
    (timestamp,exchange,base_symbol,quote_symbol,timeframe,
     open,high,low,close,volume) VALUES %s
    ON CONFLICT (exchange,base_symbol,quote_symbol,timeframe,timestamp) DO NOTHING"""

def run_postgres(cfg: dict, scale: str):
    label = f"PostgreSQL [{scale}]"
    print(f"\n{'='*55}\n{label}\n{'='*55}")
    random.seed(RANDOM_SEED)   # 재현성: 세 DB가 동일한 타임스탬프 시퀀스 사용
    conn = psycopg2.connect(**PG_CONFIG)
    cur  = conn.cursor()

    exchanges  = cfg["exchanges"]
    pairs      = cfg["pairs"]
    timeframes = cfg["timeframes"]

    # ── trades ────────────────────────────────────────────
    print(f"  → trades ({cfg['trades_rows']:,}건)...")
    rows_per = cfg["trades_rows"] // (len(exchanges) * len(pairs))
    ts_list  = gen_ts_list(rows_per)
    buf = []
    prices = {(b, q): BASE_PRICES.get(b, 10000) if q == "KRW"
              else BASE_PRICES.get(b, 10000) / USD_TO_KRW
              for b, q in pairs}
    with tqdm(total=cfg["trades_rows"], unit="rows", ncols=80) as pbar:
        for exc in exchanges:
            for base, quote in pairs:
                key = (base, quote)
                for i, ts in enumerate(ts_list):
                    prices[key] = random_walk(prices[key])
                    buf.append(make_trade(exc, base, quote, ts, prices[key], i))
                    if len(buf) >= BATCH_SIZE:
                        psycopg2.extras.execute_values(cur, TRADES_SQL_PG, buf)
                        conn.commit(); pbar.update(len(buf)); buf.clear()
        if buf:
            psycopg2.extras.execute_values(cur, TRADES_SQL_PG, buf)
            conn.commit(); pbar.update(len(buf))

    # ── tickers ───────────────────────────────────────────
    print(f"  → tickers ({cfg['ticker_rows']:,}건)...")
    rows_per = cfg["ticker_rows"] // (len(exchanges) * len(pairs))
    ts_list  = gen_ts_list(rows_per)
    buf = []
    with tqdm(total=cfg["ticker_rows"], unit="rows", ncols=80) as pbar:
        for exc in exchanges:
            for base, quote in pairs:
                key = (base, quote)
                for ts in ts_list:
                    prices[key] = random_walk(prices[key])
                    buf.append(make_ticker(exc, base, quote, ts, prices[key]))
                    if len(buf) >= BATCH_SIZE:
                        psycopg2.extras.execute_values(cur, TICKERS_SQL_PG, buf)
                        conn.commit(); pbar.update(len(buf)); buf.clear()
        if buf:
            psycopg2.extras.execute_values(cur, TICKERS_SQL_PG, buf)
            conn.commit(); pbar.update(len(buf))

    # ── candles ───────────────────────────────────────────
    print(f"  → candles ({cfg['candle_rows']:,}건)...")
    rows_per = max(1, cfg["candle_rows"] // (len(exchanges) * len(pairs) * len(timeframes)))
    ts_list  = gen_ts_list(rows_per)
    buf = []
    with tqdm(total=cfg["candle_rows"], unit="rows", ncols=80) as pbar:
        for exc in exchanges:
            for base, quote in pairs:
                key = (base, quote)
                for tf in timeframes:
                    for ts in ts_list:
                        prices[key] = random_walk(prices[key])
                        buf.append(make_candle(exc, base, quote, tf, ts, prices[key]))
                        if len(buf) >= BATCH_SIZE:
                            psycopg2.extras.execute_values(cur, CANDLES_SQL_PG, buf)
                            conn.commit(); pbar.update(len(buf)); buf.clear()
        if buf:
            psycopg2.extras.execute_values(cur, CANDLES_SQL_PG, buf)
            conn.commit(); pbar.update(len(buf))

    cur.close(); conn.close()
    print(f"[{label}] 완료!")

# ── TimescaleDB INSERT ─────────────────────────────────────
def run_timescale(cfg: dict, scale: str):
    label = f"TimescaleDB [{scale}]"
    print(f"\n{'='*55}\n{label}\n{'='*55}")
    random.seed(RANDOM_SEED)   # 재현성: PostgreSQL 과 동일한 타임스탬프 시퀀스
    conn = psycopg2.connect(**TS_CONFIG)
    cur  = conn.cursor()

    exchanges  = cfg["exchanges"]
    pairs      = cfg["pairs"]
    timeframes = cfg["timeframes"]

    # ── trades ────────────────────────────────────────────
    print(f"  → trades ({cfg['trades_rows']:,}건)...")
    rows_per = cfg["trades_rows"] // (len(exchanges) * len(pairs))
    ts_list  = gen_ts_list(rows_per)
    buf = []
    prices = {(b, q): BASE_PRICES.get(b, 10000) if q == "KRW"
              else BASE_PRICES.get(b, 10000) / USD_TO_KRW
              for b, q in pairs}
    with tqdm(total=cfg["trades_rows"], unit="rows", ncols=80) as pbar:
        for exc in exchanges:
            for base, quote in pairs:
                key = (base, quote)
                for i, ts in enumerate(ts_list):
                    prices[key] = random_walk(prices[key])
                    buf.append(make_trade(exc, base, quote, ts, prices[key], i))
                    if len(buf) >= BATCH_SIZE:
                        psycopg2.extras.execute_values(cur, TRADES_SQL_TS, buf)
                        conn.commit(); pbar.update(len(buf)); buf.clear()
        if buf:
            psycopg2.extras.execute_values(cur, TRADES_SQL_TS, buf)
            conn.commit(); pbar.update(len(buf))

    # ── tickers ───────────────────────────────────────────
    print(f"  → tickers ({cfg['ticker_rows']:,}건)...")
    rows_per = cfg["ticker_rows"] // (len(exchanges) * len(pairs))
    ts_list  = gen_ts_list(rows_per)
    buf = []
    with tqdm(total=cfg["ticker_rows"], unit="rows", ncols=80) as pbar:
        for exc in exchanges:
            for base, quote in pairs:
                key = (base, quote)
                for ts in ts_list:
                    prices[key] = random_walk(prices[key])
                    buf.append(make_ticker(exc, base, quote, ts, prices[key]))
                    if len(buf) >= BATCH_SIZE:
                        psycopg2.extras.execute_values(cur, TICKERS_SQL_PG, buf)
                        conn.commit(); pbar.update(len(buf)); buf.clear()
        if buf:
            psycopg2.extras.execute_values(cur, TICKERS_SQL_PG, buf)
            conn.commit(); pbar.update(len(buf))

    # ── candles ───────────────────────────────────────────
    print(f"  → candles ({cfg['candle_rows']:,}건)...")
    rows_per = max(1, cfg["candle_rows"] // (len(exchanges) * len(pairs) * len(timeframes)))
    ts_list  = gen_ts_list(rows_per)
    buf = []
    with tqdm(total=cfg["candle_rows"], unit="rows", ncols=80) as pbar:
        for exc in exchanges:
            for base, quote in pairs:
                key = (base, quote)
                for tf in timeframes:
                    for ts in ts_list:
                        prices[key] = random_walk(prices[key])
                        buf.append(make_candle(exc, base, quote, tf, ts, prices[key]))
                        if len(buf) >= BATCH_SIZE:
                            psycopg2.extras.execute_values(cur, CANDLES_SQL_PG, buf)
                            conn.commit(); pbar.update(len(buf)); buf.clear()
        if buf:
            psycopg2.extras.execute_values(cur, CANDLES_SQL_PG, buf)
            conn.commit(); pbar.update(len(buf))

    cur.close(); conn.close()
    print(f"[{label}] 완료!")

# ── MySQL INSERT ───────────────────────────────────────────
TRADES_SQL_MY = """INSERT IGNORE INTO trades
    (`timestamp`,exchange,base_symbol,quote_symbol,trade_id,
     price,amount,cost,side)
    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)"""

TICKERS_SQL_MY = """INSERT IGNORE INTO tickers
    (`timestamp`,exchange,base_symbol,quote_symbol,
     `open`,high,low,`close`,last,previous_close,`change`,percentage,
     base_volume,quote_volume)
    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"""

CANDLES_SQL_MY = """INSERT IGNORE INTO candles
    (`timestamp`,exchange,base_symbol,quote_symbol,timeframe,
     `open`,high,low,`close`,volume)
    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"""

def run_mysql(cfg: dict, scale: str):
    label = f"MySQL [{scale}]"
    print(f"\n{'='*55}\n{label}\n{'='*55}")
    random.seed(RANDOM_SEED)   # 재현성: PostgreSQL / TimescaleDB 와 동일한 타임스탬프 시퀀스
    conn = mysql.connector.connect(**MY_CONFIG)
    cur  = conn.cursor()

    exchanges  = cfg["exchanges"]
    pairs      = cfg["pairs"]
    timeframes = cfg["timeframes"]

    prices = {(b, q): BASE_PRICES.get(b, 10000) if q == "KRW"
              else BASE_PRICES.get(b, 10000) / USD_TO_KRW
              for b, q in pairs}

    for table_label, sql, rows_key, make_fn, extra in [
        ("trades",  TRADES_SQL_MY,  "trades_rows",  "trade",  None),
        ("tickers", TICKERS_SQL_MY, "ticker_rows",  "ticker", None),
        ("candles", CANDLES_SQL_MY, "candle_rows",  "candle", timeframes),
    ]:
        total = cfg[rows_key]
        print(f"  → {table_label} ({total:,}건)...")
        denom = len(exchanges) * len(pairs) * (len(extra) if extra else 1)
        rows_per = max(1, total // denom)
        ts_list  = gen_ts_list(rows_per)
        buf = []
        with tqdm(total=total, unit="rows", ncols=80) as pbar:
            for exc in exchanges:
                for base, quote in pairs:
                    key = (base, quote)
                    loop_tf = extra if extra else [None]
                    for tf in loop_tf:
                        for i, ts in enumerate(ts_list):
                            prices[key] = random_walk(prices[key])
                            if make_fn == "trade":
                                row = make_trade(exc, base, quote, ts, prices[key], i)
                            elif make_fn == "ticker":
                                row = make_ticker(exc, base, quote, ts, prices[key])
                            else:
                                row = make_candle(exc, base, quote, tf, ts, prices[key])
                            buf.append(row)
                            if len(buf) >= BATCH_SIZE:
                                cur.executemany(sql, buf)
                                conn.commit(); pbar.update(len(buf)); buf.clear()
            if buf:
                cur.executemany(sql, buf)
                conn.commit(); pbar.update(len(buf))

    cur.close(); conn.close()
    print(f"[{label}] 완료!")

# ── 쓰기 벤치마크 (S5/S6/S7) ──────────────────────────────
def _worker(fn, results, errors, stop_event):
    """벤치마크 워커 스레드.

    수정 사항:
    - 성공한 연산만 results 에 추가 (이전: 예외 발생 시에도 시간을 기록해
      실패 연산이 TPS/평균에 포함되는 오류 있었음)
    - 실패한 연산은 errors 에 별도 기록 → 오류율 집계에 사용
    """
    while not stop_event.is_set():
        t0 = time.perf_counter()
        try:
            fn()
            results.append((time.perf_counter() - t0) * 1000)  # 성공만 기록
        except Exception as e:
            errors.append(str(e)[:80])   # 실패는 errors 에만 기록

def _run_bench(label, fn_or_fns, duration=BENCH_DURATION, n_threads=BENCH_THREADS):
    """벤치마크 실행.

    fn_or_fns:
      - callable 하나 → n_threads 개 스레드가 동일 함수 호출 (하위 호환)
      - callable 리스트 → 각 스레드에 대응하는 함수 1:1 매핑.
        이 경우 n_threads = len(fn_or_fns) 로 고정됨.

    per-thread 함수를 쓰면 각 스레드가 자신만의 DB 연결/커서를 소유할 수
    있어 psycopg2/mysql.connector 의 스레드 비안전 문제를 해결한다.
    """
    results = []
    errors  = []
    stop = threading.Event()

    if callable(fn_or_fns):
        fns = [fn_or_fns] * n_threads
    else:
        fns = list(fn_or_fns)
        n_threads = len(fns)

    threads = [threading.Thread(target=_worker, args=(fn, results, errors, stop))
               for fn in fns]
    for t in threads: t.start()
    time.sleep(duration)
    stop.set()
    for t in threads: t.join()

    total_ops  = len(results) + len(errors)
    error_rate = len(errors) / total_ops * 100 if total_ops else 0

    if not results:
        print(f"  [{label}] 성공 결과 없음 (오류 {len(errors):,}회)")
        return

    tps      = len(results) / duration
    avg      = statistics.mean(results)
    sorted_r = sorted(results)
    n        = len(sorted_r)
    # nearest-rank 방식: ceil(0.50 * n) - 1, ceil(0.99 * n) - 1
    p50 = sorted_r[max(0, math.ceil(0.50 * n) - 1)]
    p99 = sorted_r[max(0, math.ceil(0.99 * n) - 1)]

    print(f"\n  {'─'*52}")
    print(f"  {label}")
    print(f"  {'─'*52}")
    print(f"  성공: {len(results):,}회  |  오류: {len(errors):,}회  |  오류율: {error_rate:.1f}%")
    print(f"  TPS: {tps:.1f}  |  avg: {avg:.2f}ms  |  p50: {p50:.2f}ms  |  p99: {p99:.2f}ms")

def run_write_benchmarks(db: str):
    print(f"\n{'='*55}")
    print(f"쓰기 벤치마크 S5/S6 — {BENCH_THREADS}T × {BENCH_DURATION}s")
    print(f"{'='*55}")
    exc, base, quote = "upbit", "BTC", "KRW"

    # ── 팩토리 함수 패턴 ─────────────────────────────────────
    # psycopg2 Connection / Cursor 는 스레드 비안전(thread-unsafe).
    # 스레드별 독립 연결을 생성해 공유 없이 동작하게 한다.
    # trade_id 에 threading.get_ident() 를 포함해 스레드 간 중복을 방지.

    if db in ("all", "postgres"):
        def _make_pg_single():
            _conn = psycopg2.connect(**PG_CONFIG)
            _conn.autocommit = False
            _cur = _conn.cursor()
            _idx = [0]
            def fn():
                p = random.uniform(80000000, 100000000)
                a = round(random.uniform(0.001, 1.0), 12)
                _idx[0] += 1
                _cur.execute(
                    """INSERT INTO trades
                       (timestamp,exchange,base_symbol,quote_symbol,trade_id,
                        price,amount,cost,side)
                       VALUES (NOW(),%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT DO NOTHING""",
                    (exc, base, quote,
                     f"bench_s_{threading.get_ident()}_{_idx[0]}_{time.time()}",
                     round(p,8), a, round(p*a,12), random.choice(["buy","sell"]))
                )
                _conn.commit()
            return fn, _conn

        def _make_pg_batch():
            _conn = psycopg2.connect(**PG_CONFIG)
            _conn.autocommit = False
            _cur = _conn.cursor()
            _idx = [0]
            def fn():
                rows = []
                for i in range(10):
                    p = random.uniform(80000000, 100000000)
                    a = round(random.uniform(0.001, 1.0), 12)
                    _idx[0] += 1
                    rows.append((datetime.now(), exc, base, quote,
                                  f"bench_b_{threading.get_ident()}_{_idx[0]}_{i}",
                                  round(p,8), a, round(p*a,12),
                                  random.choice(["buy","sell"])))
                psycopg2.extras.execute_values(_cur,
                    """INSERT INTO trades
                       (timestamp,exchange,base_symbol,quote_symbol,trade_id,
                        price,amount,cost,side) VALUES %s
                       ON CONFLICT DO NOTHING""", rows)
                _conn.commit()
            return fn, _conn

        pairs_s = [_make_pg_single() for _ in range(BENCH_THREADS)]
        _run_bench("PostgreSQL — S5 단건 INSERT", [f for f, _ in pairs_s])
        for _, c in pairs_s: c.close()

        pairs_b = [_make_pg_batch() for _ in range(BENCH_THREADS)]
        _run_bench("PostgreSQL — S6 배치 INSERT (10행/회)", [f for f, _ in pairs_b])
        for _, c in pairs_b: c.close()

    if db in ("all", "mysql"):
        def _make_my_single():
            _conn = mysql.connector.connect(**MY_CONFIG)
            _cur = _conn.cursor()
            _idx = [0]
            def fn():
                p = random.uniform(80000000, 100000000)
                a = round(random.uniform(0.001, 1.0), 12)
                _idx[0] += 1
                _cur.execute(
                    """INSERT IGNORE INTO trades
                       (`timestamp`,exchange,base_symbol,quote_symbol,trade_id,
                        price,amount,cost,side)
                       VALUES (NOW(),%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (exc, base, quote,
                     f"bench_s_{threading.get_ident()}_{_idx[0]}_{time.time()}",
                     round(p,8), a, round(p*a,12), random.choice(["buy","sell"]))
                )
                _conn.commit()
            return fn, _conn

        def _make_my_batch():
            _conn = mysql.connector.connect(**MY_CONFIG)
            _cur = _conn.cursor()
            _idx = [0]
            def fn():
                rows = []
                for i in range(10):
                    p = random.uniform(80000000, 100000000)
                    a = round(random.uniform(0.001, 1.0), 12)
                    _idx[0] += 1
                    rows.append((datetime.now(), exc, base, quote,
                                  f"bench_b_{threading.get_ident()}_{_idx[0]}_{i}",
                                  round(p,8), a, round(p*a,12),
                                  random.choice(["buy","sell"])))
                _cur.executemany(
                    """INSERT IGNORE INTO trades
                       (`timestamp`,exchange,base_symbol,quote_symbol,trade_id,
                        price,amount,cost,side)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""", rows)
                _conn.commit()
            return fn, _conn

        pairs_s = [_make_my_single() for _ in range(BENCH_THREADS)]
        _run_bench("MySQL — S5 단건 INSERT", [f for f, _ in pairs_s])
        for _, c in pairs_s: c.close()

        pairs_b = [_make_my_batch() for _ in range(BENCH_THREADS)]
        _run_bench("MySQL — S6 배치 INSERT (10행/회)", [f for f, _ in pairs_b])
        for _, c in pairs_b: c.close()

    if db in ("all", "timescale"):
        def _make_ts_single():
            _conn = psycopg2.connect(**TS_CONFIG)
            _conn.autocommit = False
            _cur = _conn.cursor()
            _idx = [0]
            def fn():
                p = random.uniform(80000000, 100000000)
                a = round(random.uniform(0.001, 1.0), 12)
                _idx[0] += 1
                _cur.execute(
                    """INSERT INTO trades
                       (timestamp,exchange,base_symbol,quote_symbol,trade_id,
                        price,amount,cost,side)
                       VALUES (NOW(),%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT DO NOTHING""",
                    (exc, base, quote,
                     f"bench_s_{threading.get_ident()}_{_idx[0]}_{time.time()}",
                     round(p,8), a, round(p*a,12), random.choice(["buy","sell"]))
                )
                _conn.commit()
            return fn, _conn

        def _make_ts_batch():
            _conn = psycopg2.connect(**TS_CONFIG)
            _conn.autocommit = False
            _cur = _conn.cursor()
            _idx = [0]
            def fn():
                rows = []
                for i in range(10):
                    p = random.uniform(80000000, 100000000)
                    a = round(random.uniform(0.001, 1.0), 12)
                    _idx[0] += 1
                    rows.append((datetime.now(), exc, base, quote,
                                  f"bench_b_{threading.get_ident()}_{_idx[0]}_{i}",
                                  round(p,8), a, round(p*a,12),
                                  random.choice(["buy","sell"])))
                psycopg2.extras.execute_values(_cur,
                    """INSERT INTO trades
                       (timestamp,exchange,base_symbol,quote_symbol,trade_id,
                        price,amount,cost,side) VALUES %s
                       ON CONFLICT DO NOTHING""", rows)
                _conn.commit()
            return fn, _conn

        pairs_s = [_make_ts_single() for _ in range(BENCH_THREADS)]
        _run_bench("TimescaleDB — S5 단건 INSERT", [f for f, _ in pairs_s])
        for _, c in pairs_s: c.close()

        pairs_b = [_make_ts_batch() for _ in range(BENCH_THREADS)]
        _run_bench("TimescaleDB — S6 배치 INSERT (10행/회)", [f for f, _ in pairs_b])
        for _, c in pairs_b: c.close()

def run_update_benchmarks(db: str):
    """S7 UPDATE 벤치마크.

    이전 구현의 두 가지 문제:
    1) 모든 스레드가 하나의 Connection/Cursor 를 공유 → thread-unsafe,
       실제로는 GIL 경합 + 커넥션 직렬화 → 동시성 없이 순차 실행과 동일.
    2) 모든 스레드가 동일한 5000개 rows 에서 RANDOM PICK → 같은 행을
       여러 스레드가 동시에 업데이트 → Row Lock 경합이 발생해 실제
       UPDATE throughput 이 아닌 "락 대기 시간"을 측정하게 됨.

    수정:
    - 각 스레드에 독립 Connection 할당 (thread-safe)
    - TARGETS_PER_THREAD 개씩 서로 다른 행을 사전에 파티셔닝
      → 스레드 간 동일 행 충돌 없이 순수 UPDATE I/O 성능 측정
    """
    print(f"\n{'='*55}")
    print(f"UPDATE 벤치마크 S7 — {BENCH_THREADS}T × {BENCH_DURATION}s")
    print(f"{'='*55}")

    TARGETS_PER_THREAD = 200   # 스레드당 전용 행 수
    total_targets = BENCH_THREADS * TARGETS_PER_THREAD

    if db in ("all", "postgres"):
        # 1) 타겟 행 수집 + 파티셔닝
        _conn = psycopg2.connect(**PG_CONFIG)
        _cur  = _conn.cursor()
        _cur.execute(f"""SELECT exchange, trade_id FROM trades
                         ORDER BY RANDOM() LIMIT {total_targets}""")
        all_targets = _cur.fetchall()
        _cur.close(); _conn.close()

        if not all_targets:
            print("  [PG S7] 데이터 없음 — 먼저 데이터 생성 필요")
        else:
            # 라운드로빈 분배: [0::N], [1::N], ..., [(N-1)::N]
            partitions = [all_targets[i::BENCH_THREADS] for i in range(BENCH_THREADS)]

            def _make_pg_update(my_targets):
                _conn = psycopg2.connect(**PG_CONFIG)
                _conn.autocommit = False
                _cur  = _conn.cursor()
                def fn():
                    exc, tid = random.choice(my_targets)
                    p = round(random.uniform(80000000, 100000000), 8)
                    _cur.execute(
                        "UPDATE trades SET price=%s WHERE exchange=%s AND trade_id=%s",
                        (p, exc, tid))
                    _conn.commit()
                return fn, _conn

            pairs = [_make_pg_update(partitions[i]) for i in range(BENCH_THREADS)]
            _run_bench("PostgreSQL — S7 단건 UPDATE", [f for f, _ in pairs])
            for _, c in pairs: c.close()

    if db in ("all", "timescale"):
        # TimescaleDB PK: (exchange, trade_id, timestamp) — WHERE 절에 timestamp 필수
        _conn = psycopg2.connect(**TS_CONFIG)
        _cur  = _conn.cursor()
        _cur.execute(f"""SELECT exchange, trade_id, timestamp FROM trades
                         ORDER BY RANDOM() LIMIT {total_targets}""")
        all_targets = _cur.fetchall()
        _cur.close(); _conn.close()

        if not all_targets:
            print("  [TS S7] 데이터 없음 — 먼저 데이터 생성 필요")
        else:
            partitions = [all_targets[i::BENCH_THREADS] for i in range(BENCH_THREADS)]

            def _make_ts_update(my_targets):
                _conn = psycopg2.connect(**TS_CONFIG)
                _conn.autocommit = False
                _cur  = _conn.cursor()
                def fn():
                    exc, tid, ts = random.choice(my_targets)
                    p = round(random.uniform(80000000, 100000000), 8)
                    # hypertable PK 에 timestamp 포함 → WHERE 에도 포함해야 Index Scan
                    _cur.execute(
                        "UPDATE trades SET price=%s "
                        "WHERE exchange=%s AND trade_id=%s AND timestamp=%s",
                        (p, exc, tid, ts))
                    _conn.commit()
                return fn, _conn

            pairs = [_make_ts_update(partitions[i]) for i in range(BENCH_THREADS)]
            _run_bench("TimescaleDB — S7 단건 UPDATE", [f for f, _ in pairs])
            for _, c in pairs: c.close()

    if db in ("all", "mysql"):
        _conn = mysql.connector.connect(**MY_CONFIG)
        _cur  = _conn.cursor()
        _cur.execute(f"""SELECT exchange, trade_id FROM trades
                         ORDER BY RAND() LIMIT {total_targets}""")
        all_targets = _cur.fetchall()
        _cur.close(); _conn.close()

        if not all_targets:
            print("  [MySQL S7] 데이터 없음 — 먼저 데이터 생성 필요")
        else:
            partitions = [all_targets[i::BENCH_THREADS] for i in range(BENCH_THREADS)]

            def _make_my_update(my_targets):
                _conn = mysql.connector.connect(**MY_CONFIG)
                _cur  = _conn.cursor()
                def fn():
                    exc, tid = random.choice(my_targets)
                    p = round(random.uniform(80000000, 100000000), 8)
                    _cur.execute(
                        "UPDATE trades SET price=%s WHERE exchange=%s AND trade_id=%s",
                        (p, exc, tid))
                    _conn.commit()
                return fn, _conn

            pairs = [_make_my_update(partitions[i]) for i in range(BENCH_THREADS)]
            _run_bench("MySQL — S7 단건 UPDATE", [f for f, _ in pairs])
            for _, c in pairs: c.close()

# ── 읽기 벤치마크 (S1~S4) ──────────────────────────────────
def _run_read_bench(label, fn):
    """단일 스레드 읽기 벤치마크.

    - 워밍업(READ_WARMUP 회): OS 페이지 캐시와 DB 버퍼 풀을 안정시킴.
      결과에 미포함.
    - 측정(READ_RUNS 회): 각 회차의 wall-clock 시간을 기록.
    - Python 레벨 측정이므로 execute() + fetchall() 전체 시간 포함.
      (네트워크 오버헤드는 localhost 기준 무시 가능 수준)
    """
    row_count = 0
    for _ in range(READ_WARMUP):
        try:
            row_count = fn()
        except Exception as e:
            print(f"  [{label}] 워밍업 오류: {e}")
            return

    times = []
    for _ in range(READ_RUNS):
        t0 = time.perf_counter()
        try:
            row_count = fn()
        except Exception as e:
            print(f"  [{label}] 측정 오류: {e}")
            return
        times.append((time.perf_counter() - t0) * 1000)

    n        = len(times)
    avg      = statistics.mean(times)
    med      = statistics.median(times)
    mn       = min(times)
    mx       = max(times)
    p99      = sorted(times)[max(0, math.ceil(0.99 * n) - 1)]

    print(f"\n  {'─'*52}")
    print(f"  {label}  [{row_count:,}행 반환]")
    print(f"  {'─'*52}")
    print(f"  avg: {avg:.3f}ms  |  median: {med:.3f}ms  |  p99: {p99:.3f}ms")
    print(f"  min: {mn:.3f}ms  |  max: {mx:.3f}ms")
    print(f"  (워밍업 {READ_WARMUP}회 제외, 측정 {READ_RUNS}회)")


def _get_ts_plan_breakdown(cur, query, params=None):
    """TimescaleDB EXPLAIN ANALYZE 로 Planning / Execution Time 추출.

    Python wall-clock 측정과 별개로 한 번 실행해 플래너 비용을 분리한다.
    ad-hoc 쿼리 환경(매번 플랜 재수립)을 시뮬레이션하므로
    커넥션마다 새 EXPLAIN ANALYZE 를 실행해야 정확함.
    """
    explain_sql = f"EXPLAIN (ANALYZE, TIMING, FORMAT TEXT) {query}"
    cur.execute(explain_sql, params)
    plan_lines = [r[0] for r in cur.fetchall()]
    plan_text  = "\n".join(plan_lines)

    planning  = re.search(r"Planning Time:\s*([\d.]+)\s*ms",  plan_text)
    execution = re.search(r"Execution Time:\s*([\d.]+)\s*ms", plan_text)
    plan_ms = float(planning.group(1))  if planning  else None
    exec_ms = float(execution.group(1)) if execution else None
    return plan_ms, exec_ms


def run_read_benchmarks(db: str):
    """S1~S4 읽기 벤치마크 자동 실행.

    기존 문제: S1~S4 결과는 수동으로 psql/mysql CLI 에서 측정 후 README 에
    기입했기 때문에 재현이 불가능하고 측정 조건(캐시 상태, 워밍업 여부)이
    DB마다 달랐음.

    수정: 동일 Python 프로세스에서 세 DB 를 순서대로 측정.
    - 워밍업 READ_WARMUP 회 → 측정 READ_RUNS 회
    - S2 는 데이터 범위 내 고정 날짜(S2_FROM_PG / S2_FROM_MY) 사용
    - TimescaleDB 는 추가로 EXPLAIN ANALYZE 로 Planning / Execution 분리 출력
    """
    print(f"\n{'='*55}")
    print(f"읽기 벤치마크 S1~S4  (워밍업 {READ_WARMUP}회 / 측정 {READ_RUNS}회)")
    print(f"{'='*55}")

    # ── PostgreSQL ─────────────────────────────────────────
    if db in ("all", "postgres"):
        print(f"\n{'─'*55}\n  [PostgreSQL]\n{'─'*55}")
        conn = psycopg2.connect(**PG_CONFIG)
        cur  = conn.cursor()

        def pg_s1():
            cur.execute("""
                SELECT * FROM trades
                WHERE exchange='upbit' AND base_symbol='BTC' AND quote_symbol='KRW'
                ORDER BY timestamp DESC LIMIT 20""")
            return len(cur.fetchall())

        def pg_s2():
            cur.execute("""
                SELECT * FROM trades
                WHERE exchange='binance' AND base_symbol='BTC' AND quote_symbol='USDT'
                  AND timestamp BETWEEN %s AND %s
                ORDER BY timestamp DESC""",
                (S2_FROM_PG, S2_TO_PG))
            return len(cur.fetchall())

        def pg_s3():
            cur.execute("""
                SELECT * FROM candles
                WHERE exchange='upbit' AND base_symbol='BTC'
                  AND quote_symbol='KRW' AND timeframe='1h'
                ORDER BY timestamp DESC LIMIT 200""")
            return len(cur.fetchall())

        def pg_s4():
            cur.execute("""
                SELECT DISTINCT ON (exchange, quote_symbol)
                    exchange, base_symbol, quote_symbol, last, timestamp
                FROM tickers
                WHERE base_symbol = 'BTC'
                ORDER BY exchange, quote_symbol, timestamp DESC""")
            return len(cur.fetchall())

        _run_read_bench("PostgreSQL — S1 최신 20건",        pg_s1)
        _run_read_bench("PostgreSQL — S2 날짜 범위 체결",   pg_s2)
        _run_read_bench("PostgreSQL — S3 캔들 200개",       pg_s3)
        _run_read_bench("PostgreSQL — S4 현재가 스냅샷",    pg_s4)
        cur.close(); conn.close()

    # ── TimescaleDB ────────────────────────────────────────
    if db in ("all", "timescale"):
        print(f"\n{'─'*55}\n  [TimescaleDB]\n{'─'*55}")
        conn = psycopg2.connect(**TS_CONFIG)
        cur  = conn.cursor()

        # TS 쿼리 (PG 와 동일, DISTINCT ON 포함)
        S1_SQL = """
            SELECT * FROM trades
            WHERE exchange='upbit' AND base_symbol='BTC' AND quote_symbol='KRW'
            ORDER BY timestamp DESC LIMIT 20"""
        S2_SQL = """
            SELECT * FROM trades
            WHERE exchange='binance' AND base_symbol='BTC' AND quote_symbol='USDT'
              AND timestamp BETWEEN %s AND %s
            ORDER BY timestamp DESC"""
        S3_SQL = """
            SELECT * FROM candles
            WHERE exchange='upbit' AND base_symbol='BTC'
              AND quote_symbol='KRW' AND timeframe='1h'
            ORDER BY timestamp DESC LIMIT 200"""
        S4_SQL = """
            SELECT DISTINCT ON (exchange, quote_symbol)
                exchange, base_symbol, quote_symbol, last, timestamp
            FROM tickers
            WHERE base_symbol = 'BTC'
            ORDER BY exchange, quote_symbol, timestamp DESC"""

        def ts_s1():
            cur.execute(S1_SQL); return len(cur.fetchall())
        def ts_s2():
            cur.execute(S2_SQL, (S2_FROM_PG, S2_TO_PG)); return len(cur.fetchall())
        def ts_s3():
            cur.execute(S3_SQL); return len(cur.fetchall())
        def ts_s4():
            cur.execute(S4_SQL); return len(cur.fetchall())

        _run_read_bench("TimescaleDB — S1 최신 20건",       ts_s1)
        _run_read_bench("TimescaleDB — S2 날짜 범위 체결",  ts_s2)
        _run_read_bench("TimescaleDB — S3 캔들 200개",      ts_s3)
        _run_read_bench("TimescaleDB — S4 현재가 스냅샷",   ts_s4)

        # ── Planning Time 분석 (ad-hoc 환경 재현) ─────────
        print(f"\n  [TimescaleDB — EXPLAIN ANALYZE Planning/Execution 분리]")
        for label, sql, params in [
            ("S1", S1_SQL, None),
            ("S2", S2_SQL, (S2_FROM_PG, S2_TO_PG)),
            ("S3", S3_SQL, None),
            ("S4", S4_SQL, None),
        ]:
            try:
                plan_ms, exec_ms = _get_ts_plan_breakdown(cur, sql, params)
                total = (plan_ms or 0) + (exec_ms or 0)
                print(f"  {label}: exec={exec_ms:.2f}ms  plan={plan_ms:.2f}ms  "
                      f"ad-hoc합계≈{total:.2f}ms")
            except Exception as e:
                print(f"  {label}: EXPLAIN 오류 — {e}")

        cur.close(); conn.close()

    # ── MySQL ──────────────────────────────────────────────
    if db in ("all", "mysql"):
        print(f"\n{'─'*55}\n  [MySQL]\n{'─'*55}")
        conn = mysql.connector.connect(**MY_CONFIG)
        cur  = conn.cursor()

        def my_s1():
            cur.execute("""
                SELECT * FROM trades
                WHERE exchange='upbit' AND base_symbol='BTC' AND quote_symbol='KRW'
                ORDER BY `timestamp` DESC LIMIT 20""")
            return len(cur.fetchall())

        def my_s2():
            # MySQL DATETIME(3): TZ 없는 포맷 사용
            cur.execute("""
                SELECT * FROM trades
                WHERE exchange='binance' AND base_symbol='BTC' AND quote_symbol='USDT'
                  AND `timestamp` BETWEEN %s AND %s
                ORDER BY `timestamp` DESC""",
                (S2_FROM_MY, S2_TO_MY))
            return len(cur.fetchall())

        def my_s3():
            cur.execute("""
                SELECT * FROM candles
                WHERE exchange='upbit' AND base_symbol='BTC'
                  AND quote_symbol='KRW' AND timeframe='1h'
                ORDER BY `timestamp` DESC LIMIT 200""")
            return len(cur.fetchall())

        def my_s4():
            # MySQL: DISTINCT ON 미지원 → JOIN + GROUP BY 서브쿼리
            cur.execute("""
                SELECT t.exchange, t.base_symbol, t.quote_symbol,
                       t.last, t.`timestamp`
                FROM tickers t
                JOIN (
                    SELECT exchange, quote_symbol, MAX(`timestamp`) AS latest
                    FROM tickers
                    WHERE base_symbol = 'BTC'
                    GROUP BY exchange, quote_symbol
                ) sub ON t.exchange      = sub.exchange
                      AND t.quote_symbol = sub.quote_symbol
                      AND t.`timestamp`  = sub.latest
                WHERE t.base_symbol = 'BTC'""")
            return len(cur.fetchall())

        _run_read_bench("MySQL — S1 최신 20건",       my_s1)
        _run_read_bench("MySQL — S2 날짜 범위 체결",  my_s2)
        _run_read_bench("MySQL — S3 캔들 200개",      my_s3)
        _run_read_bench("MySQL — S4 현재가 스냅샷",   my_s4)
        cur.close(); conn.close()


# ── 엔트리포인트 ───────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scale", choices=["small", "medium"], required=True)
    parser.add_argument("--db", choices=["all", "postgres", "timescale", "mysql"], default="all")
    parser.add_argument("--benchmark-write",  action="store_true",
                        help="S5/S6: INSERT TPS 측정")
    parser.add_argument("--benchmark-update", action="store_true",
                        help="S7: UPDATE TPS 측정")
    parser.add_argument("--benchmark-read",   action="store_true",
                        help="S1~S4: SELECT 응답시간 측정 (워밍업 후 10회 평균)")
    args = parser.parse_args()

    cfg = SCALES[args.scale]
    print(f"\n스케일   : {args.scale}")
    print(f"거래소   : {cfg['exchanges']}")
    print(f"페어     : {len(cfg['pairs'])}개  {cfg['pairs']}")
    print(f"trades   : {cfg['trades_rows']:,}건")
    print(f"tickers  : {cfg['ticker_rows']:,}건")
    print(f"candles  : {cfg['candle_rows']:,}건")

    if args.benchmark_write:
        run_write_benchmarks(args.db)
    elif args.benchmark_update:
        run_update_benchmarks(args.db)
    elif args.benchmark_read:
        run_read_benchmarks(args.db)
    else:
        if args.db in ("all", "postgres"):
            run_postgres(cfg, args.scale)
        if args.db in ("all", "timescale"):
            run_timescale(cfg, args.scale)
        if args.db in ("all", "mysql"):
            run_mysql(cfg, args.scale)
        print("\n✅ 데이터 생성 완료!")

if __name__ == "__main__":
    main()

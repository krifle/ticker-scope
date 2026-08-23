from __future__ import annotations

from datetime import date, datetime
from functools import lru_cache
from typing import Iterable

import holidays
import pandas as pd


CALENDAR_DAY = "calendar_day"
US_STOCK_MARKET = "us_stock_market"
KOREA_STOCK_MARKET = "korea_stock_market"
CRYPTO_24_7 = "crypto_24_7"
AUTO_BY_TICKER = "auto_by_ticker"

CRYPTO_QUOTE_SUFFIXES = (
    "-USD",
    "-EUR",
    "-GBP",
    "-JPY",
    "-KRW",
    "-CAD",
    "-AUD",
    "-CNY",
    "-BTC",
    "-ETH",
)

DATE_POLICY_OPTIONS = (
    AUTO_BY_TICKER,
    US_STOCK_MARKET,
    KOREA_STOCK_MARKET,
    CRYPTO_24_7,
    CALENDAR_DAY,
)

DATE_POLICY_LABELS = {
    AUTO_BY_TICKER: "Auto by ticker",
    US_STOCK_MARKET: "US stock trading days",
    KOREA_STOCK_MARKET: "Korea stock trading days",
    CRYPTO_24_7: "Crypto 24/7 · UTC",
    CALENDAR_DAY: "Daily calendar days",
}


def date_policy_label(value: str) -> str:
    return DATE_POLICY_LABELS.get(value, value)


def normalize_date_policy(value: str | None) -> str:
    if value is None:
        return CALENDAR_DAY

    normalized = value.strip().lower()
    aliases = {
        "d": CALENDAR_DAY,
        "day": CALENDAR_DAY,
        "daily": CALENDAR_DAY,
        "calendar": CALENDAR_DAY,
        "calendar_day": CALENDAR_DAY,
        "calendar_days": CALENDAR_DAY,
        "auto": AUTO_BY_TICKER,
        "auto_by_ticker": AUTO_BY_TICKER,
        "symbol": AUTO_BY_TICKER,
        "ticker": AUTO_BY_TICKER,
        "stock": US_STOCK_MARKET,
        "market": US_STOCK_MARKET,
        "trading": US_STOCK_MARKET,
        "business": US_STOCK_MARKET,
        "us_stock": US_STOCK_MARKET,
        "us_stock_market": US_STOCK_MARKET,
        "us_market": US_STOCK_MARKET,
        "nyse": US_STOCK_MARKET,
        "korea_stock": KOREA_STOCK_MARKET,
        "korea_stock_market": KOREA_STOCK_MARKET,
        "kr_stock": KOREA_STOCK_MARKET,
        "kr_market": KOREA_STOCK_MARKET,
        "korean_stock": KOREA_STOCK_MARKET,
        "korean_market": KOREA_STOCK_MARKET,
        "krx": KOREA_STOCK_MARKET,
        "kospi": KOREA_STOCK_MARKET,
        "kosdaq": KOREA_STOCK_MARKET,
        "crypto": CRYPTO_24_7,
        "crypto_24_7": CRYPTO_24_7,
        "crypto_utc": CRYPTO_24_7,
        "24_7": CRYPTO_24_7,
    }
    if normalized in aliases:
        return aliases[normalized]
    raise ValueError(f"Unsupported date policy: {value}")


def resolve_date_policy_for_symbol(symbol: str, date_policy: str | None) -> str:
    policy = normalize_date_policy(date_policy)
    if policy != AUTO_BY_TICKER:
        return policy

    normalized_symbol = symbol.strip().upper()
    if normalized_symbol.endswith((".KS", ".KQ")):
        return KOREA_STOCK_MARKET
    if is_crypto_symbol(normalized_symbol):
        return CRYPTO_24_7
    return US_STOCK_MARKET


def is_crypto_symbol(symbol: str) -> bool:
    normalized_symbol = symbol.strip().upper()
    return any(
        normalized_symbol.endswith(suffix) and len(normalized_symbol) > len(suffix)
        for suffix in CRYPTO_QUOTE_SUFFIXES
    )


def make_future_dataframe(
    prophet_df: pd.DataFrame,
    periods: int,
    date_policy: str = CALENDAR_DAY,
    include_history: bool = True,
) -> pd.DataFrame:
    if "ds" not in prophet_df.columns:
        raise ValueError("Prophet input must include a ds column.")
    if periods < 0:
        raise ValueError("periods must be greater than or equal to 0.")

    history_dates = _normalize_datetime_series(prophet_df["ds"])
    if history_dates.empty:
        raise ValueError("Prophet input data is empty.")

    future_dates = make_future_dates(
        last_date=history_dates.max(),
        periods=periods,
        date_policy=date_policy,
    )
    frames = []
    if include_history:
        frames.append(history_dates)
    if not future_dates.empty:
        frames.append(future_dates)

    if not frames:
        return pd.DataFrame({"ds": pd.Series(dtype="datetime64[ns]")})

    dates = pd.concat(frames, ignore_index=True).drop_duplicates().sort_values()
    return pd.DataFrame({"ds": dates.reset_index(drop=True)})


def make_future_dates(
    last_date: date | datetime | pd.Timestamp,
    periods: int,
    date_policy: str = CALENDAR_DAY,
) -> pd.Series:
    if periods < 0:
        raise ValueError("periods must be greater than or equal to 0.")
    if periods == 0:
        return pd.Series(dtype="datetime64[ns]")

    policy = normalize_date_policy(date_policy)
    last_timestamp = _normalize_timestamp(last_date)
    if policy in (CALENDAR_DAY, CRYPTO_24_7):
        return pd.Series(
            pd.date_range(
                start=last_timestamp + pd.Timedelta(days=1),
                periods=periods,
                freq="D",
            )
        )

    dates: list[pd.Timestamp] = []
    current = last_timestamp
    while len(dates) < periods:
        current += pd.Timedelta(days=1)
        if is_stock_trading_day(current, policy):
            dates.append(current)
    return pd.Series(dates, dtype="datetime64[ns]")


def expected_dates_between(
    start_date: date | datetime | pd.Timestamp,
    end_date: date | datetime | pd.Timestamp,
    date_policy: str = US_STOCK_MARKET,
) -> list[date]:
    start_timestamp = _normalize_timestamp(start_date)
    end_timestamp = _normalize_timestamp(end_date)
    if start_timestamp > end_timestamp:
        return []

    policy = normalize_date_policy(date_policy)
    dates = pd.date_range(start=start_timestamp, end=end_timestamp, freq="D")
    if policy in (CALENDAR_DAY, CRYPTO_24_7):
        return [item.date() for item in dates]

    return [item.date() for item in dates if is_stock_trading_day(item, policy)]


def next_expected_date(
    value: date | datetime | pd.Timestamp,
    date_policy: str = US_STOCK_MARKET,
) -> date:
    policy = normalize_date_policy(date_policy)
    current = _normalize_timestamp(value)
    while True:
        current += pd.Timedelta(days=1)
        if policy in (CALENDAR_DAY, CRYPTO_24_7) or is_stock_trading_day(
            current,
            policy,
        ):
            return current.date()


def is_stock_trading_day(
    value: date | datetime | pd.Timestamp,
    date_policy: str,
) -> bool:
    policy = normalize_date_policy(date_policy)
    if policy == US_STOCK_MARKET:
        return is_us_stock_trading_day(value)
    if policy == KOREA_STOCK_MARKET:
        return is_korea_stock_trading_day(value)
    if policy == AUTO_BY_TICKER:
        raise ValueError("Auto date policy requires a ticker symbol.")
    if policy in (CALENDAR_DAY, CRYPTO_24_7):
        return True
    raise ValueError(f"Unsupported date policy: {date_policy}")


def is_us_stock_trading_day(value: date | datetime | pd.Timestamp) -> bool:
    normalized = _normalize_timestamp(value).date()
    if normalized.weekday() >= 5:
        return False
    return normalized not in _nyse_holiday_dates((normalized.year,))


def is_korea_stock_trading_day(value: date | datetime | pd.Timestamp) -> bool:
    normalized = _normalize_timestamp(value).date()
    if normalized.weekday() >= 5:
        return False
    return normalized not in _korea_stock_holiday_dates((normalized.year,))


@lru_cache(maxsize=16)
def _nyse_holiday_dates(years: tuple[int, ...]) -> set[date]:
    return set(holidays.financial_holidays("NYSE", years=years).keys())


@lru_cache(maxsize=16)
def _korea_stock_holiday_dates(years: tuple[int, ...]) -> set[date]:
    holiday_dates = set(holidays.country_holidays("KR", years=years).keys())
    for year in years:
        holiday_dates.add(date(year, 5, 1))
        holiday_dates.add(date(year, 12, 31))
    return holiday_dates


def _normalize_datetime_series(values: Iterable[object]) -> pd.Series:
    series = pd.Series(pd.to_datetime(values, errors="coerce"))
    series = series.dropna()
    if getattr(series.dt, "tz", None) is None:
        series = series.dt.tz_localize(None)
    else:
        series = series.dt.tz_convert(None)
    series = series.dt.normalize()
    return series.drop_duplicates().sort_values().reset_index(drop=True)


def _normalize_timestamp(value: date | datetime | pd.Timestamp) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tz is not None:
        timestamp = timestamp.tz_convert(None)
    return timestamp.normalize()

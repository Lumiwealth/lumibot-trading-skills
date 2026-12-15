# Crypto strategies in LumiBot

Use with the `lumibot-strategy-building` skill for spot crypto, crypto quote
assets and crypto perpetual futures.

For ordered rally/retracement requests, inspect the tested
`strategy-building-core:references/templates/ordered-retracement.py`. Configure
the actual asset/quote, native quantity, rolling lookback, candle size and any
requested minimum rally; its Limits explain the supported order policy.

## Crypto spot assets

- The `Asset` symbol is the base coin only:
  `Asset("BTC", asset_type=Asset.AssetType.CRYPTO)`.
- The quote is a separate asset, for example
  `Asset("USD", asset_type=Asset.AssetType.FOREX)` for BTC/USD, or the
  requested quote such as USDT or EUR.
- Never use pair strings such as `BTC-USD`, `BTC/USD`, `BTCUSD`, `BTC/EUR` or
  `BTCEUR` as the symbol. The runner then looks for a nonexistent asset such as
  `BTC-USD/USD` and the backtest can finish with no trades.
- Preserve the requested quote. Do not silently convert BTC/EUR to BTC/USD.
- If you set a quote asset, set it for both the backtest call and the live
  strategy construction.

## Market hours and data

- Crypto trades around the clock. Call `self.set_market("24/7")` in
  `initialize`; without it the strategy stops at the stock market close.
- Keep `datasource_class=None` in the backtest harness so the environment picks
  the provider. BotSpot Auto routes spot crypto to a managed source.
- Avoid huge history requests; request the lookback you need plus a buffer.

## Quantities

- Crypto allows fractional quantities (0.5 BTC, 0.01 ETH). Keep enough decimal
  places; LumiBot rounds to what the venue accepts, but rounding too coarsely
  yourself can make an order too small to fill.
- Size from confirmed cash and include fees.

## Crypto perpetual futures

- Use the full pair symbol with the futures type, for example
  `Asset("BTCUSDT", asset_type=Asset.AssetType.CRYPTO_FUTURE)` (ETHUSDT and
  SOLUSDT work the same way). The default quote for USDT-margined perpetuals is
  `Asset("USDT", Asset.AssetType.CRYPTO)`.
- Close positions with `self.close_position(asset)`. On some venues a
  `submit_order` on the opposite side opens a new position instead of closing.
  Use `close_position` to exit, then `submit_order` to open the next position.
- In backtests, LumiBot loads real Binance USD-M and COIN-M perpetual bulk
  klines, hourly mark prices, and funding history for
  `Asset.AssetType.CRYPTO_FUTURE` and models margin accounting, leverage,
  liquidation, and funding (it never substitutes spot prices). Keep
  `datasource_class=None`.
- For live trading, if direct perpetual prices are unavailable, read spot with
  `Asset("BTC", asset_type=Asset.AssetType.CRYPTO)` and place orders with the
  futures asset.
- Always pass `quote_asset=Asset("USDT", asset_type=Asset.AssetType.CRYPTO)`
  (or `USDC`) in BOTH `.backtest(...)` and `Trader` for USDT/USDC perpetuals;
  omitting `quote_asset` silently defaults to `USD` and causes
  `Insufficient USDT collateral` rejections and zero fills.
- Never make direct exchange HTTP requests (`urllib.request.urlopen`,
  `requests.get`, `httpx`, or `ccxt`) inside `on_trading_iteration`; use
  `self.get_historical_prices(...)` and `self.get_last_price(...)` so backtests
  do not stall on HTTP 429 rate limits.
- Quantities can be fractional.

For supply/demand zone retests, inspect
`strategy-building-core:references/templates/zone-retest.py`: configurable long
or short, multi-candle impulse, first return and fill-time native protection.
Keep the venue's exact asset/quote and native quantity; read the file's Limits.

For a long and short perpetual trend bot (average cross, Supertrend or breakout),
copy `strategy-building-core:references/templates/perpetual-trend.py`. A USDT
perpetual needs `quote_asset=Asset("USDT", crypto)`, not USD; end the window on
or before the last published data day.

## Common failure causes

- Pair string used as the base asset.
- Test window too short for long-lookback rules, or warmup history not
  requested before the window.
- An indicator that cannot compute on the available bars, so every iteration
  returns early.
- Data download is slower on the first simulated day than later days.

## Repair approach

- Read the logs for missing crypto data, symbol construction and quote asset
  errors.
- Fix technical defects (asset construction, data availability, indicator
  computation, API usage, state handling) and keep the user's signals,
  thresholds, warmups, sizing and risk.
- If a rule change is needed, propose the exact change and get approval before
  saving it.
- If a specific pair truly lacks data, explain that limit and offer a supported
  pair.

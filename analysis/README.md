# Analysis - knowledge into a live decision tool

Distilling the community's knowledge surfaced one concept the whole methodology
rests on: the **market-profile value area**. So I implemented it from scratch in
`value_area.py` - that way the principles mined from the chat can be checked
against, and applied to, live market structure.

## `value_area.py` - TPO value area (VAH / POC / VAL)

A self-contained calculation of the daily **value area** using the
time-price-opportunity (TPO) market-profile method (Steidlmayer/Dalton):

- **POC** (point of control) - the price level with the most time-at-price; the
  session's center of gravity.
- **VAH / VAL** (value-area high / low) - the bounds of the standard **70%**
  value area, grown outward from the POC.

It builds a price histogram from intraday bars (each 30-minute bar contributes
one TPO across its high-low range), bins prices to a sensible tick, finds the POC,
then expands up/down - always toward the heavier side - until 70% of TPOs are
enclosed. It reports both the **prior** completed session and the **developing**
current one.

**Why no volume data is needed - and why that matters.** Classic value-area work
often uses volume-at-price, but volume isn't reliably available for **cash
indices** (e.g. DAX, FTSE). TPO substitutes *time* at price for *volume* at
price, so this tool produces a valid value area on cash indices and futures
alike, from nothing but OHLC bars pulled via `yfinance`. I also handled the
practical details that make the numbers trustworthy (the unglamorous part, but
it's where tools like this live or die): correct exchange timezones,
regular-trading-hours windows per market, and an RTH-accurate gap
(which fixes the misleading Globex-open gap on ES/NQ futures) plus the
initial-balance (first 60 minutes) range.

## On the broader tool

I built a fuller live, cross-market decision tool on top of this module -
combining value areas with point-in-time replay (no look-ahead), gap and
initial-balance state, and the distilled rule set - but it is **withheld here for
privacy**. `value_area.py` is the publication-safe core: the calculation that
everything else depends on, with the community's identifying details removed and
the logic left intact.

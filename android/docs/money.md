# Money (phone)

The Money place sits in Library (only with the `money` addon) and takes it over: `ui/shell/destinations/MoneyDestination.kt` is a wide place — unfolded, a side pane (header, month switcher, "Synced …", the banners, the views as rows) beside a ~808dp stage holding the view, with a transaction or saving item as a 380dp pane beside it when the stage is ≥ 760dp, else over it; on the cover one column (header, banners, the views as the connected group `SegmentedTabs`, the view). The header is a `PageHeader` ("Money", back to Library, "Synced …" under it); on the cover the month switcher sits in its actions on every monthly view (two labelled 48dp chevrons around the month name, the year only when it isn't this year), unfolded in one fixed row of the side pane ("Not by month" on the others); the views are `SegmentedTabs` on the cover and a group of rows with their icons in tonal circles in the side pane; a detail pane's header has its title and a labelled ✕ with the item full screen and Back closing it. The live loop (`GET changes` every 30 s, 5 s while a sync runs or a code is pending) runs while Money is on screen. `ui/viewmodels/MoneyController.kt` is its core: the view, the month, the filter, the open detail, the overview, sources and categories, the revision that bumps after a write or a sync, and `write()` (a change with Undo). The server contract (payloads, categories, the forecast, the meal card and portfolio rules) is `server/docs/money.md`; the web Money tab (`server/static/money-dash.js`, `money-core.js`, `money.css`) is the reference for numbers, words and look.

## Dashboards

Overview, Spending, Cash flow, Investments and Meal card. The numbers and words match the web's, so the pure parts are ports of `money-core.js` and are tested on the same captured payloads.

| Where | What |
|---|---|
| `data/money/MoneyDashModels.kt` | Typed parsers of each payload the dashboards read: `overview`, `insights`, `pace`, `balance` (history + forecast: series, events with card bill parts, lows, installment plans), `cashflow`, `trends`, `months`, `merchants`, `recurring`, `portfolio`, `meals` |
| `data/money/MoneyDashText.kt` | The words: money / compact axis values, dates and months, Hebrew isolation, the tiles (net, everyday, balance ahead, fixed), vs typical, coming up and card bill parts, cadences and installment plans, the forecast note, price changes, percentages / units / unit prices, the value change, allocation slices, activity, account names, the meal card's tiles and cycle bars |
| `data/money/MoneyDashGeometry.kt` | The charts' geometry in pixels: ticks, the pace chart, 12-month bars (from `months` or `trends`), cash flow in / out, time lines (bank balance and forecast, portfolio value), sparklines. Pure, so its numbers are the web's |
| `ui/viewmodels/MoneyDashState.kt` | `money.dash`: what each view needs, the requests (a payload counts only while its request matches, so a month switch shows a thin loading line and a refresh keeps the old data on screen), the switches (balance horizon, investment range, Everyday / Everything, open bills, expanded rows), `forget()` |
| `ui/screens/money/charts/MoneyCharts.kt` | Compose Canvas charts with a touch readout (`ChartFrame`): drag sideways to read a point or month; a tap pins or clears the point on a line chart and opens the month on a bar chart; the series palette (`MoneyPalette`), legends, sparkbars |
| `ui/screens/money/MoneyDashViews.kt` | The shared frame (`DashView`: loads on view / month / revision / horizon, one column or two), sections, rows, tiles, the loading line, the chart switches as `SegmentedTabs` |
| `data/money/MoneyFlow.kt` | Spending's Flow, pure: the payloads (`MoneyFlow`, `MoneyFlowSlice`), what is shown (`FlowChoice`: period, split, path, hidden parts), the Sankey's nodes and links (`FlowGraph`), their pixels (`FlowLayout`) and the zoom (`FlowZoom`) |
| `ui/screens/money/MoneyFlowView.kt`, `charts/FlowChart.kt` | The Flow section (breadcrumb, period, held part, filter sheet) and its Canvas, whose one gesture handler tells a tap, a hold, a pinch and a pan apart |
| `data/money/MoneyPlan.kt` | Models for Tracked money (`TrackedMoney`, `TrackedPoint`, `OwnAccount`), flagged charge explanations (`TxnFlag`, `TxnExplanation`), user choices (`MoneyChoice`) and default money watches (`MoneyAlert`) |
| `MoneyOverviewView.kt`, `MoneySpendingView.kt`, `MoneyCashflowView.kt`, `MoneyPlanSections.kt`, `MoneyHoldingsViews.kt` | The views and Plan sections (Tracked money, Your choices, Money alerts) |

Layout: one column when folded. Unfolded, the stage takes two columns once it is at least 600dp wide (landscape); in portrait it stays in one column. Sections are a heading (18sp) and a tonal group of joined rows (`DashSection`, `DashGroup`; `Rule()` is the 2dp gap between joined rows); no tile walls, no uppercase labels. Charts take the full width of their column. Money is formatted only through `data/money/MoneyFormat`.

### Overview

- One headline number (the net, tabular) with one supporting line (`MoneyDashText.headline`: "Net so far in December · earned …, spent …"); nothing is said twice.
- Coming up (the month in progress only): the bank balance now with the lowest point ahead, a sparkline marking the 45-day low, and rows ("day · kind · range"). An estimated card bill expands into its parts (already on the card, installments, fixed, yearly, everyday), its items and its range.
- Where it went: a bar list (`MoneyDashText.whereItWent`), the bar's length encoding the amount (the largest group full length), the rest as "N more groups"; a tap focuses the group on Spending.
- Insights as rows with one action each (a chevron; the low-point insight is left out while Coming up shows it). A link with a transaction id opens the transaction; a link with a category focuses that category in its view (as on the web). "N transactions without a category" with Sort opens Transactions filtered to uncategorized.
- The everyday pace moved to Spending.

### Spending

- Everyday pace: this month adds up day by day against the typical month and its usual range; dragging reads each day.
- Where it went: the explorer (`GET explore`, `data/money/MoneyExplore.kt`, the web's `explore*` ported; `MoneyDashState.xp` holds the path): a breadcrumb (All spending › Food › Groceries › a merchant; a back arrow and each crumb go up), Everyday / Everything, the slice's total against typical, its 12 months stacked by its parts (`MonthsChart` with the slots as series; a tap on a coloured part dives into it in that month, elsewhere opens the month, a drag reads a month), the parts as rows with a share bar and typical marked (a tap dives in, a long press lights the part in the chart), then a section of the month's biggest charges (every charge at a merchant). The path's group / category is the filter's category, so a mover or Overview's bars drill it.
- Flow: where a period's money went, as a Sankey (`GET flow`, and `GET flow/slice` for an opened part; `MoneyDashState.flow` holds the `FlowChoice`). Folded it starts at Income; wide it also shows the income sources.
  - A tap on a bar, its label or a ribbon opens that part (a kind or account → groups → categories → merchants → charges; Income → its sources → who paid; Set aside → where it went); the breadcrumb, or the part's own bar on the left, goes up. An opened part's biggest charges follow the chart.
  - A hold lights the money through a part and offers Hide and Open.
  - Filter (a bottom sheet): By kind / By account and a checkbox per part. While parts are hidden the chart starts at "Shown" and a line says "Showing X of Y", with Show all.
  - Two fingers zoom (to 6×, text keeps its size), one finger pans while zoomed, and −, + and Fit do the same; unzoomed, a vertical drag scrolls the page. Another chart starts unzoomed.
  - TalkBack gets an "Open …" action per part.
- Movers against a typical month (a tap drills into the category).
- Top merchants (a tap searches its transactions over all time).
- Big purchases: the month's one-offs, each with "Not a one-off" (`PATCH /transactions/{id}` `one_off: false`, with Undo).

### Cash flow

- Money in and out: income above the line; fixed, yearly, everyday and one-offs stacked below; money set aside as a thin bar beside; the net as a line. Below it the legend, the 12-month totals and how to read it. A tap opens the month.
- Bank balance: 3, 6 or 12 months ahead (the same length of past). The history is solid, the forecast dashed with its likely range, and the low point is marked. The forecast note follows.
- Fixed costs: recurring charges by cadence (a bimonthly charge reads "/ 2 months ≈ … a month", never "/ month"), with price changes, yearly charges, installment plans and regular income. A tap on a row searches its transactions.
- **Tracked money** (`GET over-time?months=12`; labelled "Tracked money", never net worth): bank balance + investments − unpaid card bills, drawn month by month and projected ahead with its likely range (`BalanceChart`, scrubbing shows the day's breakdown), plus a day check (`GET over-time?at=YYYY-MM-DD` for past or future values) and **Your own accounts** (`POST/PATCH/DELETE own-accounts` to add, update or remove accounts Dana can't read).
- **Your choices** (`GET choices`): every answer to a flagged charge or merchant with "Take back" (`DELETE choices/{id}`, with Undo); tapping a charge choice opens the transaction.
- **Money alerts** (`GET alerts`): the default money watches, each row linking to its watch on the Watching place (`WatchingController.open`).

### Investments

The tab appears only with an investment account.

- Tiles: value (updated time), today since the morning, profit over what was paid, cash share.
- Portfolio value over 1 month, 3 months or 1 year. Money put in or taken out is marked on the line and left out of the change sentence.
- Allocation (bar + rows, the largest holdings, then Other holdings and Cash), holdings, and activity (buys, sells, dividends with tax, money in / out, the site's own words for other actions).
- Read-only: Dana never places orders.

### Meal card

The tab appears only with a meal card.

- Tiles: left this cycle, pace (a day / lasts to / used up), on your own card, meals.
- Cycles, newest first: from the budget and on your card. The card part links to its card line ("On your card <date>" opens the transaction); otherwise it reads "Not on your card yet".
- Places, and the latest meals (cancelled ones struck through, the own-card part noted).

### Tests

`app/src/test/.../money/MoneyDashTextTest.kt`, `MoneyDashGeometryTest.kt`, `MoneyDashHoldingsTest.kt` and `MoneyPlanContractTest.kt` run against `money_web.json`, `money_portfolio_web.json` and `money_meals_web.json`, read straight from `server/tests/fixtures/` (synthetic data, today 18 Nov 2026). Their expectations are those of the server's `test_web_money.mjs`. Every amount is written by `data/money/MoneyFormat` in the user's currency (`/api/me` `currency`; USD until it is known) and the phone's locale; the unit tests pin en-US and the fixtures' ILS.

## Transactions, Accounts, Save

`money.ledger` (`ui/viewmodels/MoneyLedgerState.kt`) holds their state and writes; the pure parts are `data/money/MoneyLedger.kt` (transaction, account and taxonomy models, day groups, badges, words) and `data/money/MoneySave.kt` (Save sections, tiles, chips, actions, toasts, price checks, offer rows, outcomes, targets), tested by `MoneyLedgerTest.kt` / `MoneySaveTest.kt` against `money_web.json` and `money_savings_web.json`. Views: `MoneyTransactionsView.kt`, `MoneyTxnDetail.kt`, `MoneyAccountsView.kt` (Accounts and the banners), `MoneySaveView.kt`, shared bits in `MoneyLedgerParts.kt`; `MoneyLedgerViews.kt` holds the entry points the destination calls.

- **Transactions**: `GET transactions` with `period` (left out for all time), `q`, `category`, `account`, `min`, `max`, cursor pages of 50 merged without repeats, grouped by purchase day: a sticky day heading with the day's spending (refunds reduce it; money in shown apart), then the day's joined rows (the payee in its own direction, the category as the supporting line with one-off / yearly, state words and the account when there is more than one; the amount tabular at the end, sage for money in, rose for money out; no chip per row). The filters wrap in a row of M3 filter chips (Category, Account, Amount, Uncategorized, Clear) that never clips. The filters are `money.filter`, so another view (a category on Spending, "N to sort") opens Transactions focused. Wide, the rows get more columns.
- **Detail** (`GET transactions/{id}`), a calm form of M3 components: the payee, amount and "date · account", then "How Dana counts it" (rows opening a picker or a menu): category (this one or always for the merchant), Counts as (the flows that fit the sign; not on card bills), One-off / Yearly (Yes / No / Automatic), **Where it may come from** (`explanation.text` and matched calls, notifications or project entries with links where the app has a screen), **Flagged** (`flag.text` and either the user's `choice` with "Take back" or the four choice buttons `POST transactions/{id}/choice`: Expected, A one-off, Not mine, Don't flag this merchant, with Undo), note, same merchant, memo / installment / foreign, the meal cycle a card line paid for, Ask Dana (`money.ask` → the thread with on-screen context `transaction`). Each change is a `PATCH` / `POST` / `DELETE` whose `undo_id` gives the Undo snackbar. A view that shows full screen on the cover reloads on `revision` itself, so Undo refreshes it.
- **Accounts**: "Signed in by Dana" (the logins, each with Sync now and ⋯ for Update login / Remove) and "Your accounts" / "Without a login" (`MoneyLedger.seenAccounts`: the accounts Transactions shows that no login covers, from `GET transactions` over all time, a tap opening them filtered), so Accounts never says "no accounts" while Transactions lists some. `GET sources` / `companies`; Sync now (`POST sources/{id}/sync`: 202 → `watchClosely`, 429 "Try again in N min", 409 the reason); add (`POST sources`), update login (`PATCH`), remove (`DELETE`, optionally with the accounts and their transactions, asked first). Login fields are password inputs, never prefilled, cleared after a successful save, never logged; a 400 naming a field shows at that field. Two columns of logins when wide.
- **Banners**: a pending SMS code (from a source's `code_request`: countdown, 4–8 digits checked before sending) and the logins that need attention (the overview's `attention`, with Sync now).
- **Save**: `GET savings` (a headline in words, `MoneySave.headline`: "Up to … a year to save" or "No way to save right now", never $0 / $0, and the central bank's rate line, its name from `rate.bank`); each saving a row with its facts as words (`MoneySave.factsLine`), its choices as text buttons; Ways to save (Now / Coming up / In progress / Done / Your choices) and Spending to watch (Now / Watching / Your choices). Dismissed, accepted, snoozed and targeted items always stay listed with their way back. `PATCH savings/{key}` (`status`, `snooze_days`, `answers`, `target`, `subitem`) with Undo; Check prices = `POST savings/{key}/check`, then `GET savings/{key}` every 3 s for up to 90 s (`needs_answer`, `too_soon`, `unavailable` in words); offers as rows with their sources. The two parts side by side when wide.

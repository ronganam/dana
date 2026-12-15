# Money

Bank and credit-card transactions in Dana, investment accounts and meal cards: the `money` addon (`addons/money/`). `money` itself signs in nowhere and knows no bank: transactions come from **statement files** the user imports (CSV, OFX, QIF: any bank, below) or from **provider** addons (`needs=(Need("addon", "money", …),)`, installed from the catalog, e.g. `money_il` for Israeli banks and cards) that bring the institutions, their statement conventions, central-bank rates and price checks. `money` owns the sources and their encrypted credentials, the sync schedule and code broker, ingest and import, classification, dashboards, savings, tools, API and web tab.

**Currency**: amounts are integer hundredths (agorot, cents) of the user's currency (`users.currency`, else `CURRENCY`; `core/user_locale.py`). Server text writes them with `store.money_text` (the acting user's currency, `users.current()`: every request, run, composer and sync is bound to its user), a row paid in another currency is `store.is_foreign`, the prompt says "Amounts are in {currency}"; the web tab (`money-core.js` `setCurrency`) and the app format them from `/api/me` `currency` in the browser's / phone's locale. Thresholds below written in ₪ are the same numbers in the user's currency.

```
 schedule (2×/day) · signal · "Sync now" · first sync ──► sync.py (one source)
     ──► Company.sync (provider addon, e.g. money_il → its worker)
           └─ needs_code ──► otp.py ──► push otp_request + Telegram ──► code back via API / Telegram
     ◄── SyncResult (accounts in ingest format, optional device key)
 ingest.py: scrub → keys → upsert (rules) ──► money_* tables ──► hooks: signals.reconcile → classify (background) ──► API
 phone: Wallet notification (Inbox observer) · card app push (POST /api/money/signals) ──► signals.py ──► provisional row + request_soon
 statement file (POST /api/money/import) ──► imports.py: parse → de-duplicate → ingest.insert_row ──► the same hooks
```

## The addon and its sources

- `money` is an ordinary addon (`addon.py`) with **no credentials of its own**: connecting it is the on/off switch (Addons page). It is offered in realtime voice.
- Each bank, card, investment or meal-card login is a **source**: a row of `money_sources` (`sources.py`). A user may have several (two cards, a bank and a card). Which companies a user can add comes from the provider addons that user has connected (`providers.companies(user)`).
- Credentials are checked against the company's fields (all required, no unknown names), stored only as a Fernet token (`core/addons/crypto.py`, `CREDENTIALS_KEY`) and decrypted only by `sync.py` to hand to the provider's `sync(job)`. No API response, payload or log line carries them (`credentials_set` says whether they exist).
- Adding a source starts its first sync at once (`trigger="connect"`). New credentials (`sources.update`) clear any login problem: the source becomes `new`, its failures reset, and it syncs at once. Removing a source (`sources.remove`) stops its running sync, closes its code request, calls the company's `forget([source_id])` (best-effort) and, if asked, deletes its accounts and their transactions; otherwise the accounts stay with no source.
- Disconnecting a provider addon (`sources.provider_changed(user, addon)`) removes that user's logins at that provider's companies (and calls `forget`), while keeping their accounts and transactions. Disconnecting `money` deletes all of that user's money rows and the Money section of their weekly reviews, and calls `forget` for every source (`sources.on_change` → `store.delete_all`). A review's Money section is shown only to a user who has `money`.

Source states: `new` → `syncing` → (`needs_code` → `syncing`) → `ok` | `failing` | `needs_attention`. `state_reason` says why in plain words, `error_type` is the provider's.

## Providers

`providers.py` is `money`'s extension point. A provider addon (`Need("addon", "money", …)` in its `needs`, e.g. `money_il` from the catalog, documented in its own repository) registers what it brings when its `addon.py` is imported; `money` never imports any provider. Everything a provider registers is offered to a user only while that provider addon is on for them (403 `not_connected` naming the provider addon otherwise):

- **`register_company(Company)`**: `id` (unique across providers), `name`, `kind` (`bank` | `card` | `investment` | `meal`), `fields` (`LoginField(name, label, secret)`), `addon`, `sync: async (SyncJob) -> SyncResult`, optional `sms_senders`, `code_regex`, `id_key`, `hash_key`, `card_line_words`, `forget: async (source_ids) -> None`, and three statement hooks: `transfer_note(memo) -> (payee, purpose) | None` (the bank's note on a transfer the user sent), `line_kind(raw) -> (flow, category) | None` (a bank line's flow and category from the bank's own codes) and `own_category(raw) -> (text, category | None)` (a card company's own category of a row: the model's hint and fallback). `SyncJob` gives decrypted `credentials`, kept `device`, `start_date`, `ask_code()` and `signed_in()`. `SyncResult` returns `accounts` in money's ingest format, plus optional `device` (stored encrypted) or `device_dropped=True`. Failures raise `SyncError(error_type, message)` (`LOGIN_ERRORS`, `CODE_TIMEOUT`, or `GENERIC`).
- **`register_rates(Rates)`**: central-bank `policy_rate(today)` and `fx_rates(currency, start, end)` with `currencies` and `bank` (its name, "Bank of Example": savings and the Save view's rate line say it) (cached; savings leaves out items that need rates when none is registered).
- **`register_statements(Statements)`** (one per provider addon): `redactions` (`Redaction(pattern, mask)`: personal numbers its institutions write, masked by `ingest.scrub` for every user once the addon is loaded; `mask(text)` returns the replacement or None to keep it), `card_issuers` (the card companies a bank line pays, as merchant keys: such a line is `card_bill`), `payment_apps` (the card / bank app packages whose phone pushes are payments) `classify_note` (a paragraph for the classification prompt) and `push` (`PushWords`: the words its institutions' payment pushes use, in the user's language: `currencies` (sign, code) pairs, regexes with a group `m` for the `card` digits and the `merchant`, `merchant_end`, `refund` and `not_payment`). They apply to a user while the addon is on for them (`providers.statements(user)`, `card_issuers(user)`, `payment_apps(user)`).
- **`register_savings_rules(SavingsRules)`** (one per provider addon): the ways to save that belong to its country and its language. `detectors` (more detectors over the same `Context`, built with savings' public helpers: `make_item`, `make_evidence`, `make_step`, `merchant_of`, …), `outcomes` (type → how a `doing` / `done` item of theirs is measured), `own_bills(charge)` (recurring charges its detectors handle, which the generic `bill` detector leaves out), `words` (meaning → words: `penalty`, `insurance`, `compulsory`, `money_market_fund`, added to the English ones), `terms` (key → the local name shown after the English one, e.g. a money market fund's), `links` (key → (title, url): `insurance_policies`, `car_insurance_prices`), `scripts` (name → a function writing the call script for `bill` / `fees`) and `script_lang`. They apply to a user while the addon is on for them (`providers.savings_rules(user)`).
- **`register_price_checks(PriceChecks)`**: `topics`, `latest(user, topic, params)`, `start(user, topic, params)` (raising `PriceCheckUnavailable`, `PriceCheckRunning`, `PriceCheckTooSoon`). Without one, price checks show as unavailable (503).

`addons/money/tests/test_money_providers.py` exercises every part of this contract with made-up provider addons; the other money tests use `addons/money/tests/moneyfakes.py` (`money_sample`: a bank, a card company, an investment house and a meal card with invented statement conventions).

## Storage

Migrations `addons/money/migrations/`: `m0001_baseline.py` (all `money_*` tables), `m0002_money_il.py` (connected the `money_il` provider for users who had its sources when it split off; a no-op once it ran), `m0003_import_maps.py` (`money_import_maps`), `m0004_alerts.py` and `m0005_events_marks.py` (`money_events`, `money_marks`, `money_default_watches`; the old `money_alerts` keys moved into `money_events` and the old `alerts` setting into default-watch rows). All tables are per user (`user_id`, cascade on user delete); ids are uuid4 hex; times ISO UTC; amounts integer minor units (agorot for ILS), signed (money out is negative).

- `money_sources` — logins (above), with sync bookkeeping: `failures`, `last_sync_at`, `last_ok_at`, `next_sync_at`, the signal-sync count of a local day, `last_manual_at`, and `device` (encrypted provider key).
- `money_accounts` — a bank account, card, investment account or meal card, unique per `(user, company, number)`: a bank / investment account's number is shown masked to its last 3 digits, a card's / meal card's the last 4. `balance`, `next_charge` / `next_charge_date`, `billed_from_account_id`, `details` (JSON for investment/meal summaries), `hidden`.
- `money_transactions` — unique per `(account, ext_key)`; `source` `scrape` | `notification`, `status` `provisional` | `pending` | `completed` | `unmatched`; `purchase_date` / `charge_date` (local dates), `occurred_at` (an aware local time when known); `description` (scrubbed), `merchant` (display name), `merchant_key`, `memo`; `category` + `category_source` (`bank` | `memory` | `model` | `rule` | `user`), `flow`; installment n / total; `note`; `one_off` / `yearly` (the user's marks: NULL = Dana decides); `raw` (the scrubbed provider row, JSON). Full-text search: `money_transactions_fts` (merchant, description, memo, note), kept in step by triggers.
- `money_rules` (merchant key → category / display name / flow), `money_aliases` (learned spellings of a merchant), `money_syncs` (one row per sync run), `money_code_requests` (the code itself is never stored).
- Investment accounts: `money_accounts.kind = 'investment'`, `money_holdings` (one row per security, replaced each sync), `money_account_values` (value per day) and `money_trades` (activity, unique per `(account, ext_key)`).
- Meal cards: `money_accounts.kind = 'meal'`, `money_meals` (one row per charge, unique per `(account, ext_key)`).
- `money_savings`: one row per item Dana found, unique per `(user, key)` (status, `snooze_until`, `first_seen_at`, `answers`, `target`, `baseline`, `snapshot`, `done_at`).
- `money_market_checks`: cached price checks per `(user_id, topic, params_key)` (used by price-check providers).
- `money_import_maps`: the CSV column mapping last used per `(user, account)` (removed with the account).
- `money_events`: each money event emitted once, per `(user, key)` (`event`, `at`, `data`): the events' history and what keeps one from going out twice ("Money events").
- `money_marks`: the user's answers to flagged charges, unique per `(user, scope, ref)` (`scope` `charge` | `merchant`, `choice`, `label`; "Choices").
- `money_default_watches`: one row per `(user, kind)` of the default money watches (`status` `active` | `paused`, the `watch_id` made for it).
- Accounts filled only from statement files have company `manual` (`store.MANUAL`), no source and a name of the user's; their number is internal and never shown.

## Sync

`sync.start(user, source_id, trigger)` (`trigger`: `schedule` | `signal` | `manual` | `connect` | `agent`) writes a `money_syncs` row, marks the source `syncing` and runs in the background as the user (`users.acting_as`); one sync per source at a time (starting another returns the running one's id). `sync.run` does the same and waits for the end. Steps:

1. Decrypt the credentials (and kept `device`, if any); call the company's `sync(job)` with `start_date` = last good sync minus 10 days (first sync: one year back). One sync gives up after 15 minutes.
2. When the provider calls `job.ask_code()`, the code broker (below) obtains the code; `job.signed_in()` sends the quiet "Signed in to …" notice.
3. On `SyncResult` → persist `device` (or clear it on `device_dropped`) → `ingest.apply` in a thread → every hook (`after_sync.on_transactions`) → the source is `ok`, `failures = 0`, `last_ok_at`, `next_sync_at` = its next slot (or a sooner time a signal set while it ran).
4. On `SyncError` (or unexpected error):
   - `LOGIN_ERRORS` (`INVALID_PASSWORD`, `CHANGE_PASSWORD`, `ACCOUNT_BLOCKED`, `CODE_REJECTED`, `LOGIN_UNKNOWN`) → `needs_attention` with what to do, `next_sync_at` empty: Dana never signs in again on its own, because repeated wrong passwords lock a login. A refused login (`RECONNECT_ERRORS`: `INVALID_PASSWORD`, `CHANGE_PASSWORD`, `ACCOUNT_BLOCKED`) also marks that source for reconnecting (`store.needs_reconnect(…, part=<source id>, label=<its name>)`: a Reconnect card that opens the Money page, `docs/now.md`, "Reconnect"; the `money` check then leaves that source to it), cleared by a good sync, new credentials or removing the source. New credentials restart it; after `CODE_REJECTED` and `LOGIN_UNKNOWN` the user's own "Sync now" (trigger `manual`) also signs in once more (`store.HAND_RETRY_ERRORS`; the source payload's `can_sync`).
   - No code in time (`CODE_TIMEOUT`) → `failing`, "no sign-in code arrived", next sync at the next regular slot; "Sync now" is allowed. A second one in a row → `needs_attention` until the user's "Sync now".
   - Anything else (`GENERIC`) → `failing` with the reason; retried after 30 minutes, then 2 hours, then at the regular slots.

   Error text is scrubbed (`ingest.scrub`: ID, card and account numbers) before it is stored as `state_reason` or the run's `error`.

Each finished sync writes the health mark `money_sync:<user id>`. After a restart, the `recover` job (`hooks.py`) ends what the previous process left mid-sync ("interrupted by a restart": the run failed, the code request cancelled, the source `failing`); the interruption counts as a failure and is retried like one.

## Sign-in codes

`otp.py`, for any company whose `sync` calls `job.ask_code()`:

1. On `ask_code()`: a `money_code_requests` row (expires in 4 minutes; an older pending one of the source is cancelled), the source `needs_code`, a push `otp_request {request_id}` to the user's phone (only with `phone`; TTL 4 minutes in `push.TTL`) and a Telegram message asking the user to reply with the code within 4 minutes.
2. The phone fetches `GET /api/money/code-requests/{id}` (`senders`, `code_regex` from the company: a new bank needs no app update), reads the SMS and posts the code. The Money page can post it too, and a Telegram message that is only 4–8 digits, while the user has a pending request, is taken as the code (`core/telegram_bot.py` → `otp.telegram_reply`): never logged, never shown to the agent or kept in history. Such a message with no request pending, within 15 minutes of one (`otp.LATE_CODE_MINUTES`), is still kept from the agent.
3. `otp.submit(user, request_id, code, via)` checks the request is the user's, pending, unexpired and the code `^\d{4,8}$`, marks it `done` with `answered_by` (`phone` | `web` | `telegram`) and wakes the waiting sync through an in-memory future. The code exists only in memory until the sync hands it to the provider.
4. Nothing within 4 minutes: the request is `expired`, `ask_code()` raises `SyncError(CODE_TIMEOUT, …)`, the source `failing` until its next regular slot; a second miss in a row stops it (`needs_attention`) until the user's "Sync now" (above).

## Investment accounts

`portfolio.py` stores and reads accounts from any provider company of `kind="investment"`.

- **Ingest** (`portfolio.store_account`, from `ingest.apply`): upserts the account (masked to last 3 digits, summary in `details`, value in `balance`), replaces `money_holdings` (names from the provider, falling back to latest trade or "Security #…"), upserts `money_trades` by `ext_key` and `money_account_values` per day. An investment account **never makes `money_transactions`**: spending, income and dashboards are the bank's and cards'; a transfer from bank to broker stays "set aside" there.
- **Read** (`portfolio.portfolio`): total value, cash, today's change, profit over cost, per-account holdings and daily history, allocation, trades, and `flows` (deposits/withdrawals separated so the Investments view and tool show return without cash flows).

## Meal cards

`meals.py` stores and reads accounts from any provider company of `kind="meal"`.

- **Ingest** (`meals.store_account`, from `ingest.apply`): upserts the account (`balance` = budget left, `details` = `{amount, left, start, end}`), upserts each charge into `money_meals` (`ext_key`, `total`, `budget_paid`, `card_paid`, scrubbed `place`, `order_type`, `active`). A meal card **never makes `money_transactions`**: an employer's budget is not the user's spending.
- **The card line**: overflow charged to the user's own card in one monthly line is matched by `meals.billed_lines` using the company's `card_line_words` (card or bank row of exact `card_paid` within 75 days after cycle end, each line used once). `meals.card_line(user, txn_id)` gives the transaction detail's `meal_cycle`.
- **Cycles** run from the budget's day of the month; past cycles take the current one's day. Current cycle pace: `per_day_left` and `runs_out`.

## Schedule

`schedule.py` + the job `start_due_syncs` (`hooks.py`, every minute) look at every user with `money`, as that user, and starts each source whose provider is on for them and whose `next_sync_at` has come, unless it is `syncing`, `needs_code` or `needs_attention`.

- Regular slots: `MONEY_SYNC_TIMES` (default `07:00,19:00`, local time) moved by a stable per-source jitter within ±20 minutes (`slots.py`).
- `request_soon(user, source_id, minutes=30, reason="signal")` pulls `next_sync_at` earlier (an earlier time already set is kept): at most 4 times per source per local day, never in 00:00–06:00 (moved to 06:00 + the jitter), never for a `failing` or `needs_attention` source. The loop then starts it as a `signal` sync.
- `sync_now(user, source_id, trigger="manual")`: "Sync now" (the page, the agent). `manual` / `agent` syncs are refused within 10 minutes of the last one (`TooSoon.retry_after`, seconds) and for `needs_attention` (`NeedsAttention.reason`; a `manual` one is allowed after `CODE_REJECTED`, `LOGIN_UNKNOWN` or two missed codes: `store.hand_sync_allowed`); a running sync's id is returned as is.

## Ingest format and ingest

`ingest.apply(user, source, accounts)` stores one sync's result in one transaction and returns `{"new": [ids], "changed": [ids], "accounts": [ids]}`.

- **Bank / card accounts**: `{accountNumber, balance?, txns: [{date, processedDate?, purchaseDate?, chargedAmount, originalAmount?, originalCurrency?, status ("completed"|"pending"), description, memo?, identifier?, type?, installments?: {number, total}, rawTransaction?}]}`. Upserted by `(user, company, number)`, claimed by the syncing source. A bank's `balance` → `balance` (minor units); a card's negative `balance` → `next_charge` (positive) with `next_charge_date` = first `charge_date` from today.
- **Investment accounts**: `{accountNumber, summary {value, cash, day_change, profit, cost}, holdings [...], trades [...], values [{date, value}]}`.
- **Meal accounts**: `{accountNumber, budget {amount, left, start, end}, meals [{ext_key, date, occurred_at, place, total, budget_paid, card_paid, order_type, active}]}`.
- **Amounts & dates**: `chargedAmount` × 100, signed; `originalAmount` / `originalCurrency` kept (`₪` → ILS, `$` → USD, `€` → EUR, others as given). Dates converted to local dates in `core.clock`'s zone; non-midnight times kept as `occurred_at`; `purchaseDate` overrides `date` when present (e.g. installments).
- **Keys** (`ext_key`): if the company sets `id_key` and the row has `identifier` → `{id_key}:{identifier}:{installment number or 0}`; otherwise `{hash_key}:{sha1(purchase_date|charge_date|amount|description|memo)[:16]}:{n}` over scrubbed text.
- **Pending rows**: every sync deletes the account's scraped `pending` rows that are not in the new pull (provisional rows from notifications are left alone). Completed rows upsert by key; when a scraped field changed (amount, dates, status, text, installments) the row is updated and reported as `changed`. Category, merchant, flow and note are never overwritten by a pull.
- **Text**: `description` and `memo` as given, scrubbed; `merchant` starts as the description (classification replaces it with a clean name); `merchant_key(text)` = lower case, quotes dropped, other punctuation as spaces, number-only tokens removed, spaces collapsed.
- **Transfers with payee note**: a bank's note on a transfer the user sent, read by its company's `transfer_note` (`ingest.transfer_payee(company, memo)` → `(payee, purpose)`), makes the payee the row's merchant key and, without its legal suffix (`clean_payee`), its display name. The purpose stays in the memo.
- **Scrub** (description, memo and every string in `raw`, plus integers in `raw`): 16-digit card numbers → `••••` + their last 3 digits (`ingest.keep_last3`), then every loaded provider's `redactions` (personal ID numbers, account numbers as its banks write them). Names stay.
- **Category**: a `money_rules` row for the merchant key sets `category` (`category_source = 'rule'`) and, when it has them, display name and flow.

`after_sync.on_transactions(fn)` (`after_sync.py`) registers `fn(user, source_id, new_ids, changed_ids)` (sync or async); `sync.py` calls every hook after each ingest, and `imports.py` after each import (`source_id` ""), as the user, logging and swallowing errors.

## Importing statement files

`imports.py`: any bank's or card company's downloaded statement, read with the standard library only. A file is at most 5 MB, decoded as UTF-8 (BOM or not), UTF-16 with a BOM or Windows-1252, and its format is sniffed from its text, not its name:

- **CSV**: the delimiter sniffed (`,` `;` tab `|`); the layout guessed (`guess_mapping`): a header row within the first 15 (after a bank's preamble) naming a date, a description, an amount or debit / credit columns, and optionally a balance and a memo (English and a few European words); without a header, the columns whose values read as dates, amounts and the longest text. A `ColumnMap {date, description, amount | debit + credit, balance, memo, header (-1: none), delimiter, date_format (auto · dmy · mdy · ymd), decimal (auto · . · ,), negate}` says how to read it; dates and the decimal mark are guessed from the column's values when `auto` (a first number over 12 → day first, a second → month first; ties: day first). `negate` is for card statements that write charges as positive. The mapping used is remembered for the account (`money_import_maps`) and tried first next time (a guess when it does not fit the file).
- **OFX / QFX**: 1.x SGML (leaf elements without end tags) and 2.x XML; each `<STMTTRN>`'s `DTPOSTED` (`DTUSER`), `TRNAMT`, `NAME` (`PAYEE`), `MEMO` and `FITID`; `<CCSTMTRS>` / `<CCACCTFROM>` → a card; the `<LEDGERBAL>` balance. Investment statements are refused.
- **QIF**: `!Type:Bank` / `Cash` / `Oth A` (bank) and `CCard` / `Oth L` (card) records: `D` date (month first unless the dates say otherwise; `'` years), `T` / `U` amount, `P` payee, `M` memo. Investment and list sections are refused.

A file it cannot read is refused with a plain sentence (`BadFile`: a PDF or spreadsheet saying which download to choose, plain text, empty, no date / amount columns, no transactions, an investment statement, too large); a CSV whose columns could not be read carries its `columns`, `sample` and `delimiter`, so they can be chosen by hand.

**Where rows go**: one of the user's bank or card accounts (a synced one too), or a new **manual** account (company `manual`, no source, a name and kind: bank or card, the file's when not given). **De-duplication**: a row is the same as one already on the account when its date, amount and description's merchant key match (`imports.fingerprint`), counted per fingerprint, so two equal coffees on one day stay two, re-importing a file adds nothing, an overlapping file adds only its new rows and a row a provider already synced is not added again; an OFX `FITID` already imported is left out too. **Storing**: as statement rows (`source='scrape'`, `status='completed'`, `ext_key` `file:<FITID>` or `file:<fingerprint hash>:<n>`), text scrubbed, the user's merchant rules applied (`ingest.insert_row`), the company's `transfer_note` read when the account is a provider's; a manual bank account takes the file's ledger balance or the last row's running balance. Then the after-sync hooks run (reconciliation and classification, in the background), like a sync's.

Routes (multipart form fields `file`, `account` or `new_label` + `new_kind`, `mapping` as JSON):

| Route | Answer |
|---|---|
| `GET /api/money/import/accounts` | `{accounts: [{id, label, kind, number, manual, balance, balance_at, mapping}]}`: the bank and card accounts files can go into, manual ones first; `mapping` the remembered CSV mapping or null |
| `POST /api/money/import/preview` | `{format, rows (the first 20: date, description, memo, amount, balance), count, skipped, duplicates, new, kind, columns, sample, mapping}`, nothing stored (`duplicates` against `account` when given) · 400 `bad_file` `{message, columns?, sample?, delimiter?}` · 400 `bad_mapping` · 404 (another user's account) · 413 `too_large` |
| `POST /api/money/import` | `{format, account {id, label, kind, manual}, added, duplicates, skipped}` · 400 `bad_file` / `bad_mapping` (also: no account and no name, a kind other than bank / card) · 404 · 413 |

`addons/money/tests/test_money_import.py` covers the readers, every format, the mapping, de-duplication, refusals and the routes per user.

## Categories

`categories.py`: Dana's own two-level list. Groups → categories:

| Group | Categories |
|---|---|
| `food` | `groceries`, `restaurants`, `delivery` |
| `housing` | `housing` (rent, mortgage), `utilities` (electricity, water, gas, municipality), `home` (furniture, home goods, repairs) |
| `transport` | `fuel`, `parking` (and tolls), `public_transport`, `car` (insurance, service, licence) |
| `bills` | `phone_internet`, `subscriptions` (software, streaming), `insurance` |
| `health` | `health` |
| `shopping` | `clothing`, `electronics`, `shopping` |
| `leisure` | `entertainment`, `travel` |
| `family` | `education`, `kids`, `pets` |
| `people` | `transfers`, `gifts_donations` |
| `finance` | `fees`, `cash`, `taxes`, `investments` |
| `other` | `other` |
| `income` | `salary`, `refunds`, `benefits`, `interest`, `transfers_in`, `other_income` |

Each has an English and a Hebrew label. `resolve(term)` maps a group key, a category key or a label (either language, any case) to category keys ("food" → groceries, restaurants, delivery); a group wins over its same-named category.

Flows: `purchase`, `refund`, `transfer_out`, `transfer_in`, `income`, `card_bill`, `own_transfer`, `fee`, `cash`, `loan`, `investment`, `other`. `SPENDING_FLOWS` = purchase, refund (negative, reduces spending), transfer_out, fee, cash, loan; `card_bill` (the bank's line for the card bill: the card's own rows are the spending), `own_transfer`, `investment` and the income flows (`INCOME_FLOWS` = income, transfer_in) never count as spending.

`rules.set_category(user, txn_id, category, for_merchant=True)` sets the row's category (`category_source = 'user'`); with `for_merchant` it also saves a rule for the row's merchant key and applies it to the user's other rows with that key, except those set by hand. `rules.set_note(user, txn_id, note)`. `rules.set_flow(user, txn_id, flow)` sets what one row counts as ("Counts as": spending, a transfer to a person, money set aside, my own money, income, …; `USER_FLOWS`), and the row becomes the user's (`category_source = 'user'` unless a rule set it), so classification never changes it again. `rules.set_mark(user, txn_id, "one_off" | "yearly", True | False | None)` stores the user's call in `money_transactions.one_off` / `yearly` (NULL = Dana decides), on every payment of an installment plan (same account, merchant key, purchase date, payment count and purchase amount). Each registers an Undo (`core/undo.py`) that restores the previous values and rule.

## API

`addons/money/api.py`. Every route needs the `money` addon (403 `not_connected` otherwise); another user's ids answer 404, like missing ones. JSON; amounts in agorot.

| Route | Answer |
|---|---|
| `GET /api/money/companies` | `{companies: [{id, name, kind, fields: [{name, label, secret}], sign_in_code}]}` (`sign_in_code`: it texts a code when Dana signs in) |
| `GET /api/money/sources` | `{sources: [source]}` |
| `POST /api/money/sources {company, label?, credentials}` | 201 source (its first sync started) · 400 `unknown_company` · 400 `invalid` `{field, message}` · 503 `credentials_key` |
| `PATCH /api/money/sources/{id} {label?, credentials?}` | source (new credentials: every field of the company) |
| `DELETE /api/money/sources/{id}?transactions=1` | `{ok: true}` |
| `POST /api/money/sources/{id}/sync` | 202 `{sync_id}` · 429 `{error: "too_soon", retry_after}` · 409 `{error: "needs_attention", reason}` |
| `GET /api/money/syncs?source=&limit=` | `{syncs: [{id, source_id, trigger, state, error_type, error, added, updated, started_at, finished_at}]}`, newest first |
| `GET /api/money/code-requests?status=pending` | `{requests: [{id, source_id, company, company_name, status, expires_at}]}` |
| `GET /api/money/code-requests/{id}` | `{id, status, company, company_name, senders, code_regex, expires_at}` |
| `POST /api/money/code-requests/{id} {code, via?: "phone"}` | `{ok: true}` · 400 `bad_code` · 404 · 409 `not_pending` |
| `GET /api/money/meals?months=12` | `{accounts: [{id, label, number, company, company_name, balance_at, left, budget, start, end, days_left, used, card_paid, runs_out, current {start, end, days, days_left, budget, left, used, card_paid, count, per_day_left, runs_out}}], cycles: [{start, end, total, budget_paid, card_paid, count, billed: {txn_id, date, amount} \| null}] (newest first), meals: [{id, date, occurred_at, place, order_type, total, budget_paid, card_paid, active}] (newest first, 40), places: [{place, count, total}], kinds: [{order_type, label, count, total}], totals {total, budget_paid, card_paid, count}}` (`meals.meals`; `months` ≤ 24) |
| `GET /api/money/portfolio?days=365&trades=50` | `{total {value, cash, day_change, profit, cost, as_of}, accounts: [{id, label, number, company_name, value, value_at, cash, day_change, profit, profit_pct, holdings: [...], history: [{date, value}]}], history (the total per day), trades (newest first), flows: [{date, amount}] (deposits +, withdrawals −), allocation: [{name, value, share}]}` (`portfolio.portfolio`) |

A source:

```json
{"id": "3c7c…", "company": "examplebank", "company_name": "Example Bank", "label": null,
 "state": "needs_code", "state_reason": "Example Bank sent a sign-in code by SMS", "error_type": null,
 "last_sync_at": "2026-11-18T05:02:11+00:00", "last_ok_at": "2026-11-17T17:01:40+00:00",
 "next_sync_at": "2026-11-18T16:52:00+00:00", "credentials_set": true, "can_sync": true,
 "accounts": [{"id": "1e30…", "kind": "bank", "number": "••••901", "label": null, "balance": 123456,
               "balance_at": "2026-11-17T17:01:40+00:00", "next_charge": null, "next_charge_date": null}],
 "code_request": {"id": "9a1f…", "expires_at": "2026-11-18T05:06:11+00:00"}}
```

`can_sync`: the user's "Sync now" is allowed by the state (false for a `needs_attention` source that needs new login details). A card account: `{"kind": "card", "number": "8763", "balance": null, "next_charge": 345081, "next_charge_date": "2026-12-15", …}`; an investment account: `{"kind": "investment", "number": "••••456", "balance": <its value>, "balance_at": …}`. The overview lists investment accounts under `investments` (value, cash, today's change, profit). A code request's status is `pending` | `done` | `expired` | `cancelled` (a pending one past its expiry reads `expired`).

`store.py` holds the reads behind the API (`list_sources`, `get_source`, `source_payload`, `list_accounts`, `list_syncs`, `list_transactions(user, *, start, end, account_id, limit)` — purchase date, `start` inclusive, `end` exclusive — `get_transaction`, `code_requests`), every one scoped to the user.

## Health check

`money` in `core/checks.py` (for users with the addon): it fails while a source waits for a code (`needs_code`), needs its login fixed (`needs_attention`), or has had no successful sync for 24 hours (a new source: since it was added); the detail names the source and why, and the facts block lists every problem. A failing check becomes a Now card like the others.

## Classification

`classify.py`, an ingest hook registered in `addon.py` after the reconciliation of provisional rows (below). The hook returns at once and the work runs in the background as the user, one run per user at a time: a sync never waits for the model.

A run takes the sync's new and changed scraped rows plus up to 200 rows (newest first) still missing something: a flow, a category (except `card_bill` / `own_transfer` rows, which take none) or a display name (`merchant` still equals the description and its key has no remembered name). Each step fills only what is still missing; a category set by the user (`user`) or a rule (`rule`) is never changed.

1. **Merchant memory** → `category_source = 'memory'` (an income category is never remembered for a merchant nor taken from memory, except by a bank row with money in: a refund filed as income says nothing about what the merchant sells): the user's latest scraped row of the same merchant key whose category came from `user` / `rule` / `model` / `memory` gives its category, its display name (one the user or a rule gave beats a remembered one) and, from a row of the same account kind and sign, its flow. A bank line learns only from bank rows with the same memo (generic lines such as "העברה לחשבון" differ by memo) or from card rows. An alias in `money_aliases` is followed to its merchant, and the key's remembered display name is used.
2. **The card company's own category**, from its company's `own_category(raw)` (`classify.own_category`) → `'bank'`, used only **without a model key or when the model gives nothing usable** for a card row ("other", or an income category for a purchase); otherwise it goes to the model as a hint, because it is often too broad or wrong. A provider maps only the categories that are clear and leaves the ambiguous ones (None) to the model.
3. **Bank lines**:
   - Own transfers: a debit and a credit of the same amount on two of the user's bank accounts within 2 days → both `own_transfer`, no category (only rows without a user / rule category whose flow is empty, a transfer or `other`). A card company moving charges to a replacement card (equal and opposite rows of one merchant on two of the user's cards the same day, not installments) is an own transfer too.
   - A transfer the user sent with a payee in its note (above) is named after the payee and goes to the model whatever its activity code says: a business → `purchase` with the category of what was bought, an investment house or a purpose such as "השקעה" / "חיסכון" → `investment`, a person → `transfer_out` (`gifts_donations` for an occasion, else `transfers`).
   - A description naming a card company, as whole words, from the user's providers' `card_issuers` (`classify.is_card_issuer`) → `card_bill`, no category: the card's own rows are the spending (a card company paying back to the bank is `card_bill` too). Without a provider no line is taken for a card bill.
   - The bank's own codes, through its company's `line_kind(raw)` (`classify.bank_line`) → `'bank'` flow and category (a mortgage payment, an ATM withdrawal, a securities purchase, interest …). Any other line goes to the model.
4. **Card rows' flow**: money out → `purchase`, money in → `refund`.
5. **The model** (its prompt ends with the user's providers' `classify_note`s), for rows still missing a category, a display name or (bank) a flow: `llm.complete_json(job="money", purpose="money_classify")` (`MONEY_MODEL` → `BACKGROUND_MODEL`), 40 questions a call. A card merchant is asked once per merchant key, a bank line once per key + memo + sign, and the answer applies to every row of the group. Each question is `{id: "r1"…, account, date, amount (shekels), description, memo, bank_category}`; each answer `{id, merchant, category, flow}` is validated (an unknown id ignored, a category not in the list → `other`, a bank flow not in `FLOWS` → `other`, a card row's flow ignored) → `category_source = 'model'`. Writes are checked again when made, so a category the user set meanwhile stays. Display names are for card merchants only: a name (one line, at most 40 characters, `classify.NAME_MAX`) is set on every card row of that key still showing its description and, when it named rows (in the same write, so a run that ends after Money was turned off leaves nothing), becomes the key's remembered name (an alias of the key to itself); it is never asked again. A bank line keeps the bank's own description as its name: its memo carries the other side's transfer note, and a name the model drew from it would be a stranger's words in every tool result. Descriptions and memos are written by others: the prompt calls them data, the schema allows only those four fields, and nothing from the answer is run. Without a key for the job (`llm.configured("money")`) the step is skipped; a failing call is logged and what is left waits for the next run.
6. **Card ↔ bank**: a card without `billed_from_account_id` gets the bank account whose `card_bill` lines equal the card's completed total per charge date (within 3 days); when no single card matches, all the source's cards together. Two bank accounts matching equally leave it unset.

**Catch-up** (`classify.catch_up_user()`, the `recover` job of `hooks.py` when the app starts, after `sync.recover`): for each user with `money`, classification runs in rounds of 200 until a round loads fewer rows, the model classifies nothing or ten rounds have run — so rows a migration cleared (m0027 cleared bank transfers with a payee, card rows whose category came from the card company's or was an income one, and the card moves) are redone within minutes of a deploy.

What callers can rely on: once a run has ended with a model configured, every scraped row has a `flow`, `category` is NULL only on `card_bill` and `own_transfer` rows, and `merchant` is a display name (the description on those two flows and when the description is empty). Between the ingest and the end of the run (seconds), and for good without a model key, rows the deterministic steps did not settle have `category` NULL, bank lines may have `flow` NULL and `merchant` equals the description; they are retried at every run.

The merchant memory (`classify.py`, each taking an open connection): `alias(conn, user, alias_key)` → `{alias_key, merchant_key, merchant, category}` or None; `learn_alias(conn, user, alias_key, merchant_key, merchant=None, category=None)`; `remember_name(conn, user, merchant_key, merchant, category=None)` (a key known as another merchant's spelling is left alone); `memory(conn, user, merchant_key, kind=, amount=, memo=, exclude_id=, sources=)` → `{category, merchant, flow}`.

## Event: a new transaction

`money.transaction.added` (`event_types.py`; for watches: `../docs/addons.md`, "Events") is emitted once per transaction stored for the first time: `{transaction_id, amount (major units of the home currency, signed: + in, − out), direction (in | out), counterparty (merchant, else description), counterparty_kind, flow, category, account (its name), account_kind (bank | card), status}`. `counterparty_kind`: a `transfer_in` / `transfer_out` is a `person` unless the name looks like a company's (`בע"מ`, `LTD`, `INC`: `business`); `card_bill`, `loan`, `interest`, `investment`, `own_transfer`, `fee` are the `bank`; no flow and no name `unknown`; else `business`. A provisional row (from a payment notification) is announced when it is made; a synced or imported row after the sync's reconciliation and classification (`classify.on_sync`, so flow and category are filled), unless a payment signal points at it (the twin a provisional row was merged into: announced already). Updates are never announced, nor a row dated more than `MAX_AGE_DAYS` (7) before it was stored (a first sync's history, an old statement). Its history: the user's rows by `created_at`, the same rules.

## Instant updates from the phone

`signals.py`. A payment notification on the phone becomes a transaction at once and pulls that card's sync earlier. Two ways in:

- **Google Wallet** (`com.google.android.apps.walletnfcrel`), already in the Inbox: `processing.schedule` emits `phone.notification.ingested`, which `addons/money/hooks.py` receives via `@addon.on("phone.notification.ingested")` and hands to `signals.observe` (the phone addon never imports money). It records the user's own new Wallet notifications, only for users with `money`.
- **The card / bank apps** never reach the Inbox: the phone posts them to `POST /api/money/signals`; a push is parsed as a payment only when its package is one of the user's providers' `payment_apps` (`providers.payment_apps(user)`), others are only recorded:

  ```json
  {"notifications": [{"key": "0|com.example.card|12|null|10123", "package": "com.example.card", "app_name": "Example Card",
                      "title": "Example Card", "text": "…", "posted_at": 1763460000000}]}
  ```

  → 200 `{"accepted": 1, "duplicates": 0}` (`accepted`: newly stored); 400 `invalid` when `notifications` is not a list; 403 `not_connected` without `money`. At most 200 items; one without a package or without any text is dropped. The phone sends the texts redacted and re-sends what is still in the shade when its listener reconnects: a push with a key and text already stored is a duplicate.

**Storage**: `money_signals` (`m0026_money_signals.py`), one row per signal: `source` `notification` (`notification_id`, once per user) or `phone_app` (once per user, key and text); title and text with codes redacted and ID / card / account numbers scrubbed; `posted_at`; `parsed`, `amount` (signed agorot: a payment is negative), `currency`, `card_last4`, `merchant`; `transaction_id` (the row it became or joined). Every push is kept, parsed or not, so parsers can be written from real samples. A user's signals older than 60 days are deleted at each of their signal batches and syncs.

**Parsing** (pure functions, each taking the user's providers' `PushWords` on top of the English ones, `signals.ENGLISH`): `parse_wallet(title, text, words)`: the title is the merchant, the text holds the amount (`₪350.30`, `$12.00`, `€35.00`, `£9.99`, `₪1,234.50`, a locale's `350.30 ₪` with bidi marks) and the card (`••8763`); "refund" (or a provider's word) makes it positive. `parse_push(title, text, words)`, a best effort until real samples exist: an amount with a currency sign or code (₪ $ € £, ILS / USD / EUR / GBP, a provider's own spellings) plus the card's last 4 (`••8763`, `ending in 8763`, a provider's pattern) or a merchant (`at …`, a provider's pattern); a bill or statement notice is not a payment. Only Wallet and the card / bank apps above are parsed: a push the phone sends from any other package is stored unparsed and never becomes a transaction (an app can call itself anything, not another app's package).

**Provisional transactions**: a parsed payment in the user's currency whose last 4 digits are one of the user's card accounts (`number`):

1. a provisional row of that amount on the card within 15 minutes exists (Wallet and the card's app announcing one payment) → the signal joins it;
2. else a scraped row is already there (the sync was quicker: same amount, that day or the day before, within 12 hours when both times are known) → the signal joins it, its time and notification are copied when missing and the alias is learned;
3. else, unless it is 5 days old or more, a new row: `source='notification'`, `status='provisional'`, `ext_key='n:<signal id>'`, `occurred_at` the posted time, `purchase_date` its local date, `amount` negative agorot, `description` the merchant as notified, `merchant` its remembered display name (else the same), `merchant_key`, the category from the merchant memory (aliases followed; a card company's own category of the merchant's earlier rows counts here) as `'memory'`, `flow='purchase'`, `notification_id` (Wallet). Then `schedule.request_soon(user, <the card's source>, minutes=30, reason="signal")`.

A payment in another currency (its charge in the user's currency is not known yet), a refund, another card (one not in Dana, a meal card) and a push that does not parse are only recorded.

**Reconciliation**: `signals.reconcile`, the first ingest hook, so a merge carries its category into classification. Each provisional (or unmatched) row of the synced source's accounts is matched to the scraped row (pending or completed) of the same account with exactly its amount, a purchase date within 2 days and no signal yet: the most similar merchant first (a learned alias, the same key, then common words or a common prefix of the key or display name), ties → the nearest time. The merge copies `occurred_at` (when the scraped row has none), `notification_id`, a category the user gave the provisional row (or any, when the scraped row has none) and its note to the scraped row, points the provisional row's signals at it, deletes the provisional row and learns the alias (`money_aliases`: the notified merchant's key → the scraped row's key, display name and category), so the next payment there is named and categorised as it arrives. A signal whose scraped row a pull replaced (a pending row back as completed under another key) is matched again, so its time and notification follow. A provisional row still alone 5 days after its `purchase_date` becomes `unmatched` (declined or reversed; checked at each sync and each signal batch). Sync's pending cleanup deletes only scraped rows, so provisional rows survive syncs until merged.

What the statuses mean for totals: `provisional` is a real payment not scraped yet and counts; `unmatched` is shown greyed and never counts (it can still merge if its row turns up); a merged provisional row no longer exists, so nothing is counted twice.

The Inbox stores a notification once per content, so two identical Wallet payments (same merchant and amount) arrive as one signal; likewise two identical pushes under one shade key.

## Page API and insights

One engine gives the page, Dana's tools, Now and the weekly review the same numbers: `periods.py` (named periods), `queries.py` (totals, lists, the overview), `insights.py` (recurring, yearly and unusual charges), `dashboard.py` (kinds, cash flow, the balance and its forecast, trends, merchants, insights: "Dashboards" below). Every function takes the user and reads only their rows; another user's account or transaction id answers like a missing one (`queries.NotFound`, 404). Totals, counts and breakdowns leave out `unmatched` rows and ₪0 lines (a card company's notice rows); lists show both.

**What counts.** Spending = rows whose flow is in `SPENDING_FLOWS`, shown positive (−sum of the amounts, so refunds reduce it); income = the `INCOME_FLOWS` rows. A row with no flow yet counts by its account (`store.FLOW_SQL`): on a card, money out is a purchase and money in a refund; on a bank account it is `other` (not spending). `unmatched` rows never count (lists show them, badged); provisional and pending rows do. Card-bill lines and own transfers are never spending. Every period is by `purchase_date`, so all of an installment plan's payments count on the purchase date. Hidden accounts are left out everywhere. A row with no category is "Uncategorized" (key `uncategorized`, as a filter too).

**Periods** (`plan.resolve_period(user, name | start/end)`: the pay cycles `this_pay_cycle` / `last_pay_cycle` ("Plan" below), everything else `periods.resolve(name | start/end, now)`; every route's `period=` and every tool's `period` go through it, today from `core.clock`): `today`, `yesterday`, `this_week` / `last_week` (weeks start on `clock.week_start_day()`: `WEEK_START`, else the day after the weekly review's day, Sunday by default), `this_month`, `last_month`, `last_30_days`, `this_year`, `last_year`, `YYYY-MM`, `YYYY`, or `start` + `end` (both inclusive; `end` defaults to today). A period in progress ends today and compares with the same elapsed span before it ("at this point last month": 1–18 Oct for 1–18 Nov, clamped to the shorter month) and, for a month or year, with all of the previous one; a whole past period compares with the whole one before; a custom range with the same number of days before it.

**Queries** (`queries.py`): `summary(user, period, category=, merchant=, account_id=, flow=, group_by=)` → `{period, flow, category_label, total, count, breakdown: [{key, label, total, count}], compare: [{label, start, end, total, count}]}` — `category` is a group, a category, a label in either language or `uncategorized`; `merchant` matches the merchant key's prefix or the full-text index (merchant, description); `flow` is `spending` (default), `income` or one flow; `group_by` is `group` | `category` | `merchant` | `account` | `month` | `week` | `day` (time groups oldest first, the rest largest first). `category_tree` (groups → categories), `search` (full text over merchant / description / memo / note with every word a prefix, or an amount when the query is only a number; absolute ₪ `min_amount` / `max_amount`; newest first by purchase date, then time, then id, with a keyset cursor), `transaction` (one row in full), `overview`, `months`, `changes`, `week` (the weekly review's section), `find_account` (an id, last digits, label, company or kind → one account), `chat_context` / `context_prompt` (the `transaction` chat kind).

**Recurring** (`insights.recurring(user)` → `{items: [money out], income: [money in], monthly_total}`): rows of the last 800 days grouped by merchant key and direction; a series is recurring when every gap fits a cadence (one stray gap allowed from 3 gaps up) — weekly 6–8 days in ≥ 4 weeks, monthly 26–35 days in ≥ 3 months, every two months 50–80 days in ≥ 3 months (utilities, the municipality: a bimonthly bill wanders around its date), yearly 350–380 days in ≥ 2 years — its last charge is recent (17 / 45 / 90 / 400 days) and consecutive amounts stay within 5 % of each other, with at most one price change (flagged `price_change {from, to, since}`; a lone lower first charge is a part month — joined mid-cycle — not an old price); a bill whose amount follows usage or the household (categories utilities, insurance, phone & internet, subscriptions, health, housing, salary, benefits) needs only the cadence (`variable: true`, typical amount = the median of the last three of its latest run). A merchant whose rows come under two spellings (two keys, one display name) is tried again by display name; the item lists both in `merchant_keys`. The next date keeps the usual day of the month (the most common of the last six: a salary paid late once on the 2nd is still expected on the 1st). Card installments, card bills and own transfers are never recurring. Each item: merchant, category, cadence, typical `amount`, `monthly_cost` (`amount × insights.per_month(cadence)`: a bimonthly ₪600 bill is ₪300 a month), `count`, first / last / next date, account. `insights.cadence_text(cadence)` gives the words ("a month", "every 2 months", …) for tools and lines.

**Yearly** (`insights.yearly(user)`, `detect_yearly(rows, today, fixed_keys)`): charges that come once a year — insurance renewals, the car licence and service, a yearly subscription, school fees, a tax. Money out in the categories insurance, car, subscriptions, education, taxes, ₪300–₪10,000 a renewal (an installment plan counts at its total: a ₪3,600 policy in 12 payments is one ₪3,600 renewal), not a merchant already in a monthly / bimonthly series. Rows within 45 days of each other are one renewal, and the next is expected 12 months after the last (a single renewal is enough); two renewals less than 300 days apart mean it is not yearly; it stops being expected 60 days after its next date passes. The user's marks win: `yearly = 1` makes any row a renewal, `yearly = 0` or `one_off = 1` keeps it out. Each: `{merchant, merchant_key, category, category_label, amount (the last renewal), payments, last_date, next_date, monthly_cost, marked, row_ids, account_id, account_kind}`. **Unusual** (`insights.unusual(user, since)`, newest first, one reason each): the same amount at the same merchant twice within 10 minutes (both with exact times, not a notification row beside a scraped one; never two payments of installment plans), ≥ 3× the median of ≥ 4 earlier charges of the merchant (and ≥ ₪200), or a first charge from a merchant over ₪500 — not in the first 60 days of the user's data (every merchant is new then). An installment plan is judged once, by its total; each with `title` ("₪1,500.00 at סופר פארם"), `why` ("about 14× the usual ₪105.00 there") and the transaction. `find_unusual` is the detector; `unusual` passes its result through `explain.screen`: a charge the user answered (or whose merchant they asked not to flag) or that something else in Dana explains is not flagged ("Explaining a charge", "Choices"). `flag_of(user, row)` is one row's raw flag (the detail's `flag`).

Routes (`api.py`, its page section; every amount in agorot, dates ISO, `end` inclusive). `tests/fixtures/money_web.json` holds every payload of a synthetic two-user dataset (written by `WRITE_WEB_FIXTURE=1 bin/test test_money_page`):

| Route | Answer |
|---|---|
| `GET /api/money/overview?month=YYYY-MM` | `{month, period, spent {total, count, compare}, income {total, count}, cards [{id, label, number, company, company_name, next_charge, next_charge_date, billed_from_account_id}], banks [{id, label, number, company, company_name, balance, balance_at}], recurring_monthly, uncategorized, sources [{id, company, company_name, label, name, state, state_reason, last_ok_at, last_sync_at, next_sync_at}], last_sync_at, attention [{source_id, name, state, reason}], unusual [{transaction, reason, title, why, text, typical?, duplicate_of?}]}` + the dashboard tiles (`everyday`, `net`, `income_month`, `income_typical`, `set_aside`, `one_off`, `fixed_monthly`, `yearly_monthly`, `forecast`: "Dashboards") |
| `GET /api/money/pace?month=` | `dashboard.everyday_pace`: `{month, label, days, today, this_month [cumulative everyday agorot, null after today], typical [day by day] \| null, low, high (quartiles) \| null, months}` |
| `GET /api/money/cashflow?n=12&end=YYYY-MM` | `dashboard.cashflow` (`n` ≤ 36) |
| `GET /api/money/balance?days=180` | `{history [{date, balance}], forecast \| null}` (`days` ≤ 366) |
| `GET /api/money/trends?month=` | `dashboard.trends` |
| `GET /api/money/explore?month=&mode=everyday\|everything&group=&category=&merchant=` | `explore.explore`: one slice of Spending's drill ("Dashboards", Explore); a category outside its group or a bad mode → 400 |
| `GET /api/money/merchants?period=\|start=&end=&limit=15` | `{period, merchants [...]}` (default this month; `limit` ≤ 50) |
| `GET /api/money/insights?month=` | `{month, items [{kind, tone, title, detail, amount, link}]}` |
| `GET /api/money/categories?period=\|start=&end=` | `{period, total, count, compare, groups [{key, label, total, count, categories [{key, label, total, count}]}], taxonomy {groups [{key, label, label_he, income, categories [{key, label, label_he}]}], flows, spending_flows, income_flows}}` (default this month) |
| `GET /api/money/months?n=12` | `{months [{month, label, total, count, groups {group: agorot}}], groups [{key, label}]}` |
| `GET /api/money/transactions?period=\|start=&end=&q=&category=&account=&min=&max=&cursor=&limit=` | `{transactions [item], next_cursor}` — no period: all time; `limit` ≤ 200 (50) |
| `GET /api/money/transactions/{id}` | the item + `memo`, `source`, `notification_id`, `installment {number, total, purchase_amount}`, `foreign {amount, currency}`, `bank_category`, `created_at`, `updated_at`, `same_merchant {count, total, first_date}`, `one_off`, `yearly` (the user's marks: true / false / null), `flag {reason, why} | null` (what `insights.find_unusual` would flag it for), `explanation {text, matches [{source, title, detail, at, ref {type, id}}]} | null` ("Explaining a charge"), `choice` (the user's answer that applies: the charge's own, else its merchant's; a `choices` row, or null); never the stored `raw` |
| `PATCH /api/money/transactions/{id} {category?, for_merchant?: true, note?, flow?, one_off?, yearly?}` | `{transaction, changed, undo_id}` — `rules.set_category` / `set_note` / `set_flow` / `set_mark` (`one_off` / `yearly`: true, false, or null = back to Dana's call); one undo id for everything the call changed; 400 `invalid` for an unknown category key or flow, or nothing to change |
| `GET /api/money/recurring` | `insights.recurring` + `yearly [insights.yearly]`, `yearly_monthly` |
| `GET /api/money/flow?period=\|start=&end=&by=kind\|account` | `plan.flow_chart` ("Plan" below; default this month, by kind; `period` takes the pay cycles too) |
| `GET /api/money/bills?about=` | `plan.register`, each item with `saving {key, title, status} \| null` (`plan.link_savings`: the active savings item whose merchant scope covers it) |
| `GET /api/money/afford?amount=<agorot>&payments=1&date=&on=card\|bank&label=` | `plan.afford` · 409 `no_balance` without a bank balance · 400 for an amount ≤ 0, payments outside 1–36, another `on` or a bad date |
| `POST /api/money/transactions/{id}/choice {choice}` | `{choice, undo_id}` (`marks.choose`; `choice` `expected` \| `one_off` \| `not_mine` \| `quiet`) · 400 `invalid` · 404 |
| `GET /api/money/choices` | `{choices [{id, scope, ref, choice, choice_label, label, created_at}]}`, newest first |
| `DELETE /api/money/choices/{id}` | `{removed, undo_id}` · 404 |
| `GET /api/money/alerts` | `{alerts [{kind, title, event, watch_id}]}`: the default money watches (`alerts.defaults`; `watch_id` null when none was made) |
| `GET /api/money/over-time?months=12&date=` | `over_time.over_time` ("Money over time"; `months` ≤ 36) · 400 `invalid {field, message}` for a date beyond the forecast |
| `POST /api/money/own-accounts {label, value}` | 201 `{account {id, label, value, value_at}}` · 400 `invalid` |
| `PATCH /api/money/own-accounts/{id} {label?, value?}` · `DELETE /api/money/own-accounts/{id}` | `{account}` · `{ok: true}` · 404 for anything but the user's own account |
| `GET /api/money/changes?since=<cursor>` | `{changed, cursor}`: a hash of the count and newest `updated_at` of the user's transactions, accounts and sources and of their pending code requests; the page polls it every 30 s while open and refetches when `changed` |

A list item: `{id, account_id, account_kind, account_label, purchase_date, charge_date, occurred_at, amount, merchant, merchant_key, description, memo, category, category_label, group, group_label, category_source, flow (as the numbers use it), spending, kind (fixed \| yearly \| one_off \| everyday \| null: not spending), status, note, badges [{type: provisional | pending | unmatched} | {type: installment, number, total} | {type: foreign, amount, currency}]}`. Malformed periods, months, numbers and cursors answer 400 `{error: "invalid", field?, message}`.

### Price checks

Price checks come from the user's registered `PriceChecks` provider (`providers.price_checks(user)`; e.g. `money_il`'s checks). A check runs only when the user asks (`POST /api/money/savings/{key}/check`); without a provider, checks show as `unavailable` (503). Results are stored per user in `money_market_checks`.

## Dashboards

`dashboard.py` turns the rows into the numbers of the Money tab's four views, Dana's `money_overview` (its "Stands out this month" lines) / `money_forecast` and the insight cards. Every function reads one `Book` (`dashboard.load(user)`: the user's rows of the last 800 days with their effective flow, their recurring and yearly charges and each spending row's kind), built once per request; `build(rows, today)` is pure, for the tests and backtests.

**Kinds** (`spend_kinds`): each spending row is one of

- **fixed**: a loan payment (the mortgage), or a merchant of a monthly / bimonthly / weekly series (the municipality, electricity, the phone, insurance paid monthly, subscriptions);
- **yearly**: a renewal found by `insights.detect_yearly` (above), or marked yearly by the user;
- **one_off**: marked by the user, or a purchase of at least ₪2,000 (`ONE_OFF_MIN_AGOROT`; an installment plan at its total) that is neither fixed nor yearly — a car, furniture, a wedding gift, a flight; a refund within 120 days at the same merchant as a one-off is a one-off too;
- **everyday**: the rest.

The user's marks win (`one_off`, `yearly`: 1 / 0; NULL = Dana decides). Money set aside (`investment` flow), own transfers, card bills and income are not spending and have no kind. **Typical** everywhere = the median of the last 6 whole months before (`TYPICAL_MONTHS`, `whole_months`: from the user's first month with data; a month with nothing counts as 0), so one ₪27k month never moves the baseline.

**Cash flow** (`cashflow(book, n=12, end=)`): per month, `income`, `fixed`, `yearly`, `everyday`, `one_off`, `spent` (their sum), `set_aside`, `net` (income − spent; money set aside is not spent) and `savings_rate` (net / income); `totals` over the span and `typical` (medians of the whole months shown).

**Balance history** (`balance_history`): the bank balance at the end of each day, rebuilt backwards from the bank accounts' last balance through their own rows (a bank that gives every movement makes the line exact).

**Forecast** (`forecast(user, days=180)`, pure `project(book, accounts, balance, as_of, days)`): the bank balance day by day from its last balance, **one-offs left out**:

- recurring income and bank debits (the salary, the mortgage, standing orders) on their next dates at their typical amounts (`estimated` when the amount varies); a date already passed by a little moves to tomorrow; a payment due on a weekend day reaches the bank on the next working day (`bank_day`: Saturday when the week starts on Sunday, else Saturday and Sunday);
- each card bill on the card's billing day (from `next_charge_date`, else its most common charge day), holding `parts`: `known` (rows already charged to that date, or the card company's `next_charge` when larger), `installments` (the remaining payments of installment plans), `fixed` (the card's recurring charges falling in that cycle), `yearly` (renewals spread over their payments) and `everyday` (everyday spending at its usual rate, day by day on the card most of it went to in the last 60 days); a purchase reaches the first bill at least 2 days after it (`bill_date`);
- yearly charges on their next dates (an insurance renewal in 12 payments lands on 12 bills; a bank one on the bank);
- everyday bank spending at its usual rate, a little each day.

The usual everyday rate is the mean of the last 6 whole months without the busiest and the quietest (from 5 months up; a median under-counts, as busy months are further above it than quiet months below), and the band (`low` / `high` on every day, `range` on a card bill) runs from the quietest to the busiest of those months. The result: `{as_of, end, balance, series [{date, balance, low, high}], events [{date, kind (income | fixed | yearly | card_bill), label, amount, estimated, parts?, items?, range?, account_id?}], soon_low {date, balance, days} (the lowest in the next 45 days, `SOON_DAYS`), low_point {date, balance} (the lowest after today), rates {card {low, typical, high, months}, bank}, plans [{merchant, amount, dates, total, left, number, of, account_id}], yearly [the renewals ahead], left_out [the biggest one-offs of the last 12 months], left_out_total (net of their refunds)}`. Backtested on a year of real data, the expected balance was within about ₪1,100 at 14 days and ₪2,900 at 30; further out it follows the last months' spending, so a season that spends more than they did shows as a drift the band does not cover.

**Trends** (`trends(book, month=)`): spending by group and category for a month, one-offs left out — `total`, `typical`, `on_track` (a month in progress, from day 7: spent so far + the typical everyday spending of the days left + recurring charges still due this month; scaling up what was spent would make one ₪1,500 payment a ₪2,500 month), `delta` and 12 months of values; `everyday {total, typical, on_track}`; **movers** (the categories whose everyday spending is furthest from typical: at least ₪150 and 25 %, `up` / `down` / `new`; fixed and yearly charges never — a bimonthly bill doubles its category every other month, a renewal is expected, and a fixed cost that changes is a price change; drops only once the month is over); the month's one-offs. `everyday_pace(book, month)`: everyday spending day by day (cumulative) against the median of the months before and their quartiles.

**Explore** (`explore.explore(book, month, mode=, group=, category=, merchant=)`, `GET /api/money/explore`): Spending's drill, All spending → a group → a category → a merchant → its charges, one step per call. A slice's `total`, `typical` (the median of the whole months before), `count` and `series` (12 months, ending this month, or the asked month when it is older); its `parts` one level down (`parts_level`: group, category or merchant; each with its total, typical, count, share of the slice and 12 months; merchants past 11 fold into one "N more merchants" part that does not drill); its `path` below All spending; its `charges` of the month (the 8 biggest, or every one, newest first, at a merchant, each with its `kind`). `mode=everyday` leaves one-offs out (what trends count), `everything` counts every charge. A group of one category (Health, Other, Uncategorized) goes straight to its merchants. A merchant is its `merchant_key` (or `~` + its name). The explorer's group or category is the page's focus (the Transactions filter), so a mover, a Flow group or Overview's bars drill it too.

**Merchants** (`merchants(book, start, end_exclusive)`): the merchants spent at most in a period, each with count, total, average, first date, months active of the last 12, 12 monthly totals, and whether every row was a one-off.

**Insights** (`month_insights(user, month=)`, rules in `insights_for`): a ranked list `[{kind, tone (good | bad | warn | info), title, detail, amount, link {view, category?, id?}}]` whose every number comes from the engine — everyday spending on track for vs typical (a past month: its total vs typical), the lowest balance in the next 45 days (the month in progress), the net of a past month, the movers, price changes since the month before, yearly charges in the next 45 days, what is left on installment plans, the month's biggest one-off, unusual charges (not one-offs, and a yearly renewal only when charged twice), money set aside this year. Cards from other engines are added at position 2 of the month in progress (`on_insights`: the savings card). **Tiles** (`tiles`, in the overview): `everyday`, `net`, `income_month`, `income_typical`, `set_aside`, `one_off`, `fixed_monthly` (recurring charges a month + yearly ones spread), `yearly_monthly`, `forecast {balance, as_of, soon_low, low_point, end, end_balance, next [4 events]}` (the month in progress only). `annotate` / `with_kind` add `kind` to transaction payloads.

## Plan

`plan.py`: pay cycles, the Flow chart, what is left until payday, "can I afford it?" and what the user pays for. Every number comes from the `Book` (above); a model never makes one.

**Salary and pay cycles.** `salary(book)` is the user's pay: the regular monthly income into a bank account (`insights.detect_recurring`, money in) in the `salary` category with the largest monthly amount, else the largest such income; `dates` are its paydays (payments within 5 days are one payday: a salary and its bonus). A **pay cycle** runs from one payday to the next; the one in progress ends at the next expected payday (`next_payday`: the item's next date on a working day, `bank_day`; a salary not paid by then is `late` and expected tomorrow). `cycle_period(book, back)` gives it as a `Period` (in progress: so far, compared with the same number of days of the cycle before and all of it; a past one with the cycle before). The period names `this_pay_cycle` and `last_pay_cycle` resolve through `resolve_period`; without a salary they answer "no pay cycle" (a 400 / an `Error:`).

**Flow chart** (`flow_chart(book, period, by="kind" | "account", accounts)`): `{period, by, income, spent, set_aside, left_over, from_savings, sources [{key, label, amount}], middle [{key, label, amount, groups [{key, label, amount}]}]}`. Sources: income by category, the 5 largest and "Other income". Middle: the spending by kind (fixed, yearly, everyday, one-offs, as the cash flow counts them) or by account (a household with more cards and accounts later reads the same chart), each split by group; refunds net inside a group and a group left at zero or below is dropped, so `spent` is the sum of `middle`. `left_over` = income − spent − set aside when positive; otherwise `from_savings` is what was missing.

**Left until payday** (`left_until_payday(book)`, in the overview as `payday` for the month in progress, in `money_overview`): `{cycle {start, end}, payday, late, days_left, salary {merchant, amount}, income, fixed, yearly, set_aside, everyday, one_off, due [{date, label, amount, kind}], due_total, left, per_day, usual {rate, ahead}, status}`. `left` = the cycle's income − fixed and yearly charges paid so far − money set aside − fixed and yearly charges still due before payday (recurring ones at their typical amount on their next dates, a slightly late one tomorrow; yearly ones at the last renewal) − everyday spending so far. One-offs are reported (`one_off`), not subtracted: they come from savings as often as from the month. `per_day` = left ÷ the days to payday; `usual.ahead` = the everyday rate (the forecast's, card + bank) for those days; `status`: `over` (left < 0), `tight` (left < the usual pace), `ok`.

**Can I afford it?** (`afford(book, accounts, amount, payments=1, when=None, on="card", label="")`): the forecast (`dashboard.project`, with `extra`) with and without the purchase, split into monthly payments from `when` (default today): on the card into the main card's bills as `installments` (items of kind `planned`), on the bank as debits (`kind` "planned"). The horizon is the last payment + 45 days (at least 90). `{amount, payments, payment, date, on, before {low {date, balance}, end_balance}, after {…}, drop, verdict, floor, end, left_until_payday {before, after} | null}`: `low` is the lowest balance from the first day the two forecasts differ (a card purchase: its first bill); `verdict` `fine` above the forecast's warning line (₪2,000, `dashboard.LOW_BALANCE_AGOROT`), `tight` above zero, `short` below; when bought before payday, what is left until payday loses the price (or one payment).

**What I pay for** (`register(book, about=None)`): every recurring charge (at its typical amount) and yearly charge (at its last renewal) in sections — Home (rent and mortgage, utilities, home), Insurance, Phone & internet, Subscriptions (and entertainment), Car & transport, Health, Kids & education, Loans, fees & taxes, Other — each item `{key, merchant_keys, merchant, category, category_label, cadence, amount, payments, monthly, yearly, next_date, last_date, since, price_change, variable, account_label, account_kind}`; sections and items by their cost a year; `monthly`, `yearly`, `income_typical` and `income_share` (the monthly total over the typical income). `about` keeps a category or group (key or label, either language: "insurance", "ביטוח") or the merchants whose name contains it ("partner").

## Explaining a charge

`explain.py`. Before a charge is flagged as unusual or new, and on a transaction's detail, Dana looks for its amount in what other add-ons hold, through the provider key `money_evidence` (`@addon.provide("money_evidence")`; every add-on of the user that answers is asked, a failing one is logged and skipped):

```
f(user, amount: float, start: datetime, end: datetime) -> [{source, title, detail, at, ref {type, id}}]
```

`amount` is positive, in major units (1200.0); `start` / `end` are aware and span 30 days before the purchase day to 7 after. `source` is `call` | `entry` | `email` | `notification` | another add-on's word; `title` reads after "the quote from" / "the price in" / "matches" ("the call with Gal"); `detail` is the words that name the amount (≤ 200 characters); `ref` points at the item. `core.text.mentions_amount(text, amount)` finds an amount the ways people write it (1200, 1,200, 1 200, 1.200, 1200.50), never inside a date, a phone number or a longer number. Answering it today:

- **phone**: a call whose key facts of kind `money` name the amount ("the call with <contact>"), and notifications whose title or text does — not the payment notifications money read as the payment itself (`money_signals.notification_id`);
- **gmail**: the emails it announced (`gmail_received`: subject and snippet), "the email from <sender> (“subject”)";
- **knowledge**: the user's visible entries updated from 120 days before the window to its end whose title or a field value (an option's price) names it, "“<entry>” in <project>".

Only charges of at least ₪100 (`MIN_AGOROT`) are looked up (an installment plan whatever its payment): smaller amounts are named everywhere. An installment plan is looked up by its total and by its payment, a foreign charge also by its amount in its own currency. The matches come best first (a call's quote, then an entry, an email, a notification; then the closest in time), at most 5, one per item. `explain(user, txn_id)` → `{text: "Possibly matches the quote from the call with Gal on 10 Nov", matches}` or null; the detail and the `transaction` chat show it (the chat inside an `untrusted` frame: the words come from others).

## Choices

`marks.py`: what the user said about a flagged charge (the Now card's choices, the detail's buttons, `POST transactions/{id}/choice`), one row of `money_marks` each:

| Choice | Means | Stored on |
|---|---|---|
| `expected` | It was expected: not flagged again | the charge |
| `one_off` | A one-off: not flagged again, and its `one_off` mark is set (typical spending and the forecast leave it out) | the charge |
| `not_mine` | Not the user's: not flagged again; it stays listed, to follow up | the charge |
| `quiet` | Don't flag this merchant: none of its charges is flagged | the merchant key |

Every choice is listed under **Your choices** (the Cash flow view, `GET choices`) with its date and "Take back" (`DELETE choices/{id}`: a one-off's mark goes back to Dana's call); each change registers an Undo. A new choice for the same charge or merchant replaces the old one. The detectors read `marks.flags_off(user)` (answered charges, quiet merchants).

## Money events

`event_types.py` declares the money events (for watches: `../docs/addons.md`, "Events"; amounts in major units of the home currency, each with `title` and `text`, the words of the notice), and `alerts.py` finds them: the `send_alerts` job (`hooks.py`, every 30 minutes) runs `alerts.tick`, which emits at most 3 a run, only between 08:00 and 21:30 local time. `event_types.emit_once(user, key, event, data)` stores the key in `money_events` before the event goes out, so one is never emitted twice (a timely notice is not retried); the table is each event's history (`money_events` by event and time, for watch dry runs and the compiler's examples).

| Event | Emitted when | Key | Fields |
|---|---|---|---|
| `money.forecast.low` | The forecast's bank balance goes below ₪2,000 (`dashboard.LOW_BALANCE_AGOROT`) within 14 days | `low_balance:<date>` | `date, days, balance, floor, due, due_amount` |
| `money.charge.unusual` | A flagged charge of the last 2 days (`insights.unusual`: unexplained, unanswered) | `unusual:<transaction id>` | `transaction_id, amount, counterparty, account, reason (large \| first_time \| duplicate), why, typical` |
| `money.income.late` | The salary has not reached the bank 2 days after its usual day | `salary:<expected date>` | `counterparty, amount, expected_date, days_late` |
| `money.bill.due` | A card bill within 5 days (`bigger_than_usual` yes when ≥ 1.25× the median of the card's last 6 bills and ≥ ₪1,000 more), or a yearly charge within 14 days with last year's amount | `card_bill:<account id>:<date>` · `renewal:<merchant key>:<date>` | `kind (card_bill \| yearly), counterparty, amount, usual, bigger_than_usual, date, days, payments` |
| `money.price.changed` | A recurring charge's price changed within the last 14 days | `price:<merchant key>:<since>` | `counterparty, old_amount, new_amount, change, change_pct, cadence, since` |
| `money.saving.suggested` | Once a month, **this month's move**: the best open way to save (the first open, active savings item with a saving, in the Save view's order) and its first step | `move:<YYYY-MM>` | `saving (the item key), saving_low, saving_high, step` |

**Default watches.** Money pushes nothing itself: what reaches the user is a watch on these events, so the user sees each one on the Watches page and can pause it, change its conditions or wording, or delete it. `alerts.ensure_defaults` (every tick, only when an add-on answers `watch_create`: the watches add-on) makes one watch per kind of `alerts.DEFAULTS` — the low balance (`days ≤ 14`), an unusual charge (`reason` in large / first_time / duplicate), a late salary, a yearly charge (`kind = yearly`), a bigger card bill (`kind = card_bill` and `bigger_than_usual = yes`), this month's move — each repeating, no cooldown, notifying `{text}` now (`docs/watches.md`), and records it in `money_default_watches`; a kind whose row is `paused` gets a paused watch. A watch the user deleted is never made again (its row keeps the id), and a price change has no default watch (the user can watch `money.price.changed`). `GET alerts` lists them (the Cash flow view's **Money alerts**, each linking to the Watches page). Without the watches add-on, money events are still recorded and offered to other add-ons, and nothing is pushed. This month's move is also the first card in Now's ways to save (`money_save:<key>`, source "Money · This month's move") while the item is open.

## Money over time

`over_time.py`. **Tracked money** = the bank balance + the investment accounts' value − the card bills not paid yet: what Dana can see, labelled "Tracked money", never net worth. Accounts Dana cannot read (a pension, savings elsewhere) are added by hand as **own accounts** (`POST own-accounts {label, value}`: an investment account of company `manual` whose value the user updates; each update is that day's value in `money_account_values`), so they count from then on.

`over_time(user, months=12, at=None)` → `{label, about, currency, now, series, projection, at, accounts {bank, investment, card, own [{id, label, value, value_at}]}}`, each point `{date, bank, investments, card_bills, total, partial, low?, high?}` (minor units; `partial`: some part is not known that day, e.g. before an account's first stored value):

- `series`: each month's end over `months` (≤ 36), the last point today. The bank balance rebuilt day by day (`dashboard.balance_history`), each investment account's last stored value on or before the day, and the card rows bought on or before the day and charged after it.
- `projection`: the next 12 month ends, within the forecast (`dashboard.FORECAST_MAX_DAYS`, 366 days): the forecast's bank balance and range, the investments at today's value with a range widened by their monthly swings of the last year (× √months), minus the card bills charged in the month after the day.
- `at`: one day's point (`kind` `past` | `future`); a day beyond the forecast is refused (`Invalid`, 400).

The Plan view's **Tracked money** card draws it (the series, then the projection with its band), and `money_over_time(date?, months?)` says it in words.

## Search, briefing and review

- **Search** (`@addon.search`, `hooks.search_money`): the user's transactions whose merchant, description, memo or note match, or whose amount is the query (`queries.search`), as hits of kind `transaction` ("₪1,200.00 · Merchant", "account · date · note"); a hit opens the transaction.
- **Briefing** (`@addon.briefing("money", rank=35)`, off by default): bills due today (the forecast's events) and the unusual charges since yesterday: `{due [{label, kind, amount, estimated}], unusual [{transaction_id, title, why}]}`; nothing when there is neither.
- **Weekly review** (`@addon.review("money")`): the week's section (`queries.week`, `savings.week_line`) and up to 3 items of type `saving` — the best open ways to save and spending to watch with a suggested target — each answered from the review with `accept` (I'm on it; spending to watch: Worth it), `dismiss` (Not for me) or `target` (track the suggested target), through `savings.update`.

## Savings

`savings.py` finds ways the user could save in their own rows and keeps their choices about them. Central-bank rates come from the user's provider (`providers.rates(user)`), and so do the price checks the user asks for (`providers.price_checks(user)`) and the ways to save that belong to a country (`providers.savings_rules(user)`: the detectors, outcomes, words, local names, pages and call scripts above). Without a provider the detectors below run with English words and generic steps. Every number is computed in code. A model never produces one. Every saving says its **basis**:

- `measured`: from the user's own charges, such as fees paid, a markup or interest not earned;
- `increase`: what a price rise costs a year;
- `market`: against a price check.

An item without a credible saving has `saving: null` and `at_stake` (money a year; a `spree`'s is the total of its one burst of orders).

Two groups:

- **Ways to save** (`save`), with statuses `open`, `doing`, `done`, `dismissed`, `snoozed`.
- **Spending to watch** (`watch`), with statuses `open`, `accepted` ("worth it"), `watching` (with a monthly target).

**Detectors** (`DETECTORS`, then the user's providers' `detectors`). They are pure over a `Context`: the `Book`, accounts, investment accounts and trades, the policy rate, FX rates, the user's answers, their latest price checks and their providers' `rules`. A failing detector is logged and skipped. All amounts are agorot.

| Type (key) | Fires when | Numbers |
|---|---|---|
| `bill` (`bill:<merchant key>`) | A recurring charge in phone & internet, insurance, subscriptions, health or utilities rose (`price_change`) in the last 18 months, by ≥ 10 % and ≥ ₪10 a month. A charge a provider's `own_bills` claims is left out (its own detector handles it, e.g. a utility whose bill follows usage). | `increase` = the rise × 12 a year. `at_stake` = the new price a year. Phone & internet asks what the bill is for (`service`), and how many `lines` for mobile, before its `telecom` check (`params {service, lines, current_price}` in whole ₪). A check makes it `market`: high = (now − the best 12-month average) × 12, low = from the 3rd best or the median. A provider's `bill` script is the call script. |
| `cash` (`cash:<account id>`) | An investment account holds ≥ ₪2,000 cash with no interest in 90 days. | `measured`: cash × (policy rate − 0.3 %). It names a money market fund (a holding whose name has a `money_market_fund` word) the account already holds. |
| `cushion` | The bank balance's lowest point over 90 days (≥ 60 days of history) leaves ≥ ₪3,000 idle. | Idle = floor − a month of typical fixed costs, and floor − ₪3,000 (low / high), × (policy rate − 0.3 %). |
| `fx` (`fx:<card account id>`) | Foreign-currency purchases on a card in 12 months: ≥ ₪3,000 charged and ≥ ₪100 over the central bank's rate of each day. | `measured`: the markup. After an `fx_card` check, the markup minus each alternative's fee % and monthly fee × 12: the best (high), the median (low). If no alternative costs less, the saving is null. |
| `fees` | Bank and card fees (flow `fee` or category `fees`, penalties left out) total ≥ ₪60 in 12 months. | `measured`: the 12 months' fees. A provider's `fees` script is the call script. |
| `renewal` (`renewal:<merchant key>:<YYYY-MM>`) | A yearly insurance charge (or a car one whose text has an `insurance` word). Listed all year so the date is in view: coming up until 60 days before its next date (`timing.from`), due from then until 14 days after. | `at_stake` = last year's amount. A compulsory policy (a `compulsory` word) links the provider's `car_insurance_prices` page when there is one. |
| `insurance_review` | Insurance paid monthly and yearly totals ≥ ₪1,500 a year. | `at_stake`; the first step opens the provider's `insurance_policies` register, else lists the policies from the insurers' and the employer's papers. |
| `subscriptions` | Subscription lines (recurring, yearly, or ≥ 2 charges in 12 months; the rest grouped by display name, so a service's spellings and invoice codes are one line) total ≥ ₪300 a year. | `subitems`, one per line. The lines marked `cancel` give a `measured` saving. A cancelled line whose expected charge did not come leaves the list and the total, and stays as an inactive subitem. |
| `mortgage` | A monthly loan payment ≥ ₪2,000. | "Worth checking" only. `at_stake` = the payments a year, with the policy rate now and a year ago. |
| `creep` (`creep:<bucket>`) | Eating out, shopping, entertainment or subscriptions: the last half of the whole months vs the half before (6 vs 6 from a year of data, 5 vs 5 from 11 months, from 6 months up) are ≥ 1.5×, ≥ ₪200 a month more, and the median ≥ 1.3×. One-offs and foreign rows are left out. | `at_stake` = (new − old monthly average) × 12. `suggested_target` = halfway back, rounded to ₪50. |
| `spree` (`spree:<merchant>:<start date>`) | ≥ 5 discretionary orders at one merchant within 7 days, totalling ≥ ₪500. The latest such run counts. | The run's total. |
| `leak` (`leak:<merchant>`) | A merchant (by display name, as for sprees and overlaps: a cloud bill whose every description carries an invoice code is one merchant; targets match the name) that is not fixed and was charged in the last 45 days: ≥ 6 small charges (median ≤ ₪60, ≥ ₪250 in 12 months), or the last 3 months ≥ 1.5× and ≥ ₪60 over the 3 before. | 12 months' total. |
| `overlap` (`overlap:<niche>`) | Two services of one niche (AI assistants, video, music, cloud storage; subscriptions and entertainment rows only) were both charged in 60 days. | Each one's recurring cost a year, else what it cost in the last 12 months (never a projection of a few recent charges). |
| `penalties` | Fines, late fees, interest and withdrawal fees (`savings.PENALTY_WORDS` and a provider's `penalty` words; never the cash withdrawn) total ≥ ₪1 in 12 months. | 12 months' total. |
| `late_night` | ≥ 8 discretionary purchases (or ≥ ₪1,000) between 23:00 and 05:00 in 90 days. | × 365 / 90. |

**Item payload** (`GET /api/money/savings` → `{as_of, rate {policy, date, year_ago, year_ago_date} | null, totals {low, high, count, saved, saved_yearly, watch_count}, items}`). Each item has these keys:

- **Identity and status:** `key`, `type`, `group`, `status`, `status_at`, `snooze_until`, `first_seen` (a local date), `new` (first seen ≤ 7 days ago), `active` (its detector fires now).
- **What it is:** `title`, `summary`, `saving {low, high, basis} | null`, `at_stake`, `effort {minutes, how: call | online | app | review | compare}`, `timing {from, until, label} | null`.
- **Why:** `evidence {lines, series [{date, amount}], link {view, q?, category?} | null}` and `math` (lines).
- **What to do:** `steps [{text, url}]`, `script {lang, text} | null` (a provider's script, in its `script_lang`), `questions [{id, text, options [{value, label}], answer}]`.
- **Price check:** `market {topic, params, state: none | checking | ok | failed | unavailable, checked_at, stale, items, sources, error, needs_answer} | null`.
- **Lines and scope:** `subitems [{key, merchant, amount, cadence, yearly, next_date, choice: keep | cancel | null, active}] | null`, and `scope {merchant_keys | categories, keywords?, hours?} | null`. A merchant scope counts all of the merchant's spending. The others leave out one-offs and foreign rows.
- **Watch items:** `target {monthly, this_month, on_track (null in a month's first 2 days while under), days_left, months [{month, spent, target, under}], saved} | null` and `suggested_target`.
- **Ways to save:** `outcome {state: waiting | confirmed | no_change, saved, saved_yearly, detail} | null`.

Order: due items first (`timing.from` passed), then the saving's midpoint per minute of effort, then the money at stake. Totals add up the open / doing active ways to save that have a saving. `saved` = confirmed outcomes plus targets' `saved`.

**The user's choices are never hidden.** A row of `money_savings` holds the first sighting, the last detected payload (`snapshot`), the status, the answers, the target and the baseline. An item whose detector stops firing stays listed, rendered from its snapshot with `active: false`, while it has a status other than `open`, a target, or a subscription choice. Every status can be changed back:

- `open` gives the item back to Dana: an inactive item then drops out, and comes back when its detector fires again.
- A snooze (default 30 days) ends by itself.
- A target is set, edited or removed. A number makes the item `watching`. `watching` without a number takes `suggested_target`. Removing the target sets the item back to `open`.

The first `doing` / `done` / `watching` stores the **baseline** (the numbers it was found with, plus `at`). Going doing ↔ done and editing a target keep that baseline; each target change is added to the baseline's `targets` [{month, monthly}], so a finished month is always judged by the target it had. Every write is one `savings.update` with one Undo (`core/undo.py`, source `money.savings`).

**Outcomes** (doing / done, measured from rows after `done_at` or the baseline's `at`):

| Type | Confirmed when | Saved |
|---|---|---|
| `bill` | The bill's next charge (≥ 40 % of it: a purchase from the same company is not the bill) is ≤ 97 % of the baseline — a drop below 60 % needs a second lower charge — or a new merchant of the same category is cheaper. | The difference since; `saved_yearly` a year. |
| `cash` | The account's cash is below 25 % of the baseline. | |
| `cushion` | Money set aside from the bank since (investments, own transfers out) is at least half the idle amount (a lower balance alone may be a trip). | |
| `fx` | From ₪500 of foreign purchases since: the markup is ≤ half the baseline's percent. | |
| `fees` | From 35 days: fees run at ≤ half the monthly baseline. | |
| `renewal` | The next renewal is cheaper than last year's. | |
| `subscriptions` | Expected charges of a cancelled line didn't come. | Those charges; the line's yearly cost. |

A provider's types are measured by its `outcomes`. `no_change` covers the opposite: still charged after 30 or 70 days, or the deadline passed; for `renewal` and `fx` also no renewal / no foreign purchase on that card long after (moved to another insurer or card: not measurable here). `waiting` covers the time before.

**Price checks & reference rates.** Both come from the user's connected provider (`providers.price_checks(user)`, `providers.rates(user)`); e.g. `money_il` registers the Bank of Israel's rates and Israel's price checks. Without rates, items that need them (`cash`, `cushion`, `fx`) are left out. Without price checks, cards show `unavailable`.

Routes (`api.py`; keys are URL-encoded, since they hold `:` and Hebrew). Another user's key answers 404, and a user without `money` gets 403 `not_connected`. `tests/fixtures/money_savings_web.json` holds `{savings, item_check, patch}` from a synthetic dataset (written by `WRITE_WEB_FIXTURE=1 bin/test test_money_savings`):

| Route | Answer |
|---|---|
| `GET /api/money/savings` | The overview above. |
| `GET /api/money/savings/{key}` | One item · 404 |
| `PATCH /api/money/savings/{key} {status?, snooze_days?, answers?, target?, subitem?}` | `{item, undo_id}`. `target` is agorot a month or null, `answers` maps a question id to an option's value, `subitem` is `{key, choice: keep \| cancel \| null}`. 400 `invalid {field, message}` for a status of the other group, a target on a way to save, an unknown answer or line, or nothing to change. 404 for an unknown key. |
| `POST /api/money/savings/{key}/check` | 202 `{state: "checking"}` · 400 `no_check` · 400 `needs_answer {question}` · 409 `running` · 429 `too_soon {retry_after}` · 503 `unavailable` |

Elsewhere:

- **Chat:** "Ask Dana" on a savings card opens the `saving` context chat (`core/context_chats.py`, also an on-screen kind): the item's numbers, math, steps and script, its merchant text fenced as written by others.
- **Now:** a way to save due within 14 days, or a bill increase found in the last 7 days (`money_save:<key>`), and a target at 80 % of this month's or last month's result (`money_target:<key>:<YYYY-MM>`) (docs/now.md); this month's move comes first ("Money events" above).
- **Push:** this month's move, once a month, through its default watch ("Money events").
- **Weekly review:** one line in the Money section (`savings.week_line`).
- **Overview insights:** the month in progress gets a `savings` card ("N ways to save ₪a–₪b a year", `link {view: "save"}`: it opens the Save view), which `addon.py` registers with `dashboard.on_insights`.

## Agent tools

`tools.py`, offered for every user with `money` and in realtime voice. The model passes a period name or dates; `periods.resolve` works out the dates, `queries` / `insights` the numbers; results are short text with amounts as `₪1,234.50`, errors as `Error: …` in words. An account is named by its last digits, label, company or kind (`queries.find_account`; several matches are listed back, and so are the user's accounts when none matches).

| Tool | Flags | What |
|---|---|---|
| `money_summary(period, start?, end?, category?, merchant?, account?, flow?, group_by?)` | read, `untrusted_result` | The total, a breakdown (by group by default; by category when the category is a group) and the comparisons: "Spent on Food this month (1–21 Nov 2026): ₪2,140.00 in 3 transactions. By category: Groceries ₪1,320.00, Restaurants & cafés ₪820.00. At this point last month (1–21 Oct 2026): ₪2,430.00. …" |
| `search_transactions(query?, period?, start?, end?, category?, min_amount?, max_amount?, account?, cursor?)` | read, `untrusted_result` (descriptions and transfer memos are written by others) | Up to 30 rows, newest first, each with its id; when more match, the `cursor` of the older ones |
| `money_overview()` | read, `untrusted_result` | Spent, income and the net this month (spent vs the same point last month), what is left until payday (`plan.left_until_payday`), everyday spending vs a typical month, balances, next card bills, the lowest balance in the next 45 days, fixed costs a month, the last good sync, what needs attention, and what stands out this month (`dashboard.month_insights`: "Stands out this month") |
| `recurring_charges(about?)` | read, `untrusted_result` | Subscriptions and standing orders ("₪600.00 every 2 months (₪300.00 a month)") with price changes and next dates, charges that come once a year, regular income; with `about` (a category, group or provider), only those bills a month and a year each (`plan.register`): "what do I pay for insurance?" |
| `money_flow(period="last_month", start?, end?)` | read, `untrusted_result` | Where a period's money went (`plan.flow_chart`): income by source, then fixed, yearly, everyday and one-offs each by group with their share of income, set aside, left over or taken from savings |
| `money_forecast(days=45, purchase?, payments=1, purchase_date?, on="card")` | read, `untrusted_result` | The balance ahead (expected, range, lowest point), the everyday rate it assumes, what it leaves out, the events with each card bill's parts, installment plans; with `purchase` ("can I afford it?"), first `plan.afford` in words: fits / tight / doesn't fit, the lowest balance after it (and without it), what is left until payday before → after |
| `money_over_time(date?, months=12)` | read | Tracked money (bank + investments − card bills not paid yet; not net worth): now and its parts, each month's end, the projection with its range, or the value on one past or future day; numbers only, so not `untrusted_result` |
| `meal_card()` | read, `untrusted_result` (places are named by the businesses) | What is left of the meal card's budget and until when, the pace, what went on the user's own card this cycle, each past cycle (from the budget, on the card, when the card was billed), the places used most, the latest meals |
| `investment_portfolio()` | read, `untrusted_result` | Each investment account's value, today's change, profit, cash and holdings (units, value, profit), and the latest activity; read-only (Dana never trades) |
| `categorize_transaction(transaction_id, category, for_merchant=true)` | `is_write` (runs at once; `rules.set_category` registers the Undo), `untrusted_result` | A group name is refused with its categories |
| `sync_money(account?)` | not `confirm`, `untrusted_result` | `schedule.sync_now(..., trigger="agent")` for each login (or one account's); too soon / needs attention said plainly |
| `saving_opportunities()` | read, `untrusted_result` | The totals, the open ways to save (`[key]`, the saving and its basis or the money at stake, effort, timing, the first step), spending to watch, this month's targets, outcomes of what was acted on, the user's choices |
| `update_saving(key, status?, monthly_target?)` | `is_write` (runs at once with Undo), `untrusted_result` | A status of the item's group, or a monthly target in the user's currency for spending to watch; mistakes are answered `Error: …` in words |

Prompt: the addon's parts (`tools`, `read_examples`, `undoable`, and a `guides` paragraph: money questions go to these tools with a period name, amounts in the user's currency, what "spent" means, ways to save go through `saving_opportunities` / `update_saving` with the tool's numbers) and its `prompt_section` (`kind.accounts_section`: the user's accounts and cards), which the chat system prompt carries with every other addon's section (`registry.prompt_sections`, fixed addon order). Elsewhere: Now's unusual-charge cards (`core/now.py::_money_items`) and savings cards (`_savings_items`), the weekly review's Money section (`core/weekly_review.py::money_week` → `queries.week`, with `savings.week_line`), and the `transaction` chat kind (`core/context_chats.py`, `SCREEN_KINDS`).

Every tool's result but `money_over_time`'s is `untrusted_result`: merchant names and descriptions come from the merchants and the banks, so after one runs the turn's `acts_outside` tools ask first (docs/agent-actions.md). The `transaction` chat's prompt puts the merchant, the description and the memo (cut at 300 characters) inside a `core.text.untrusted` frame (a random nonce per turn); a turn in such a chat, or with a transaction or saving on screen, carries that frame and so runs with `untrusted_content` (`session_runner._untrusted_context`): its `acts_outside` tools ask too.

## Money tab

The web page, the addon's (`web=` in `addon.py`, files in `web/`): `web/money.js` (the controller, registered with `Dana.panel`: state, loading, events, the Transactions view, sheets, the Save view's writes and price-check polling), `web/money-dash.js` (`DanaMoneyDash`: renders the Overview, Spending, Cash flow, Save, Investments and Meal card views and their SVG charts; no network, no state of its own), `web/money-core.js` (the pure part: ₪ formatting, dates, chart geometry, the Overview's and Save's headlines (`headline`, `saveHeadline`), Where it went's bars (`categoryBars`), an insight's action (`insightAction`), a transaction row's line of words (`rowLine`), tile and sentence words, day grouping, filters ↔ query string / hash, the Save view's sections, chips, actions, offer rows and target progress, left until payday, the Flow chart's Sankey geometry, the bills register's and afford's words; tested by `test_web_money.mjs` against `tests/fixtures/money_web.json`, `money_portfolio_web.json`, `money_meals_web.json` and `money_savings_web.json`) and `web/money.css`; the two scripts load before `money.js` (`Dana.panel` `scripts`). The shell lists the page only for a user with `money` on (`GET /api/addons`); a 403 `not_connected` shows the page's own "not connected" state.

The page follows Dana's design language (`../../docs/design.md`, `docs/web-design.md`): a place header ("Money", "Synced 2 h ago" under it, a spinner while a sync runs; Refresh), then one toolbar: the views as a tonal segmented control — Overview · Spending · Cash flow · Save · Investments (only for a user with an investment account) · Meal card (only with a meal card) · Transactions · Accounts (a warm dot when a login needs attention), the phone's names — which scrolls sideways when the names don't fit (never clipped), and the month switcher at its end, always in that place: kept but hidden (its room stays on a wide screen) on Cash flow, Save, Investments, Meal card and Accounts, which are not tied to a month. Every part of a view is a section: its title (18 / 600) over one tonal group, no bordered cards; rows are the shared joined rows; colours are tokens only (groups take the named hues, Cash flow's series the six named hues, Where it went's bars the accent). The layout follows the page's own width (a CSS container: the conversation pane takes room from it), not the window's. Each view loads only its own endpoints (plus `overview`, `sources` and `categories`, which every view uses), and a month switch shows skeletons, never the old month's numbers.

| View / part | What | Endpoints |
|---|---|---|
| Banners | SMS code (input + countdown), a login that needs attention | `code_request` on each source of `GET sources` · `POST code-requests/{id} {code}` |
| **Overview** · the headline | One sentence in place of tiles (`headline`): the month in progress with a salary found, "₪6,441 left until payday" and "About ₪293 a day until 10 Dec. On track." (Tight: your usual pace needs ₪Y / over / "Salary is late" in the warm or error colour); without a payday, "₪12,346 in the bank" and the lowest point of the next 45 days; a past month, "₪10,223 kept in October" / "₪1,200 more out than in" and what came in and went out. "What it's made of" opens the breakdown under it as joined rows (income, fixed and yearly so far, still due before payday item by item, set aside, everyday so far = left; one-offs this cycle shown, not counted; Esc closes) | `overview` (`payday`, `forecast`, `net`) |
| Overview · where it went | One bar per group (largest first, at most six, the rest as "Everything else"; `categoryBars`): the bar's length is the amount, in the accent; the share and the amount beside the name; a row opens Spending focused on that group; under it, everyday spending against its pace and typical | `trends?month=` |
| Overview · insights | The month's insights as rows (the tone only on the icon), each with one action in words (`insightAction`: See it, See spending, Open Cash flow) that opens its transaction, category or view; "N transactions to sort" first, with Sort → the uncategorized filter | `insights?month=` |
| Overview · coming up | The month in progress: the next 45 days' events as joined rows (the kind's icon, the name, the day and kind, the amount at the end; the first six, then "Show N more"), the balance at the end of it and a link to Cash flow's bank balance; a card bill opens into its parts (on it already, installments, recurring, yearly, everyday estimate) and the items on it | `balance?days=` |
| Overview · everyday pace | A chart section: this month's everyday spending, cumulative, against the typical month (median line) and its usual range; today marker, hover crosshair | `pace?month=` |
| **Spending** · Flow | A Sankey (inline SVG): income sources → Income (+ From savings when more went out than came in) → the kinds (or cards and accounts) + Set aside + Left over → their groups (one node per kind and group); income pays each part in turn. Hover / focus: amount and share of income; a group focuses the page (the category filter), a kind or account highlights its money. By kind / By account; period: the page's month, this / last pay cycle (with a payday), this / last year. Under 620 px: no group column, the groups listed under the chart | `flow?period=YYYY-MM\|this_pay_cycle\|last_pay_cycle\|this_year\|last_year&by=kind\|account` |
| Spending · where it went (the explorer) | A breadcrumb (All spending › Food › Groceries › a merchant, each crumb a step back up, a back arrow), **Everyday** / **Everything**; the slice's total against typical; its 12 months stacked by its parts (hover a part to light it and its row; click a coloured part to dive into it in that month, elsewhere on a bar to open the month); the parts as rows with a share bar, typical marked on it, the change from typical and a chevron (a click dives in); the month's biggest charges (every charge at a merchant; a click opens one); See transactions | `explore?month=&mode=&group=&category=&merchant=` (`exploreQuery`, `exploreDrill`, `exploreUp`, `exploreAsMonths` in `money-core.js`) |
| Spending · movers, top merchants, big purchases | The categories furthest from typical (a click drills into one); the month's merchants; the one-offs, each with "Not a one-off" | `trends?month=`, `merchants?period=YYYY-MM`, `PATCH {one_off: false}` |
| Spending · month by month | 12 months: income up; fixed, yearly, everyday and one-offs stacked down; set aside beside; the net line; the totals line; a bar opens its month | `cashflow?n=12&end=` |
| **Cash flow** · what you pay for | Total a month and a year, share of a typical month's income; sections (collapsible: count, ₪/month, ₪/year) of items: merchant, "₪117.30 every 2 months · ≈ ₪58.65 a month" / "₪1,775 a year in 4 payments · renews 3 Mar", next date, account, price change, "varies", ₪ a month and a year; a click searches Transactions for the merchant; "Ways to save: …" opens that item in Save | `bills` |
| Cash flow · can I afford it? | Amount (whole units), payments 1–36, date (today), on the card / from the bank, what it is; the verdict (Fine / Tight / Short with the lowest balance and its date), each payment, how much lower, left until payday before → after; asked again on a change; 409 `no_balance` in words | `afford?amount=<agorot>&payments=&date=&on=&label=` |
| Cash flow · bank balance | History and the forecast with its likely range and lowest point; 3 / 6 / 12 months | `balance?days=90\|180\|365` |
| Cash flow · installments and income | Installment plans with what is left; regular income | `balance.forecast.plans`, `recurring` |
| **Save** | One headline in place of tiles (`saveHeadline`): "₪768–₪888 a year you could save, from 3 ideas" (or "2 things to look at", or "Nothing to save on right now"), then saved so far (≈ a year) and the source (the central bank's rate, named by `rate.bank`, and its date) in one sentence. The items are joined rows in a tonal group per section. **Ways to save** and **Spending to watch**, each in sections: Now (open, due or untimed), Coming up (open, `timing.from` ahead), In progress, Watching (the target's progress on the card), Done (the outcome on the card), **Your choices** (dismissed, accepted, snoozed, each with its date and its way back on the card: Flag again, Unsnooze). Every item stays listed whatever its status; an inactive one says "Dana no longer sees this"; a section collapses to its header and count. A card shows its title, summary and chips (saving a year or money at stake, effort, basis, timing, New). Open (click, Enter; Esc closes; one at a time): the outcome, the target (progress bar, on track, days left, past months, saved; Cut back / Edit target takes whole ₪ prefilled with `suggested_target`), the evidence (a sparkline of the series, its lines, a link to Transactions over all time or the named view), the math, the questions (chips), **Prices** (only on "Check prices" / "Check again": a question it needs first, a spinner while it runs, the offers table — stacked rows on a phone — with each offer's source, the check's date and sources, "prices may have changed", the error or the wait in words), the subscription lines (Keep / Cancel), the steps, "What to say" (a provider's script in its own direction, Copy) and the actions of its status (open: I'm on it · I did it · Snooze a month · Not for me, or Cut back · Worth it; doing: I did it · Not doing it; done: Not done; watching: Edit target · Stop tracking). Each write updates the card in place, offers Undo and refetches. Not tied to the month switcher | `savings` · `savings/{key}` (every 3 s for up to 90 s while a check runs) · `PATCH savings/{key}` · `POST savings/{key}/check` · `POST /api/undo/{id}` |
| **Investments** | Tiles (value, today, profit over what was paid, cash); the value per day over 1 month / 3 months / 1 year with a hover crosshair, money put in or taken out marked on the line and left out of the change ("Up ₪1,200 since 18 Nov 2025, besides ₪20,000 put in"); allocation (the largest holdings, the rest, cash); holdings (units × price, share, profit); the activity. Not tied to the month switcher | `portfolio?days=365&trades=50` |
| **Meal card** | Tiles (left this cycle and until when, the pace: "₪40 a day" / "Lasts to 13 Dec" / "Used up", what went on the user's own card this cycle, meals); each cycle as a bar of its budget part and its own-card part, with its card line linked ("On your card 10 Nov" opens that transaction); places by visits with delivery vs restaurant; the latest meals (cancelled ones struck through). A card line's detail says which cycle it paid for and links here. Not tied to the month switcher | `meals?months=12` |
| **Transactions** | Search, filter chips for category / account / amount / only uncategorized, this month or all time; then a section per purchase day ("Yesterday", "Thu 3 Dec", the day's spending as its meta) of joined rows: the group's icon, the payee in its own direction, one line of words under it (`rowLine`: the category, or what it counts as, or "Uncategorized" in the warm colour; what matters — waiting for the card company, pending, not charged, payment 2/12, the foreign amount, refund, one-off, yearly; a fixed charge says nothing; the account; the time), the amount at the end in tabular figures (sage for money in); cursor paging on scroll | `transactions?…` |
| Detail (a pane beside the list when the page is 960 px wide or more, else a sheet) | Category picker (only this one / always for this merchant, default always), **Counts as** (the flows that fit the amount's sign; not on card bills), **One-off** and **Yearly** (Yes / No / Automatic), each with an Undo toast; note, same merchant, Ask Dana | `transactions/{id}` · `PATCH transactions/{id}` · `POST /api/undo/{id}` · `POST /api/chat/context {kind: "transaction", id}` → `danaOpenSession` |
| Accounts (the last view; `?view=accounts`) | Each login a section (its name, its state as the meta) of joined rows: the sync times and what to do, then its accounts (balance or next bill at the end, Import); under it Sync now (tonal), Update login, Remove (in the error colour); Sync now (429 / 409 in words), update login, remove (optionally with its transactions), add a bank or card (when a provider brings any); **Statement files** (the manual accounts, their balance); an Import button on every bank / card account; then "Add a bank or card" (when a provider brings any) and "Import a statement file" as rows | `sources`, `companies`, `POST/PATCH/DELETE sources`, `POST sources/{id}/sync`, `import/accounts` |
| Import sheet | Into (an account, or a new one: name, kind), the file → its preview (format, count, new, already here, skipped; the first 20 rows); a CSV's **Columns** (each role's column, the header row, the date order, the decimal mark, "money out is positive"), each change previewed again; a CSV whose columns could not be read opens them to choose; Import N new → a toast and a refresh. The welcome (no login, no rows) offers it, first when no provider brings any login | `POST import/preview`, `POST import` (multipart) |

**Live.** `GET changes?since=` every 30 s while the tab is open and on focus / visibility, every 5 s while a sync runs or a code is pending (and for 4 minutes after Sync now, a sent code or a new login); when `changed`, the page refetches and keeps the scroll, the open detail, the filters and anything being typed (the list refetches the rows already loaded, up to 200). The service worker never caches `/api/money/`.

**State in the URL**: `#money/<spending|cashflow|save|investments|meals|transactions>?month=2026-10&view=accounts&q=&category=&account=&min=&max=&all=1` (the Overview has no path part; `replaceState`, only what differs from the default; the filters whatever the view, so a category focused on Spending carries to Transactions; cleared when the tab closes; Cash flow's path is `cashflow` (the view's id is `plan`: an old `#money/plan`, and a link naming either, open it); the Flow's period and split are not kept). Credentials travel only in the POST / PATCH bodies: the login form's secret fields are password inputs, never prefilled, never kept after a successful save, never in the URL, the console or local storage.

Keys: `/` search, `j` / `k` or the arrows move through the list, Enter opens, Esc closes, Ctrl+Enter saves a note; Enter / Space on a Flow node acts like a click; Esc closes the payday breakdown.

## Phone app

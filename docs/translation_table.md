# Translation table

The phrases the rule translator recognises, and what they compile to.

## Keywords

Every keyword has a canonical dotted name, a kind, and the phrases an English
rule may use for it. Longest phrase wins, so "new payee" beats "payee".

| Keyword | Kind | Example phrase |
| --- | --- | --- |
| `txn.amount` | field | `amount` |
| `txn.currency` | field | `currency` |
| `txn.channel` | field | `channel` |
| `txn.merchant_category` | field | `merchant category`, `category` |
| `txn.payee_id` | field | `payee` |
| `txn.card_id` | field | `card` |
| `txn.device_id` | field | `device` |
| `txn.account_id` | field | `account` |
| `txn.type` | field | `event type` |
| `txn.hour` | builtin | `hour`, `txn hour` |
| `txn.dow` | builtin | `day of week` |
| `txn.is_weekend` | builtin | `weekend` |
| `counterparty.is_new` | builtin | `new payee`, `new counterparty` |
| `txn.amount_pct_of_monthly_avg` | builtin | `percentage of monthly average` |
| `history.count_last_n_minutes` | feature | `count in the last N minutes` |
| `history.amount_sum_last_n_minutes` | feature | `sum in the last N minutes` |
| `history.count_last_n_hours` | feature | `count in the last N hours` |
| `account.balance` | feature | `balance`, `available balance` |
| `account.frozen` | feature | `frozen` |
| `account.held_amount` | feature | `held amount` |
| `device.is_new` | feature | `new device` |
| `card.is_new` | feature | `new card` |
| `payee.is_new` | feature | `new payee` |

## Operators

| Phrase | Operator |
| --- | --- |
| `is greater than`, `exceeds`, `above` | `gt` |
| `at least`, `or more` | `gte` |
| `is less than`, `below`, `under` | `lt` |
| `at most`, `or less` | `lte` |
| `equals`, `equal to`, `is` | `eq` |
| `does not equal`, `is not` | `neq` |
| `is in`, `in the list` | `in` |
| `contains any of` | `contains_any` |
| `contains` | `contains` |
| `starts with` | `starts_with` |
| `ends with` | `ends_with` |
| `is missing`, `is not present` | `is_missing` |
| `is present` | `is_present` |

## Literals

| Written as | Value |
| --- | --- |
| `50000` | the integer 50000 |
| `1.5` | the float 1.5 |
| `"atm"` / `'atm'` | the string `atm` |
| `[atm, pos]` | the list `["atm", "pos"]` |
| `true` / `false` | a boolean |
| `null` | `None` |
| `atm` | the string `atm` |

## Sentence shapes

| English | Compiles to |
| --- | --- |
| `if amount is greater than 50000 then HOLD` | one comparison |
| `if amount is greater than 1000 and the payee is new then HOLD` | `AllOf` |
| `if channel is atm or channel is pos then BLOCK` | `AnyOf` |
| `if not amount is greater than 1000 then ALLOW` | `Not` |
| `if channel is in [atm, pos] then BLOCK` | `in` against a list |

## Actions

The text after `then` names the action: `HOLD`, `BLOCK` or `ALLOW`. Any words
after the action become the reason code, so `then HOLD new_payee` produces the
reason code `new_payee`.

## Examples

```text
if amount is greater than 50000 and the payee is new then HOLD large_new_payee
if txn.hour is greater than 23 then BLOCK late_night
if account is frozen then BLOCK frozen_account
if channel is in [atm, pos] then HOLD cash_channel
```

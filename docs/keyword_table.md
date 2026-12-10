# The keyword table

Every value a rule may reference. The table is the contract between the rule
compiler — which shows it to the model — and the feature engine, which
computes the values. A rule that names a keyword outside this table is a
translation failure.

The table lives in code at `app/rules/keywords.py`.

## `event.*` — read off the current event

| Keyword | Meaning |
| --- | --- |
| `event.amount` | The amount of the transaction |
| `event.currency` | The currency |
| `event.rail` | The payment rail |
| `event.geo` | Where the event happened |
| `event.memo` | The free-text memo |
| `event.account_id` | The account |
| `event.device_id` | The device |
| `event.customer_id` | The customer |
| `event.type` | The event type |

These are the event's own fields. They are not repeated in the response's
`facts` map — the response already carries `amount` and `account_id`.

## Facts

| Keyword | Meaning |
| --- | --- |
| `counterparty.is_new` | The payee has never been paid before in this session |
| `device.is_new` | The device has never been seen before |
| `card.is_new` | The card has never been seen before |
| `account.frozen` | The account is frozen |
| `account.balance` | The current balance |
| `customer.avg_monthly_out` | The customer's average monthly outgoing amount |
| `customer.account_age_days` | How old the account is |
| `customer.last_active_days` | Days since the customer was last active |
| `customer.home_geo` | The customer's home geography |
| `customer.segment` | The customer's segment |
| `txn.hour` | The hour of day in Dhaka, 0-23 |
| `txn.dow` | The day of week in Dhaka, Monday is 0 |
| `txn.is_weekend` | True on Friday or Saturday in Dhaka |
| `txn.amount_pct_of_monthly_avg` | The amount as a percentage of the monthly average |

A missing counterparty counts as new: nothing proves it is known.

## `f.*` — computed over the session history

The name carries the window size. `f.out_count_10m` counts outgoing payments
in the last 10 minutes.

| Keyword | Counts | Window |
| --- | --- | --- |
| `f.mins_since_sim_swap` | Minutes since the customer's latest SIM swap | — |
| `f.failed_logins_45m` | Failed logins by the same customer | 45 minutes |
| `f.logins_45m` | Logins by the same customer | 45 minutes |
| `f.out_count_10m` | Outgoing payments by the account | 10 minutes |
| `f.txn_count_10m` | Transactions by the account | 10 minutes |

An outgoing payment is a `TRANSFER`, `MFS_CASH_OUT`, `CARD_PAYMENT`,
`BILL_PAYMENT` or `PAYOUT`.

When a rule names its own window — "in the 45 minutes before this event" —
that window wins over the one baked into the keyword name.

The current event is never counted in its own window: history holds only past
events.

## Operators

| Operator | Reads as |
| --- | --- |
| `eq` | equals, is |
| `neq` | is not, does not equal |
| `gt` | is greater than, more than, exceeds, above |
| `gte` | at least, or more |
| `lt` | is less than, fewer than, under, below |
| `lte` | at most, or less |
| `in` | is one of |
| `contains_any` | contains any of |
| `is_missing` | is missing, is not present |
| `is_present` | is present |

## Phrases the model is taught

The compiler's system instruction gives the model these mappings:

| Phrase | Becomes |
| --- | --- |
| "60 minutes ago or less", "at most 60 minutes" | `lte 60` |
| "60 minutes ago" on its own | `lte 60` |
| "at least N", "N or more" | `gte N` |
| "more than N", "over N", "exceeds N" | `gt N` |
| "fewer than N", "under N" | `lt N` |
| "is new", "never paid before" | `eq true` |
| "is not new" | `eq false` |
| "the rail is NPSB" | `eq "NPSB"` |
| "the rail is one of NPSB, BEFTN" | `in ["NPSB", "BEFTN"]` |
| "and" | `all` |
| "or", "either ... or", "come together" | `any` |
| "not" | `not` |
| "decline", "block" | `DECLINE` |
| "hold" | `HOLD` |
| "approve", "allow" | `APPROVE` |
| "freeze the account" | the `FREEZE_ACCOUNT` action |
| "don't check any further rules" | stop after this rule |
| "keep checking the rest" | keep evaluating later rules |

## Example

> If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer
> to a payee they have never paid before, and on top of both of those either
> the amount is 50000 Taka or more or the account has already sent 1 or more
> outgoing payments in the 10 minutes before this one, then decline it as an
> account takeover, freeze the account, and don't check any further rules.

compiles to:

```text
all(
  f.mins_since_sim_swap lte 60
  and counterparty.is_new eq True
  and any(
    event.amount gte 50000
    or f.out_count_10m gte 1
  )
) -> DECLINE (ACCOUNT_TAKEOVER), actions: FREEZE_ACCOUNT, stop
```

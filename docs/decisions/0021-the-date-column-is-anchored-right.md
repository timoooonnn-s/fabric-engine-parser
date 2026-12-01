# 0021 · A column at the end of a row is read from the right, not past free text

- **Status:** accepted (Claude, 2026-11-30) · **Objection:** none yet
- **Date:** 2026-11-30 · **Proposed by:** Claude, February item F6

Applies 0005 to `show interfaces gigabitEthernet state`. No golden file moves.

## Decision

The DATE column of `show interfaces gigabitEthernet state` is matched by a
pattern of its own, anchored at the **right** end of the row, tried before the
pattern that has no date in it at all. Two year spellings are read (`03/08/26`
and `03/08/2026`). If no date matches and what is left in REASON still contains
something date-shaped - a clock, `d/d/d`, or `yyyy-mm-dd` - the row raises and
is reported as skipped.

## Why

REASON is free text: "who or what changed the state last". DATE follows it.
The row was one regex, with REASON as `(?P<reason>.*?)` and DATE as an
**optional** group behind it, so a date in any shape the group did not spell
exactly fell through it and was absorbed by REASON:

```
reason      = '--            11/22/2026 11:51:53'
changed_at  = None
complete    = True            <- and this is the problem
```

A record that says the port's last state change was never recorded, with no
error and nothing skipped. That is precisely what 0005 exists to prevent, and
free text in front of a column is how it got in: `.*?` will absorb anything
rather than fail, so the column behind it can never be required.

Anchoring the column on the right inverts that. The date is found where the
switch puts it - at the end, before the 9.x FA/Flex UNI token - and REASON is
whatever is left over, which is the only part that is genuinely free.

A clock is the surest sign that something in REASON came from DATE: every value
that column prints carries a time and no REASON ever does - they are words like
`SSH`, `CLI` and `--`.

Two smaller things fixed with it, both the same shape of bug:

* **A year in full is now read rather than refused.** Accepting it costs one
  alternation and is strictly better than skipping the row; the point of the
  check is to catch what cannot be read, not to insist on one spelling.
* **An empty REASON next to an empty DATE** arrived as `'--            --'`.
  Both columns print `--` for nothing, and two nothings are not a reason.

## What it changes in practice

Nothing in the corpus: all 23 port-state captures parse to the same records,
and every golden file is unchanged. The repaired cases are shapes no capture
shows, which is why they went unnoticed - and why they are covered by
reconstructions in `tests/test_parsing.py` that say so (0006) rather than by
fixtures that would look like evidence.

## Where else this applies

Any table whose last columns sit behind a free-text column. `show interfaces
gigabitEthernet name` already cuts by position with `shapes` (0018), which does
not have this problem at all - the columns are found by where they start. This
decision is the row-pattern answer to the same question, for the tables 0003
still reads with a regex. If a third table turns up with free text in front of
a column that matters, the column cut is the better fix.

## Objection

*Anticipated:* "a row thrown away for an unreadable date." The row carries the
port's admin and operational state, which the migration-night checks do read -
so this loses something real. Accepted: the alternative is a record that
asserts the port never changed state, and a check that silently compares
against a wrong timestamp is worse than one that says it cannot. `complete` is
False and the reason quotes the text, so the next release's spelling arrives as
a named line rather than as a quiet wrong answer.

# 0030 · Defaults are modest, because the account has a person's name on it

- **Status:** accepted
- **Date:** 2026-12-07 · **Proposed by:** Kurt · **Objection:** none

## Context

switch-migrator reads four devices at once (`ssh.workers = 4`), which is right
for its job: an operator starts it, watches it, and wants the audit before the
change window closes.

netmapper's job is different. A discovery sweep walks a few hundred devices, and
it will run under the user's **personal** credentials rather than a service
account. Every login lands in the TACACS logs and the SIEM with his name on it,
so a sweep is also a burst of a few hundred authentications attributable to one
person - which is the shape that trips lockout policies and
authentication-spike alerts.

Reading an estate twice as slowly costs minutes. Explaining the spike costs an
afternoon, and being locked out of the fleet costs the change window.

## Decision

The defaults in this layer are modest rather than fast, and the reasoning lives
with them in `settings.py` rather than only here.

1. **`CONSERVATIVE_WORKERS = 2`**, published and documented, and read by
   nothing. Parallelism is the tool's policy ([0028](0028-session-layer.md)), so
   this layer does not run a pool. But the *right number* for this estate is a
   property of the estate and not of any one tool, and every tool was picking
   its own. Two, not four, for the reason above.
2. **`SshSettings.command_pause`**, seconds to wait before each command,
   defaulting to `0.0`. A single session's reads are not what anybody notices,
   so it is off by default; it exists so a tool that wants to spread a sweep
   over an hour instead of a minute can say so, rather than writing its own
   sleep around the runner. Paired with one worker it turns a sweep into a
   trickle.
3. The existing retry defaults stay where switch-migrator had them, and they are
   already the modest end: **one** reconnect attempt, **one** command re-send,
   and a session abandoned after **two** consecutive dead reads. Authentication
   failures are never retried at all, which is the same concern as this record -
   a retried bad credential locks the account out on every box at once.

The pause is applied *before* the command rather than after, so it covers the
first one too: a sweep meant to trickle must not open with a burst and only then
slow down.

## Why the pause is in the session layer and the worker count is not

A pause between commands paces one session, which is this layer's unit of work -
it is the same kind of knob as `read_timeout`. How many sessions exist at once is
a decision about a run, which is the tool's. Publishing a constant the layer
never reads is the compromise: the estate's answer in one place, with no policy
enforced on anybody.

## Consequences

A tool that wants switch-migrator's old behaviour passes `workers=4` as before;
nothing changed for it. A tool that says nothing gets the cautious answer, which
is the right way round for a default that can get somebody locked out.

`test_command_pause_paces_a_sweep` pins the pause, including that the first
command is paced.

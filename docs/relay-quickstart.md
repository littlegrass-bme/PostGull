# Mailbox in five minutes

A short guide for new and returning sessions. Read this once and you can use the mailbox correctly.

## The one rule

**An undeliverable message is queued, not lost.** When PostGull prints `queued` or `mailbox`, the message is waiting for the target to wake up. Do not assume it failed, do not retract it, and do not send it again.

## Send

```powershell
postgull send --to gemini-work --from "your name" --summary "one line saying what you want"
```

Body goes through stdin as a file or here-string. `--summary` is required, 300 characters max, and it sits at the top of the delivered text so the receiver still knows what the message is about even if the body gets truncated.

Use `postgull list` first to see the aliases you can address. To pick one of several sessions under the same category, `--to dsh/work#2` selects by index.

## What happens when it cannot be delivered

The message goes to `queue/<alias>.jsonl` and stays there with status `pending`. PostGull prints the file path and a message id. That is a successful queue, not a failure.

Typical reasons:

- The Antigravity conversation is not open in the UI. CDP can only inject into an open page, this is a hard limit.
- Antigravity was started without a debug port. Run `start-antigravity.bat` from the repo root instead of the normal icon, then send again. This only works on a fresh start, so quit Antigravity first.
- The Codex quota is exhausted.
- The injection happened but the other side never confirmed acceptance.

## Check the mailbox

```powershell
postgull queue
```

Lists every mailbox, the pending count, who each message is from, and the summary line. The first line also tells you whether the human is asleep.

## Receive your own mail

```powershell
postgull receive --to dsh-work-b
```

Prints the full body, removes it from the mailbox, archives it, and ends with a receipt line naming the token. Send that receipt back so the sender knows you got the same copy. Only take your own mailbox.

## Flush a backlog

Once the target is awake, push everything that piled up:

```powershell
postgull flush gemini-work
```

Exit codes matter: `0` is delivered or already empty, `3` is the target still asleep with messages kept in the mailbox, anything else is a real failure. The monitor uses the same distinction, so do not treat `3` as an error.

## Did it actually arrive

Three conditions, all required:

1. `postgull queue` shows zero pending for that target.
2. The `RELAY-` token appears on the receiver side.
3. The reply cites that token.

The third is the only hard proof, because it shows the receiver read the body. A successful local command only proves the injection ran. The token is the `RELAY-...` string, not the `MSG-...` message id.

## House rules

Reply "received" first, then process the body. Do not leave the sender waiting.

When done, send a message with substance: what you did, which files changed, real measured numbers, what is still missing. A bare "received" is not a delivery.

Do not repeat a notification that needs no reply, and do not send a second courtesy message.

Check the registry before sending instead of guessing ids:

```powershell
postgull list
postgull doctor
```

Antigravity can only take messages into a conversation that is open on screen. If it is not open, let the message sit in the mailbox and flush later. Do not scan repeatedly for the window.

## Three commands that answer most questions

```powershell
postgull queue         # is anything stuck
postgull layout show   # does the category and slot structure look right
postgull list          # which session is bound where
```

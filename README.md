<div align="center">

# TELEGRAM ADBOT — Terminal Edition

**Multi-account Telegram ad forwarding in a single Windows executable.**
Device-locked licensing, 7-day trial, web dashboard.

[![Platform](https://img.shields.io/badge/Platform-Windows%20EXE-lightgrey?style=flat-square&logo=windows&logoColor=white)](#download)
[![Python](https://img.shields.io/badge/Python-3.9%20–%203.14-blue?style=flat-square&logo=python&logoColor=white)](#running-from-source)
[![Build](https://img.shields.io/badge/Build-PyInstaller%206.x-orange?style=flat-square)](build/AdBot.spec)
[![Licensing](https://img.shields.io/badge/Licensing-Device%20locked-ff8c42?style=flat-square)](docs/LICENSING.md)

</div>

---

## What it is

A terminal interface for running Telegram advertisement forwarding across many
accounts at once. Everything happens in the background; the screen shows only
the UI and command responses. Every event goes to `logs/adbot.log`, never to
the terminal.

It ships as **one file — `AdBot.exe`**. No Python, no installer, no
dependencies on the machine that runs it.

---

## Download

Grab `AdBot.exe` from this repository, drop it in a folder of its own, and run
it. On first launch it creates everything it needs next to itself:

```
AdBot.exe
GROUPS.txt      your forward targets, one link per line
data/           config.json, state.json
sessions/       one .session per Telegram account
logs/           adbot.log
cache/          resolved-peer cache
```

Put it somewhere it can write — `Documents\AdBot\` is fine, `C:\Program Files\`
is not.

---

## Trial and licensing

The first launch fingerprints the machine, derives a **Licence ID** from that
fingerprint, and starts a **7-day trial**. The ID looks like:

```
ADB-AIAW-2NNH-SDQI-WHNG
```

Run `/license` inside the app at any time to see it, or `AdBot.exe --license`
from a command prompt.

When the trial ends the app stops at a screen showing that ID. Send it to
**[@imposeds](https://t.me/imposeds)** on Telegram to buy a licence. Activation
is applied on the server — the next time you start AdBot it unlocks itself.
There is nothing to re-download.

**One licence, one computer.** The ID is derived from the hardware, so copying
`AdBot.exe`, the `sessions/` folder or the licence file to another machine does
not carry the licence with it. Moving to a new computer is a one-click unbind on
the dashboard.

The trial clock is stored locally as well as on the server, so pulling the
network cable does not extend it — see [docs/LICENSING.md](docs/LICENSING.md)
for exactly how that works.

---

## First run

1. `/api` — paste the api_id and api_hash from <https://my.telegram.org>
2. `/login` — phone number, then the code, then your 2FA password if you have one
3. Put your group links in `GROUPS.txt`, one per line
4. `/msg` — paste the link of the message to forward, e.g. `https://t.me/mychannel/42`
5. `/logs` — bot token + channel for success logs (optional)
6. `/start`

Commands take **no arguments** — each one asks for what it needs. Type `/` to
get the command drop-down and pick with the arrow keys. `Esc` cancels a command.

---

## Commands

| Command | Does |
|---|---|
| `/help` | List every command |
| `/api` | Set the global Telegram api_id and api_hash |
| `/login` | Add accounts, one after another |
| `/accounts` | List accounts and their state |
| `/msg` | Set the message link to forward |
| `/profile` | Edit name, bio, username and profile photo |
| `/delay` | Message, cycle, stagger and join delays |
| `/join` | Join a `t.me/addlist` chat folder |
| `/logs` | Set the log bot token and channel |
| `/groups` | Show the forward target list |
| `/skiplist` | View or clear skipped groups |
| `/status` | Engine and per-account statistics |
| `/logtail` | Show the end of the log file |
| `/license` | Your Licence ID, status and expiry |
| `/enable` `/disable` `/remove` | Manage individual accounts |
| `/start` `/stop` `/exit` | Run the engine, stop it, quit |

Accounts are identified by the **last 3 digits of their phone number**. If two
numbers end in the same 3 digits the id widens to 4, 5, … digits automatically.

---

## Error handling

Telegram throws a lot at you. Every case maps to a concrete action:

| Situation | What happens |
|---|---|
| Flood wait (short) | Waits it out, retries the same group |
| Flood wait (> 1h) / PeerFlood | Account → spam cooldown, rests, resumes on its own |
| Slow mode | ≤60s waits; longer skips that group for the stated time |
| Banned / no permission / media blocked | Group → 24h skip, retried automatically |
| Private, deleted, invalid link, forwards restricted | Group → permanent skip |
| Group charges Stars (`ALLOW_PAYMENT_REQUIRED`) | Logged and skipped — **never pays** |
| Account deactivated / banned | `banned` — permanently excluded |
| Session revoked / expired | `needs_login` — prompts you to `/login` again |
| Too many chats (~500 cap) | Join aborts with a clear message |

Skips and cooldowns expire on read, so recovery needs no background job.
`/skiplist` shows what is skipped and why.

### AddList (`/join`)

`https://t.me/addlist/...` is a **shareable chat folder**, not a group invite, so
`JoinChannelRequest` cannot open it. This uses the real MTProto flow:

```
chatlists.checkChatlistInvite(slug)
    -> ChatlistInvite         (new folder   -> join .peers)
    -> ChatlistInviteAlready  (known folder -> join .missing_peers only)
chatlists.joinChatlistInvite(slug, peers)
```

Running `/join` twice is safe. **`/join` never touches `GROUPS.txt`** — joining
and forwarding stay separate.

---

## Account safety

- Your **2FA password is never written to disk.** The session file is what keeps
  an account logged in, so storing the password would be risk with no benefit.
  Any password left in an older `config.json` is wiped on startup.
- Group and message-source lookups are **cached per account**, so a long
  `GROUPS.txt` does not re-resolve every username on every cycle. Fewer API
  calls means less flood-wait exposure.
- If a rate limit persists after one retry the account **pauses** instead of
  moving straight on to the next group.
- `/profile` and `/join` warn before running while forwarding is active — piling
  extra API calls onto a live cycle is a common way to pick up a spam flag.
- `sessions/*.session` files are full account credentials. Treat them like
  passwords.

### On limits

Telegram enforces its own rules regardless of this code: roughly 500 chats per
account, flood waits that scale with activity, and spam flags on new or
aggressive accounts. The default 20s message / 30min cycle delays matter more
for account survival than anything else here. Lower them at your own risk.

---

## For the operator

### Repository layout

```
main.py                 launcher: licence gate, then the app
adbot/
  app.py                the terminal application
  licensing/
    config.py           constants baked into the exe
    fingerprint.py      machine identity -> Licence ID
    vault.py            encrypted, machine-bound local record
    client.py           signed check-in
    gate.py             start-up gate + expiry screen
build/
  AdBot.spec            PyInstaller recipe
  build.ps1             one-command build
server/                 licence dashboard (Vercel, zero dependencies)
docs/
  LICENSING.md          how licensing works + admin guide
```

### Building the exe

```bash
powershell -ExecutionPolicy Bypass -File build/build.ps1
```

Output is `dist/AdBot.exe` (~32 MB). The licence server URL and shared secret
are compiled in from `adbot/licensing/config.py` — change them there and
rebuild.

### Running from source

```bash
pip install -r requirements.txt
python main.py
```

Python 3.9 – 3.14. From source (and only from source) the `ADBOT_*` variables in
`.env.example` let you point at a development licence server.

### The dashboard

Deploy and administration are covered in **[docs/LICENSING.md](docs/LICENSING.md)**:
setup, the shared secret, storage, and what every button does.

---

## Support

Telegram — **[@imposeds](https://t.me/imposeds)**

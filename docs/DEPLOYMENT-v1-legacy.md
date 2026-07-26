> **Archived.** This documents BurstAds AdBot v1 (subscription plans, crypto payments,
> Telegram bot front end). It is kept for reference only and does not describe the
> current terminal edition. See the root README.md instead.

---

# BurstAds AdBot — Deployment Guide

Get the bot running in under 5 minutes. No coding required.

---

## What You Will Need

Collect these before starting:

| # | What | Where to get it | Required? |
|---|---|---|---|
| 1 | Telegram Bot Token | @BotFather on Telegram | **Yes** |
| 2 | Your Telegram User ID | @userinfobot on Telegram | **Yes** |
| 3 | Telegram API ID & Hash | my.telegram.org | **Yes** |
| 4 | NowPayments API Key & Secret | nowpayments.io | **Yes** |
| 5 | Updates Channel URL | Your Telegram channel | No — leave blank to skip |
| 6 | Support Username | Your contact handle | No — leave blank to skip |

> The database is **SQLite** — it is created automatically next to `AdBot.exe`. No external database needed.

---

## Step 1 — Get Your Bot Token

1. Open Telegram and message **@BotFather**.
2. Send `/newbot`, choose a name and username (must end in `bot`).
3. BotFather replies with a token like `5812345678:AAHdqTcv...`
4. Save that token.

---

## Step 2 — Get Your Telegram User ID

1. Message **@userinfobot** on Telegram.
2. Send `/start` — it replies with your numeric ID, e.g. `8443552068`.
3. Save that number.

---

## Step 3 — Get Telegram API Credentials

1. Go to **[my.telegram.org](https://my.telegram.org)** and log in.
2. Click **API development tools** → fill any app name → **Create application**.
3. Note your **App api_id** (short number) and **App api_hash** (long string).

---

## Step 4 — Get NowPayments Keys

1. Sign up at **[nowpayments.io](https://nowpayments.io)**.
2. Go to **Store Settings → API Keys** → generate and copy your **API Key**.
3. Go to **Store Settings → IPN Settings** → enable IPN and copy the **IPN Secret**.

---

## Step 5 — Configure Your .env File

1. In the same folder as `AdBot.exe`, open **`.env`** in any text editor (Notepad, VS Code, etc.).
2. Fill in your values. The lines you **must** change are marked below:

```env
# ─── Required ─────────────────────────────────────────────────────────────────
BOT_TOKEN=PASTE_YOUR_BOT_TOKEN_HERE
BOT_OWNER_ID=PASTE_YOUR_NUMERIC_USER_ID
BOT_USERNAME=yourbotusername
BOT_NAME=AdBot

API_ID=PASTE_YOUR_API_ID
API_HASH=PASTE_YOUR_API_HASH

NOWPAYMENTS_API_KEY=PASTE_YOUR_NOWPAYMENTS_KEY
NOWPAYMENTS_IPN_SECRET=PASTE_YOUR_NOWPAYMENTS_SECRET

# ─── Optional (leave blank to disable) ────────────────────────────────────────
UPDATE_CHANNEL=https://t.me/yourchannel
SUPPORT_USERNAME=@yoursupport

# ─── Leave these blank — auto-filled on first run ─────────────────────────────
ENCRYPTION_KEY=
```

> **ENCRYPTION_KEY** — leave it blank. AdBot will auto-generate a secure key and write it into `.env` on the very first run.

> **UPDATE_CHANNEL** — if you leave this blank, the "Join Channel" button is disabled and users can access the bot directly.

3. **Save the file.**

---

## Step 6 — Run AdBot.exe

Double-click **`AdBot.exe`** (or right-click → Run as Administrator if needed).

A terminal window opens. On first run you will see:

```
  [BurstAds] ENCRYPTION_KEY auto-generated and saved to .env
  Database initialised successfully.
  Bot initialised.
  Starting bot...
```

The banner also shows your remaining trial time:

```
 Trial Remaining : 2d 23h
 Purchase        : @inactiveboy on Telegram · $500
```

The bot is now live. **Keep the terminal window open** — closing it stops the bot.

---

## Step 7 — Make Your Bot an Admin in Your Channel (if using a channel)

If you set `UPDATE_CHANNEL`, users must join before using the bot:

1. Open your channel in Telegram.
2. Go to **Administrators → Add Administrator**.
3. Search for your bot's username.
4. Grant it at least **Post Messages** permission and save.

---

## Running 24/7 — Windows Service with NSSM

By default the bot stops when the terminal closes. To run it as a background service:

1. Download **[NSSM](https://nssm.cc/download)** and place `nssm.exe` at e.g. `C:\nssm\nssm.exe`.
2. Open a terminal **as Administrator** and run:

```cmd
C:\nssm\nssm.exe install BurstAds "C:\BurstAds\AdBot.exe"
C:\nssm\nssm.exe set BurstAds AppDirectory "C:\BurstAds"
C:\nssm\nssm.exe start BurstAds
```

The bot now starts automatically with Windows and restarts on crash.

To stop: `C:\nssm\nssm.exe stop BurstAds`  
To remove: `C:\nssm\nssm.exe remove BurstAds confirm`

---

## Backing Up Your Data

Everything is in one file: **`adbot.db`** (next to the EXE). Back it up regularly:

```cmd
copy "C:\BurstAds\adbot.db" "C:\Backup\adbot_backup.db"
```

---

## Changing Configuration

To update any setting (e.g. new bot token, new payment keys):

1. Stop the bot.
2. Open **`.env`** and change the value.
3. Run `AdBot.exe` again.

Your database and all user data are preserved.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| "Missing Configuration File" on launch | `.env` is not in the same folder as `AdBot.exe` — move it there |
| "BOT_TOKEN is missing" | Open `.env` and fill in `BOT_TOKEN=` |
| Bot doesn't respond to commands | Check that `BOT_TOKEN` and `BOT_OWNER_ID` are correctly set |
| "Join Channel" prompt never clears | Leave `UPDATE_CHANNEL=` blank, or make sure the bot is admin in the channel |
| Nothing happens on double-click | Right-click `AdBot.exe` → Run as Administrator |
| Payments not working | Verify `NOWPAYMENTS_API_KEY` and `NOWPAYMENTS_IPN_SECRET` are correct |

---

## Questions & Support

Contact **[@inactiveboy](https://t.me/inactiveboy)** on Telegram.

> **Archived.** This documents BurstAds AdBot v1 (subscription plans, crypto payments,
> Telegram bot front end). It is kept for reference only and does not describe the
> current terminal edition. See the root README.md instead.

---

The most advanced Telegram advertising bot — multi-account delivery, auto-scheduler, subscription plans, crypto payments & full admin panel. TG AdBot | Telegram Ads | TG Forwarder | Telegram Auto Forwarder | TGAds


# BurstAds AdBot

<div align="center">

**High-throughput Telegram advertising infrastructure with multi-account delivery, intelligent scheduling, and full subscription management.**

[![Python](https://img.shields.io/badge/Python-3.10%20%E2%80%93%203.13-blue?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%20EXE-lightgrey?style=flat-square&logo=windows&logoColor=white)](https://github.com)
[![Database](https://img.shields.io/badge/Database-SQLite-003B57?style=flat-square&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![License](https://img.shields.io/badge/License-Commercial-red?style=flat-square)](./LICENSE)
[![Status](https://img.shields.io/badge/Status-Production%20Ready-brightgreen?style=flat-square)](https://github.com)
[![Build](https://img.shields.io/badge/Build-PyInstaller%206.x-orange?style=flat-square)](https://pyinstaller.org)

</div>

---

## Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Architecture](#architecture)
- [UML Diagrams](#uml-diagrams)
- [Tech Stack](#tech-stack)
- [Installation & Setup](#installation--setup)
- [Usage](#usage)
- [Pricing & Plans](#pricing--plans)
- [Database Design](#database-design)
- [Folder Structure](#folder-structure)
- [Security Considerations](#security-considerations)
- [Performance & Scalability](#performance--scalability)
- [Deployment](#deployment)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)
- [Credits](#credits)

---

## Overview

BurstAds AdBot is a production-grade Telegram advertising automation platform built on the Telegram Bot API and the Telethon userbot framework. It enables operators to run a fully managed advertising delivery service where clients purchase subscription plans and have their promotional content automatically forwarded to thousands of Telegram groups across multiple topic categories.

**The problem it solves:** Running Telegram advertising campaigns at scale requires managing dozens of accounts, rotating them intelligently to avoid rate limits, scheduling messages across large group lists, and handling all of this without manual intervention. BurstAds automates the entire pipeline — from client onboarding and payment processing through to delivery logging and account health monitoring.

**The core idea:** Each client subscription is backed by a pool of Telethon-powered userbot accounts assigned by the operator. The scheduler engine runs isolated async tasks per subscription, cycling through configured forwarding services on user-defined intervals. Account health is continuously monitored via SpamBot checks, and degraded accounts are automatically replaced.

The entire system is distributed as a single self-contained Windows executable (`AdBot.exe`) with a first-run interactive setup wizard. No pre-existing Python installation is required on the target machine.

---

## Features

### Subscription & Plan Management

| Feature | Description |
|---|---|
| Tiered subscription plans | Five configurable plans (Basic, Pro, VIP, Master, Apex) with independent account limits, forwarding service caps, and cycle timing defaults |
| Flexible billing durations | Weekly and monthly billing options per plan |
| Subscription lifecycle | Full activate / pause / resume / cancel flow with grace-period handling |
| Plan editor (admin) | Operators can edit plan prices, limits, and descriptions live via the admin panel |
| Free access grants | Operators can grant free-tier access to specific users |

### Payment Processing

| Feature | Description |
|---|---|
| Crypto payments | Native NowPayments integration supporting all major cryptocurrencies with real-time IPN webhook confirmation |
| Manual proof submission | Users submit payment screenshots; admin approves or rejects via inline buttons |
| Wallet system | Internal balance wallet per user; supports top-up via crypto or manual transfer |
| Referral system | Users generate referral codes; referred signups credit the referrer's wallet balance; balance transfers to main wallet |
| Multi-currency crypto top-up | Wallet top-up via the same NowPayments gateway |

### Forwarding Engine (Userbot Layer)

| Feature | Description |
|---|---|
| Multi-account rotation | Each subscription is assigned one or more Telethon userbot accounts; the forwarder rotates through them per cycle |
| Topic-based delivery | Groups are categorised by topic (Telegram, Discord, Instagram, TikTok, Twitter, YouTube, Facebook, Exchange, WhatsApp, OnlyFans); clients select which topics to target |
| Forward or paste mode | Each service can be configured in `forward` mode (native Telegram forward) or `paste` mode (clean re-send without attribution) |
| Configurable delays | Clients can tune cycle delay (minutes between full sweeps) and per-message delay (seconds between individual sends) |
| Custom group lists | Clients can create private group lists for the Others category with curated links supplementing the platform defaults |
| Forwarding logs | Per-subscription delivery logs accessible in-bot, showing success/failure status per group and account |

### Account Management

| Feature | Description |
|---|---|
| Session-based auth | Accounts are stored as encrypted Fernet session strings; no plain-text credentials at rest |
| SpamBot health checks | Account health is verified by messaging `@SpamBot`; rate-limited, banned, frozen, or permanently limited accounts are flagged |
| Auto-replacement | Degraded accounts are automatically swapped out of active subscription pools; admin is notified |
| Account profile updater | Operator can remotely update account names, usernames, bios, and profile pictures via Telethon |
| Auto-reply | Each account can be configured with a custom auto-reply message sent to anyone who DMs it |
| Re-login flow | Admin can trigger session re-authentication for any account directly from the admin panel |

### Admin Panel

| Feature | Description |
|---|---|
| User management | Ban / unban users, grant free access, revoke access, search by ID or username |
| Account management | Add, list, view stats, delete, and re-login userbot accounts with paginated views |
| Payment management | View all pending payments; approve or reject with a single inline button |
| Subscription monitoring | View all active subscriptions; force-stop any service |
| Broadcast messaging | Send messages to all users, active subscribers only, or specific users |
| System controls | Restart the scheduler, refresh group lists, view system stats |
| Payment addresses | Configure and manage crypto deposit wallet addresses per currency |
| Compensation | Credit wallet balances to individual users or bulk-compensate all active subscribers |

### Scheduling & Reminders

| Feature | Description |
|---|---|
| Isolated async jobs | Each subscription runs its forwarding cycle in a dedicated APScheduler async job |
| Job persistence | Scheduler state is restored from the database on restart; no lost jobs after reboot |
| Expiry reminders | Automated reminders at 7 days, 3 days, 24 hours, and 1 hour before expiry |
| Graceful shutdown | All pending tasks are cancelled cleanly on SIGINT/SIGTERM |

### Distribution & Licensing

| Feature | Description |
|---|---|
| Single EXE distribution | The platform compiles to a single `AdBot.exe` via PyInstaller; no Python required on the target machine |
| First-run setup wizard | Interactive terminal wizard collects all credentials on first launch and initialises the database automatically |
| Configurable trial period | Operators bake a custom trial duration (days, hours, minutes, seconds) into the EXE at build time |
| Trial enforcement | After the trial window expires, the bot disconnects and notifies the owner via Telegram |

---

## Architecture

### High-Level Architecture

```mermaid
flowchart TD
    subgraph Client["Client Layer"]
        U[Telegram Users]
        A[Bot Admin / Operator]
    end

    subgraph BotLayer["Bot Layer  (python-telegram-bot)"]
        B[BurstAds Bot Process]
        H[Handler Registry]
        MW[Channel Membership Middleware]
    end

    subgraph DataLayer["Data Layer"]
        DB[(SQLite adbot.db)]
        ENC[Fernet Encryption]
    end

    subgraph SchedulerLayer["Scheduler Layer  (APScheduler)"]
        JE[Async Job Engine]
        RE[Reminder Engine]
    end

    subgraph UserbotLayer["Userbot Layer  (Telethon)"]
        CM[Client Manager]
        FW[Forwarding Engine]
        GM[Group Manager]
        AR[Auto-Reply Listeners]
        SC[SpamBot Health Checker]
    end

    subgraph External["External Services"]
        TG[Telegram MTProto API]
        NP[NowPayments Gateway]
    end

    U -->|commands / callbacks| B
    A -->|admin commands| B
    B --> H --> MW
    H --> DB
    H --> JE
    H --> NP
    JE -->|trigger cycle| FW
    JE --> RE
    FW --> CM
    CM --> ENC
    CM --> TG
    FW --> GM
    FW --> SC
    FW --> DB
    AR --> TG
    NP -->|IPN webhook| B
    DB -.->|encrypted sessions| ENC
```

### Component Diagram

```mermaid
flowchart LR
    subgraph Handlers["bot/handlers/"]
        S[start.py]
        SV[services.py]
        CF[configure.py]
        W[wallet.py]
        AD[admin.py]
        CG[custom_groups.py]
        MH[message_handler.py]
    end

    subgraph DB["database/"]
        CN[connection.py]
        MD[models.py]
        CR[crud.py]
    end

    subgraph Sched["scheduler/"]
        JB[jobs.py]
        RM[reminders.py]
    end

    subgraph UB["userbot/"]
        CLI[client_manager.py]
        FWD[forwarder.py]
        GRP[group_manager.py]
        ARP[auto_reply.py]
        SPC[spambot_checker.py]
    end

    Handlers --> DB
    Handlers --> Sched
    Handlers --> UB
    Sched --> UB
    UB --> DB
```

### Data Flow Diagram

```mermaid
flowchart TD
    subgraph Input
        CMD[User Command]
        IPN[NowPayments IPN]
        CRON[Scheduler Tick]
    end

    subgraph Processing
        AUTH{Membership Check}
        PAYV{Payment Verified?}
        JOBR[Job Runner]
        CYCLE[Forwarding Cycle]
        HEALTH[Account Health Check]
    end

    subgraph Storage
        DB[(SQLite adbot.db)]
        LOG[Log Files]
    end

    subgraph Output
        BOT[Bot Response to User]
        TG[Telegram Group Delivery]
        NOTIFY[Admin Notification]
    end

    CMD --> AUTH
    AUTH -- joined --> DB
    AUTH -- not joined --> BOT
    DB --> BOT
    IPN --> PAYV
    PAYV -- confirmed --> DB
    PAYV -- confirmed --> BOT
    CRON --> JOBR
    JOBR --> DB
    JOBR --> CYCLE
    CYCLE --> HEALTH
    HEALTH -- healthy --> TG
    HEALTH -- degraded --> DB
    HEALTH -- degraded --> NOTIFY
    TG --> LOG
    DB --> LOG
```

---

## UML Diagrams

### Sequence Diagram — User Subscription & Activation

```mermaid
sequenceDiagram
    actor U as User
    participant B as BurstAds Bot
    participant DB as SQLite
    participant NP as NowPayments
    participant UB as Userbot Engine

    U->>B: /start
    B->>DB: get_or_create_user(user_id)
    DB-->>B: User record
    B->>U: Terms of Service prompt
    U->>B: Accept TOS
    B->>DB: tos_accepted = true
    B->>U: Join channel prompt
    U->>B: Channel joined
    B->>U: Main Menu

    U->>B: Services > Purchase Plan
    B->>DB: get_all_plans()
    DB-->>B: Plan list
    B->>U: Plan selection
    U->>B: Select VIP, Monthly
    B->>U: Payment method selection
    U->>B: Crypto payment
    B->>NP: create_payment(amount, currency)
    NP-->>B: payment_url, invoice_id
    B->>DB: create_pending_payment(invoice_id)
    B->>U: Payment link

    NP->>B: IPN webhook (confirmed)
    B->>DB: update payment status
    B->>DB: create_subscription(user_id, plan_id)
    B->>U: Subscription activated

    U->>B: Configure > Activate Service
    B->>DB: get_available_account()
    DB-->>B: Account + session string
    B->>DB: assign account to subscription
    B->>UB: schedule_forwarding_job(sub_id)
    UB-->>B: Job registered
    B->>U: Service active

    loop Every cycle interval
        UB->>DB: get_forwarding_services(sub_id)
        UB->>DB: get_assigned_accounts(sub_id)
        UB->>UB: forward messages to groups
        UB->>DB: insert forwarding_logs
    end
```

### Sequence Diagram — Account Health Check & Replacement

```mermaid
sequenceDiagram
    participant FW as Forwarder
    participant SC as SpamBot Checker
    participant TG as Telegram API
    participant DB as SQLite
    participant NT as Notifications

    FW->>SC: check_account_health(account_id)
    SC->>TG: send message to @SpamBot
    TG-->>SC: SpamBot response

    alt Account is healthy
        SC-->>FW: status = healthy
        FW->>TG: forward messages normally
    else Account is rate-limited
        SC-->>FW: status = limited
        FW->>DB: mark account temporarily unavailable
        FW->>DB: get_replacement_account()
        DB-->>FW: replacement account
        FW->>NT: notify_admin(account replaced)
    else Account is banned or frozen
        SC-->>FW: status = banned
        FW->>DB: mark account permanently unavailable
        FW->>DB: get_replacement_account()
        DB-->>FW: replacement account
        FW->>NT: notify_admin(account banned)
        FW->>NT: notify_user(account replaced)
    end
```

### Class Diagram

```mermaid
classDiagram
    class User {
        +BigInteger id
        +String username
        +Boolean is_banned
        +Boolean is_free_access
        +Numeric wallet_balance
        +Numeric referral_balance
        +String referral_code
        +Boolean tos_accepted
    }

    class Plan {
        +Integer id
        +String name
        +Numeric price_usd
        +Integer duration_days
        +Integer max_accounts
        +Integer max_forwarding_services
        +Integer default_cycle_minutes
        +Integer max_custom_groups
        +Boolean is_active
    }

    class Subscription {
        +String id
        +Boolean is_active
        +Boolean is_paused
        +DateTime expires_at
        +Integer cycle_delay_minutes
        +Integer message_delay_seconds
        +String duration_type
        +Boolean auto_reply_enabled
        +Text auto_reply_text
    }

    class Account {
        +Integer id
        +String phone_number
        +Text session_string
        +Boolean is_available
        +String current_username
    }

    class ForwardingService {
        +Integer id
        +String message_link
        +String topic
        +String send_type
        +Boolean is_active
    }

    class PendingPayment {
        +Integer id
        +Numeric amount_usd
        +String status
        +String payment_type
        +String crypto_invoice_id
    }

    class CustomGroupList {
        +Integer id
        +String name
    }

    class CustomGroupEntry {
        +Integer id
        +String group_link
    }

    User "1" --> "*" Subscription : has
    Plan "1" --> "*" Subscription : defines
    Subscription "*" --> "*" Account : uses
    Subscription "1" --> "*" ForwardingService : contains
    User "1" --> "*" PendingPayment : submits
    User "1" --> "*" CustomGroupList : owns
    CustomGroupList "1" --> "*" CustomGroupEntry : contains
    User "1" --> "0..1" User : referred_by
```

### State Diagram — Subscription Lifecycle

```mermaid
stateDiagram-v2
    [*] --> PendingPayment : User selects plan
    PendingPayment --> Inactive : Payment confirmed
    PendingPayment --> [*] : Payment rejected

    Inactive --> Active : User activates
    Active --> Paused : User pauses
    Paused --> Active : User resumes

    Active --> Expired : expires_at reached
    Paused --> Expired : expires_at reached
    Inactive --> Expired : expires_at reached

    Expired --> PendingPayment : User renews
    Active --> Cancelled : User cancels
    Cancelled --> [*]
    Expired --> [*]
```

### State Diagram — Account Health

```mermaid
stateDiagram-v2
    [*] --> Available : Admin adds account
    Available --> InUse : Assigned to subscription
    InUse --> Available : Subscription ends

    InUse --> RateLimited : SpamBot: rate limit
    RateLimited --> InUse : Cooldown elapsed

    InUse --> Banned : SpamBot: permanent ban
    Available --> Banned : Proactive check failed
    Banned --> [*] : Admin removes account
```

---

## Tech Stack

### Backend

| Technology | Version | Purpose |
|---|---|---|
| Python | 3.10 – 3.13 | Core runtime; async-first with `asyncio` throughout |
| python-telegram-bot | 21.6 | Bot API client; command routing, callback queries, inline keyboards, file uploads |
| Telethon | 1.36.0 | MTProto userbot client; drives the actual message forwarding via real Telegram accounts |
| aiohttp | 3.10.5 | Async HTTP client for NowPayments API calls |
| APScheduler | 3.10.4 | Async job scheduler; per-subscription forwarding cycles and expiry reminders |
| cryptography | 43.0.1 | Fernet symmetric encryption for session string storage |
| Pillow | 10.4.0 | Image processing for profile picture handling |

### Database

| Technology | Purpose |
|---|---|
| SQLite | Local embedded relational database; zero-config, stored as a single file (`adbot.db`) next to the EXE |
| SQLAlchemy 2.0 | Async ORM and query engine; declarative models with type-mapped columns |
| aiosqlite | Async SQLite driver; non-blocking DB access on the asyncio event loop |

### Infrastructure

| Technology | Purpose |
|---|---|
| PyInstaller 6.x | Compiles the entire Python runtime and dependencies into a single portable EXE |
| python-dotenv | Loads `.env` configuration at runtime |

---

## Installation & Setup

### Prerequisites

- Windows 10 or later (for the EXE distribution)
- A Telegram bot token from [@BotFather](https://t.me/BotFather)
- Telegram API credentials from [my.telegram.org](https://my.telegram.org/apps)
- A [NowPayments](https://nowpayments.io) account with API key and IPN secret
- No external database required — SQLite is embedded and created automatically

---

### Option A — Run the Pre-built EXE (Recommended)

**1.** Download `AdBot.exe` from the [Releases](../../releases) page.

**2.** Place it in a dedicated folder, for example `C:\BurstAds\`.

**3.** Run it:

```cmd
AdBot.exe
```

**4.** On first launch, the interactive setup wizard starts automatically:

```
══════════════════════════════════════════════════════════════
              BurstAds AdBot — First-Run Setup
══════════════════════════════════════════════════════════════

── Telegram Bot Settings ──
  Bot Token                 [required]:
  Your Telegram User ID     [required]:

── Telegram API ──
  API ID                    [required]:
  API Hash                  [required]:

── NowPayments ──
  NowPayments API Key       [required]:
  NowPayments IPN Secret    [required]:

── Optional Settings (press Enter to skip) ──
  Updates Channel URL       [optional — press Enter to skip]:
  Support Username          [optional — press Enter to skip]:
```

**5.** The wizard saves `.env`, initialises all database tables, seeds default plans, and starts the bot.

---

### Option B — Run from Source

Requires Python 3.10 – 3.13.

```bash
git clone https://github.com/inactiveboy/burstads-adbot.git
cd burstads-adbot
python main.py
```

Missing packages are installed automatically on first run, then the setup wizard launches.

---

### Option C — Build the EXE Yourself

```bash
# Default 3-day trial
python build.py

# Custom trial durations
python build.py 3d
python build.py 12h
python build.py 30m
python build.py 3d 12h 30m
python build.py 1d 6h 45m 20s

# Windows batch file (passes all args through)
build.bat 3d 12h
```

Accepted units: `d` / `day` / `days` — `h` / `hr` / `hour` / `hours` — `m` / `min` / `minute` / `minutes` — `s` / `sec` / `second` / `seconds`

Output: `dist\AdBot.exe`

---

### Environment Variables Reference

The setup wizard generates `.env` automatically. For manual configuration:

```env
# Telegram Bot
BOT_TOKEN=your_bot_token_here
BOT_OWNER_ID=123456789

# Development (set false in production)
DEV_MODE=false
DEV_USER_ID=123456789

# Telegram API — from my.telegram.org
API_ID=12345678
API_HASH=your_api_hash_here

# Database — SQLite (stored next to the EXE as adbot.db)
# No DATABASE_URL needed — path is auto-resolved at runtime

# Encryption key — auto-generated by wizard
ENCRYPTION_KEY=your_fernet_key_here

# Forwarding defaults
DEFAULT_CYCLE_DELAY_MINUTES=120
DEFAULT_MESSAGE_DELAY_SECONDS=5

# Channel and support (optional — leave blank to disable)
UPDATE_CHANNEL=https://t.me/yourchannel
SUPPORT_USERNAME=@yoursupport

# Banner image file IDs (populated after first upload via /admin)
BANNER_MAIN=
BANNER_SERVICES=
BANNER_PURCHASE=
BANNER_CONFIGURE=
BANNER_REMINDER=
BANNER_UPDATES=

# NowPayments
NOWPAYMENTS_API_KEY=your_api_key
NOWPAYMENTS_IPN_SECRET=your_ipn_secret
```

---

## Usage

### Starting the Bot

```cmd
AdBot.exe
```

The terminal displays the startup banner and live log output. Keep this terminal open — closing it stops the bot.

---

### Complete Command Flow Structure

<details>
<summary>User Flow — Onboarding</summary>

```
/start
  └── Terms of Service prompt
        └── [I Agree]
              └── Join updates channel prompt
                    └── [I've Joined]
                          └── Main Menu
                                ├── Services
                                ├── Wallet
                                ├── Referrals
                                └── Support
```

</details>

<details>
<summary>User Flow — Purchasing a Service</summary>

```
Main Menu
  └── [Services]
        ├── [Purchase New Service]
        │     └── Plan selection (Basic / Pro / VIP / Master / Apex)
        │           └── Plan detail view
        │                 └── [Buy Plan]
        │                       └── Duration selection (Weekly / Monthly)
        │                             └── Payment method selection
        │                                   ├── [Pay via Wallet]
        │                                   │     └── Deduct balance → subscription created
        │                                   ├── [Pay Manually]
        │                                   │     └── Submit screenshot → await admin approval
        │                                   └── [Pay with Crypto]
        │                                         └── Currency selection
        │                                               └── NowPayments invoice generated
        │                                                     └── IPN webhook → subscription created
        └── [My Services]
              └── List of active / paused / inactive subscriptions
                    └── [Configure]  →  see Configure flow below
```

</details>

<details>
<summary>User Flow — Configuring a Subscription</summary>

```
Configure (subscription_id)
  ├── [Activate Service]        → assigns account, starts scheduler job
  ├── [Pause Service]           → suspends forwarding job
  ├── [Resume Service]          → resumes forwarding job
  ├── [Cancel Service]          → confirmation prompt → subscription cancelled
  ├── [Manage Services]
  │     ├── [Add Service]       → select topic → enter message link → service created
  │     └── [Remove Service]    → select service → confirmation → removed
  ├── [Send Type]               → toggle Forward / Copy per service
  ├── [Bot Profile]
  │     ├── [Bot Name]          → enter new name → applied via Telethon
  │     ├── [Bot Username]      → enter username → applied
  │     ├── [Bot Bio]           → enter bio text → applied
  │     ├── [Profile Pic]       → upload image → applied
  │     ├── [Auto Reply Text]   → enter text → saved to subscription
  │     └── [Copy My Profile]   → copies your Telegram profile to the assigned account
  ├── [Delays]
  │     ├── [Cycle Delay]       → enter minutes between full sweeps → saved
  │     └── [Message Delay]     → enter seconds between individual sends → saved
  ├── [Groups]
  │     ├── Topic groups view   → read-only list of groups per topic
  │     └── [Others]            → see Custom Group Lists flow below
  ├── [View Logs]               → last forwarding results for this subscription
  ├── [Log Bot]                 → configure a separate bot to receive live delivery logs
  └── [Update Service]          → select service → change message link
```

</details>

<details>
<summary>User Flow — Wallet & Referrals</summary>

```
Main Menu
  ├── [Wallet]
  │     ├── Balance display
  │     ├── [Top-Up Wallet]
  │     │     ├── [Manual Top-Up]
  │     │     │     └── Enter amount → submit screenshot → await admin approval
  │     │     └── [Crypto Top-Up]
  │     │           └── Select currency → NowPayments invoice → IPN confirms → balance credited
  │     └── [Transaction History]
  └── [Referrals]
        ├── Referral link display
        ├── [Referral History]       → list of referred users and credited amounts
        └── [Transfer to Wallet]     → move referral balance into main wallet
```

</details>

<details>
<summary>User Flow — Custom Group Lists</summary>

```
Configure → Groups → Others (Custom Lists)
  ├── [Create List]             → enter list name → list created
  ├── [List Detail]
  │     ├── [Add Links]         → paste group links one per line → saved
  │     ├── [Join Groups]       → assigned account joins all groups in list
  │     └── [Remove List]       → confirmation → list deleted
  └── Custom lists are used when a forwarding service topic is set to "Others"
```

</details>

<details>
<summary>Admin Flow — /admin Panel</summary>

```
/admin
  └── Admin Panel
        ├── [Users]
        │     ├── [List Users]            → paginated list with status indicators
        │     ├── [User Detail]
        │     │     ├── [Ban]             → enter reason → user banned
        │     │     ├── [Unban]
        │     │     ├── [Grant Free]      → enables free access tier
        │     │     └── [Revoke Access]   → cancels all active subscriptions
        │     ├── [Search User]           → by Telegram ID or username
        │     └── [Broadcast]
        │           ├── [All Users]
        │           ├── [Active Subs Only]
        │           └── [Specific User]   → enter user ID → compose message
        ├── [Accounts]
        │     ├── [Add Account]           → enter phone number + session string → encrypted + saved
        │     ├── [List Accounts]         → paginated; status and username shown
        │     ├── [Account Detail]        → stats, health status, assigned subscriptions
        │     ├── [Re-Login]              → re-authenticate a session
        │     └── [Delete Account]        → removes from account pool
        ├── [Payments]
        │     ├── Pending payment list
        │     ├── [Approve]               → credits wallet or activates subscription + notifies user
        │     └── [Reject]               → notifies user with rejection
        ├── [Plans]
        │     └── [Edit Plan]             → modify price, limits, description inline
        ├── [Subscriptions]
        │     └── [Stop Service]          → force-stop any active subscription job
        ├── [Groups]
        │     ├── [Add Topic]             → add a new topic category
        │     ├── [Topic Detail]          → view, add, or remove links for a topic
        │     └── [Join Groups]           → trigger account to join all topic groups
        ├── [Compensate]
        │     ├── [All Active Subs]       → credit all active subscribers
        │     └── [Specific User]         → enter user ID and amount
        ├── [Pay Addresses]              → set crypto wallet addresses per currency
        └── [System]
              ├── [Stats]                 → users, subs, accounts, revenue summary
              ├── [Restart Scheduler]     → rebuild all active jobs from database
              └── [Refresh Groups]        → reload group link files from disk
```

</details>

---

## Pricing & Plans

### Service Subscription Plans

End-users purchase these plans to access the advertising forwarding service.

| Plan | Monthly | Weekly | Accounts | Services | Cycle Interval | Custom Group Slots |
|---|---|---|---|---|---|---|
| Basic | $30 | $10 | 1 | 1 | 120 min | 20 |
| Pro | $55 | $18 | 2 | 2 | 90 min | 50 |
| VIP | $80 | $25 | 3 | 4 | 60 min | 100 |
| Master | $120 | $38 | 5 | 6 | 45 min | 200 |
| Apex | $180 | $55 | 10 | 10 | 30 min | Unlimited |

All plans include: multi-topic targeting, forward/paste mode, configurable delays, auto-reply, delivery logging, and expiry reminders.

---

### Source Code License

For developers and operators who want to run their own independent instance.

| License | Price | Includes |
|---|---|---|
| Full Source Code | **$500 flat** | Complete source, build toolchain, setup wizard, database schema, lifetime support on request |

Contact **[@inactiveboy](https://t.me/inactiveboy)** on Telegram to purchase.

---

### Managed Hosting

For operators who want a fully deployed instance without managing infrastructure.

| Tier | Price | Includes |
|---|---|---|
| Trial | $30 / week | Bot deployment, Supabase setup, 1-week uptime |
| Standard | $80 / month | Deployment, database, monitoring, auto-restarts |
| Premium | $150 / month | All Standard features plus priority support, custom branding, 99.9% uptime SLA |
| Enterprise | Custom | Dedicated infrastructure, white-label, SLA contract |

---

## Database Design

### Schema Overview

Twelve tables managed via SQLAlchemy async ORM. All migrations are applied automatically at startup using `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`.

| Table | Purpose |
|---|---|
| `users` | Core user registry with wallet, referral, and access control fields |
| `plans` | Subscription plan definitions editable by the operator |
| `subscriptions` | Active, paused, and expired subscription records |
| `accounts` | Userbot account pool with encrypted session strings |
| `subscription_accounts` | Many-to-many join between subscriptions and accounts |
| `forwarding_services` | Individual source message links assigned to a subscription |
| `forwarding_logs` | Per-group delivery records for every forwarding attempt |
| `pending_payments` | Manual and crypto payment submissions awaiting confirmation |
| `joined_groups` | Tracks which groups each account has joined per topic |
| `custom_group_lists` | User-defined group list definitions |
| `custom_group_entries` | Individual group links within a custom list |
| `bot_settings` | Key-value store for operator-configurable runtime settings |

### ER Diagram

```mermaid
erDiagram
    users {
        bigint id PK
        varchar username
        varchar full_name
        timestamp joined_at
        boolean is_banned
        text ban_reason
        boolean is_free_access
        numeric wallet_balance
        numeric referral_balance
        bigint referred_by FK
        varchar referral_code
        boolean tos_accepted
    }

    plans {
        int id PK
        varchar name
        numeric price_usd
        int duration_days
        int max_accounts
        int max_forwarding_services
        int default_cycle_minutes
        int max_custom_groups
        int free_replacements
        boolean is_active
        text description
    }

    subscriptions {
        varchar id PK
        bigint user_id FK
        int plan_id FK
        timestamp created_at
        timestamp expires_at
        boolean is_active
        boolean is_paused
        int cycle_delay_minutes
        int message_delay_seconds
        varchar duration_type
        boolean auto_reply_enabled
        text auto_reply_text
    }

    accounts {
        int id PK
        varchar phone_number
        text session_string
        boolean is_available
        varchar current_username
        int api_id
        varchar api_hash
    }

    subscription_accounts {
        int id PK
        varchar subscription_id FK
        int account_id FK
    }

    forwarding_services {
        int id PK
        varchar subscription_id FK
        varchar message_link
        varchar topic
        varchar send_type
        boolean is_active
    }

    forwarding_logs {
        int id PK
        varchar subscription_id FK
        int account_id FK
        int service_id FK
        varchar group_link
        varchar status
        timestamp created_at
    }

    pending_payments {
        int id PK
        bigint user_id FK
        numeric amount_usd
        varchar status
        varchar payment_type
        varchar proof_file_id
        varchar crypto_invoice_id
        varchar plan_name
        varchar duration_type
    }

    joined_groups {
        int id PK
        int account_id FK
        varchar group_link
        varchar topic
    }

    custom_group_lists {
        int id PK
        bigint user_id FK
        varchar name
    }

    custom_group_entries {
        int id PK
        int list_id FK
        varchar group_link
    }

    users ||--o{ subscriptions : has
    plans ||--o{ subscriptions : defines
    subscriptions ||--o{ subscription_accounts : uses
    accounts ||--o{ subscription_accounts : assigned_to
    subscriptions ||--o{ forwarding_services : contains
    subscriptions ||--o{ forwarding_logs : generates
    accounts ||--o{ forwarding_logs : performs
    forwarding_services ||--o{ forwarding_logs : tracked_by
    users ||--o{ pending_payments : submits
    accounts ||--o{ joined_groups : has_joined
    users ||--o{ custom_group_lists : owns
    custom_group_lists ||--o{ custom_group_entries : contains
    users ||--o{ users : referred_by
```

---

## Folder Structure

```
burstads-adbot/
│
├── bot/                          # Telegram bot layer
│   ├── handlers/
│   │   ├── admin.py              # Operator panel: ban, accounts, payments, stats
│   │   ├── configure.py          # Subscription config: activate, delays, profile
│   │   ├── custom_groups.py      # User-defined group list CRUD
│   │   ├── message_handler.py    # FSM text input dispatcher
│   │   ├── services.py           # Plan selection and payment initiation
│   │   ├── start.py              # Onboarding, TOS, channel check, main menu
│   │   └── wallet.py             # Wallet top-up, referral, transaction history
│   └── keyboards/
│       ├── admin.py              # Admin inline keyboards with pagination
│       └── main.py               # User-facing inline keyboards
│
├── database/
│   ├── connection.py             # SQLAlchemy async engine, session factory, migrations
│   ├── crud.py                   # All database read/write operations
│   └── models.py                 # ORM model definitions (12 tables)
│
├── groups/                       # Default group link text files, one per topic
│   ├── telegram.txt
│   ├── discord.txt
│   ├── instagram.txt
│   ├── tiktok.txt
│   ├── twitter.txt
│   ├── youtube.txt
│   ├── facebook.txt
│   ├── exchange.txt
│   ├── whatsapp.txt
│   └── onlyfans.txt
│
├── helpers/
│   └── notifications.py          # Admin and user notification helpers
│
├── logs/                         # Runtime log directory (created automatically)
│   ├── adbot_YYYYMMDD.log        # Global daily rotating log
│   └── users/
│       └── {user_id}/            # Per-user per-subscription log files
│
├── scheduler/
│   ├── jobs.py                   # APScheduler lifecycle: create, restore, cancel jobs
│   └── reminders.py              # Expiry reminder logic (7d / 3d / 24h / 1h)
│
├── uploads/                      # Runtime file storage (created automatically)
│   ├── bot_images/               # Bot banner images uploaded via admin
│   ├── profile_pics/             # Downloaded Telegram profile pictures
│   └── proof/                    # Manual payment proof screenshots
│
├── userbot/                      # Telethon userbot engine
│   ├── account_updater.py        # Remote profile updates (name, bio, picture)
│   ├── auto_reply.py             # Per-account DM auto-reply listener tasks
│   ├── client_manager.py         # Session pool: connect, cache, disconnect clients
│   ├── forwarder.py              # Core forwarding cycle: fetch → rotate → send → log
│   ├── group_manager.py          # Join/leave groups; load topic link files
│   └── spambot_checker.py        # Account health monitoring via @SpamBot
│
├── utils/
│   ├── encryption.py             # Fernet encrypt/decrypt for session strings
│   ├── logger.py                 # Global and per-user structured logger setup
│   └── validators.py             # Telegram link parsing and validation
│
├── _trial_config.py              # Auto-generated trial duration; baked into EXE at build
├── AdBot.spec                    # PyInstaller build specification
├── build.bat                     # Windows EXE build shortcut
├── build.py                      # EXE build script with duration argument parser
├── main.py                       # Application entry point: bootstrap, trial, bot startup
├── requirements.txt              # Python package dependencies
└── setup.py                      # Interactive first-run configuration wizard
```

---

## Security Considerations

### Session String Encryption

All Telethon session strings are encrypted with Fernet (AES-128-CBC + HMAC-SHA256) before being stored in the database. The encryption key is generated once during setup and stored in `.env`. Database compromise alone is not sufficient to recover usable session strings.

### Credential Storage

No plain-text passwords or API keys are stored in the database. The `.env` file is the single source of truth for all secrets and must be treated with the same care as a private key. The file should have restricted read permissions on any shared system.

### Trial Enforcement

The trial duration is baked into the EXE at compile time via `_trial_config.py`. The `.install_date` file stores the epoch timestamp of first launch. Operators distributing the EXE should note that deleting this file resets the trial counter; server-side license validation is listed in the Roadmap for a future hardening pass.

### Input Validation

All Telegram group links submitted by users are validated via `utils/validators.py` before storage or execution. Message links are parsed to extract channel username and message ID, rejecting malformed inputs before they reach the database or the userbot engine.

### Admin Access Control

The admin panel is restricted to the single `BOT_OWNER_ID` configured at setup time. No multi-role access control exists beyond this binary distinction in the current version.

### No Inbound Network Exposure

The bot operates entirely via outbound polling to the Telegram Bot API. No inbound ports need to be opened, eliminating the attack surface of an exposed HTTP server. NowPayments IPN callbacks are handled as outbound polling verification rather than an inbound webhook server.

### Database Security

The SQLite database file (`adbot.db`) is stored locally next to the EXE. Protect the folder with appropriate filesystem permissions. The file contains no plain-text session strings — all session data is Fernet-encrypted before storage. Back up the file regularly.

---

## Performance & Scalability

### Async Architecture

The entire application runs on a single `asyncio` event loop. python-telegram-bot v21 is natively async, Telethon is fully async, and all database operations use aiosqlite for non-blocking SQLite access. There is no blocking I/O in the hot path.

### Per-Subscription Job Isolation

Each active subscription runs as an independent `APScheduler` async job. A slow or erroring subscription cannot block or delay others. Jobs are restored from the database on restart with zero manual intervention required.

### Account Rotation

The forwarder uses a `rotation_index` persisted in the database to distribute load evenly across accounts within a subscription. This prevents any single account from handling all sends in a cycle, reducing detection risk and rate-limit exposure.

### Telethon Connection Pooling

Telethon client instances are cached in `client_manager.py`. Reconnecting a Telethon client involves a full MTProto handshake; the pool avoids teardown and re-setup on every job tick, significantly reducing per-cycle overhead at high subscription counts.

### Horizontal Scaling Considerations

The current architecture runs as a single process against a local SQLite database. To scale:

- Migrate to a networked database (PostgreSQL) and use a distributed APScheduler job store to prevent duplicate job execution across instances.
- The Telethon session cache must be externalised (e.g., Redis) to prevent conflicting MTProto sessions across processes.
- Polling mode can be replaced with webhook mode behind a load balancer for higher throughput on the Bot API layer.

---

## Deployment

### Windows — EXE as a Windows Service (Recommended)

Use [NSSM](https://nssm.cc/) to register the EXE as a background Windows service:

```cmd
nssm install BurstAds "C:\BurstAds\AdBot.exe"
nssm set BurstAds AppDirectory "C:\BurstAds"
nssm set BurstAds AppStdout "C:\BurstAds\logs\service.log"
nssm set BurstAds AppStderr "C:\BurstAds\logs\service_error.log"
nssm start BurstAds
```

The bot now starts automatically with Windows and restarts on crash.

### Linux VPS — Source with systemd

```bash
sudo apt update && sudo apt install python3.11 python3.11-venv -y

git clone https://github.com/inactiveboy/burstads-adbot.git
cd burstads-adbot
python3.11 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python main.py   # runs setup wizard on first launch
```

Create a systemd unit:

```ini
# /etc/systemd/system/adbot.service
[Unit]
Description=BurstAds AdBot
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/burstads-adbot
ExecStart=/home/ubuntu/burstads-adbot/venv/bin/python main.py
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable adbot
sudo systemctl start adbot
sudo journalctl -u adbot -f
```

### Building the EXE

```cmd
:: Navigate to the project root
cd "C:\path\to\burstads-adbot"

:: Build with custom trial duration
python build.py 3d

:: Or use the batch file
build.bat 3d 12h
```

Requires Python 3.10 – 3.13 installed and internet access for the initial pip download. The resulting `dist\AdBot.exe` is fully self-contained.

---

## Roadmap

| Priority | Item | Description |
|---|---|---|
| High | Server-side license validation | API-based trial check to prevent `.install_date` deletion bypass |
| High | Multi-operator role support | Sub-admin roles with scoped access (e.g., payment approval only) |
| High | Webhook mode | Replace polling with Telegram webhook for lower latency at high user counts |
| Medium | Redis-backed scheduler | Distributed job store enabling horizontal scaling across multiple bot processes |
| Medium | Web operator dashboard | Read-only dashboard for monitoring subscriptions, revenue, and account health |
| Medium | Automated account onboarding | Self-service account addition with OTP authentication flow via the bot |
| Medium | Stripe and PayPal integration | Additional fiat payment gateways alongside NowPayments |
| Low | Linux native binary | PyInstaller build pipeline for Linux EXE distribution |
| Low | Analytics export | CSV export of forwarding logs and revenue reports for operators |
| Low | Per-subscription delivery rate stats | Real-time success-rate graphs accessible from the configure menu |

---

## Contributing

This is a commercial project. The source code is not publicly licensed for redistribution, resale, or modification without a purchased license.

**If you have purchased the source code license:**

- Follow the existing code style: fully async, type hints on all function signatures, no blocking calls in handler callbacks.
- Database schema changes must be expressed as additive migrations in `database/connection.py::_run_migrations()` using `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`. Never drop or rename columns in a migration.
- All secrets must be read via `os.getenv()`; hardcoded credentials in any file will be rejected.
- Test all changes against a local copy of `adbot.db` before running against the production database.
- Do not commit `.env`, `.install_date`, or `_trial_config.py` overrides to version control.

For bug reports or feature requests, contact **[@inactiveboy](https://t.me/inactiveboy)** on Telegram.

---

## License

This software is distributed under a **Commercial License**.

- Redistribution, resale, or sublicensing of this software without explicit written permission is prohibited.
- Purchasing the source code grants a single-operator perpetual license to deploy and modify the software for personal or business use.
- Reverse engineering, decompiling, or disassembling the EXE distribution is prohibited.

For licensing enquiries: **[@inactiveboy](https://t.me/inactiveboy)**

---

## Credits

**Developed by:** [@inactiveboy](https://t.me/inactiveboy)

**Core dependencies:**

| Library | Role |
|---|---|
| [python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) | Telegram Bot API client |
| [Telethon](https://github.com/LonamiWebs/Telethon) | MTProto userbot framework |
| [SQLAlchemy](https://www.sqlalchemy.org/) | Async ORM and query engine |
| [aiosqlite](https://github.com/omnilib/aiosqlite) | Async SQLite driver for non-blocking database access |
| [APScheduler](https://github.com/agronholm/apscheduler) | Async job scheduling |
| [NowPayments](https://nowpayments.io/) | Cryptocurrency payment gateway |
| [PyInstaller](https://pyinstaller.org/) | Python application packager |
| [cryptography](https://cryptography.io/) | Fernet encryption for session storage |

---

<div align="center">

**BurstAds AdBot** — Built for scale. Designed for operators.

Contact: [@inactiveboy](https://t.me/inactiveboy) &nbsp;&nbsp;|&nbsp;&nbsp; Source Code: $500 flat

</div>

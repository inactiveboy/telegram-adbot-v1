# Licensing — how it works and how to run it

Everything an operator needs: the design, the setup, and what each dashboard
control actually does.

---

## 1. The short version

| | |
|---|---|
| **Dashboard** | <https://adbot-license.vercel.app> |
| **Trial** | 7 days, starts on first launch, per machine |
| **Binding** | One licence = one computer, enforced by hardware fingerprint |
| **Check-in** | Once per app start, signed both ways |
| **Offline** | Trial still expires on time; the clock is stored locally too |
| **Buyer contact** | [@imposeds](https://t.me/imposeds) |

---

## 2. What happens on launch

```
1. Read MachineGuid + BIOS strings + CPU strings from the registry
2. fingerprint  = SHA-256(those values)
3. Licence ID   = ADB- + base32(SHA-256(secret + fingerprint))[:16]
4. Open the local vault (encrypted with a key derived from the fingerprint)
      none found -> start a 7-day trial
5. POST /api/verify, signed with HMAC-SHA256
      server answers  -> its verdict wins, vault updated
      no answer       -> the vault decides
6. Allowed  -> the app starts
   Blocked  -> expiry screen with the Licence ID, then exit(1)
```

Because step 5 runs on **every** start, anything you change on the dashboard
lands the next time that customer opens AdBot. Nothing is pushed, nothing is
re-downloaded, and there is no new build to distribute.

---

## 3. Why the pieces are the way they are

**The Licence ID is derived from the fingerprint, not random.** That means a
machine always computes the same ID, so a customer who deletes every local file
still checks in under the same identity and gets their existing licence back.
It also means the ID and the fingerprint cannot disagree unless a request was
hand-built — which the server treats as forgery.

**The trial clock is local as well as remote.** You asked for a trial that ends
on time even with no connection, so the expiry timestamp lives in the vault. The
server is authoritative *when it answers*; when it does not, the vault is. An
unreachable server can therefore never hand out free time.

**The vault is stored twice** — `%LOCALAPPDATA%\AdBot\license.dat` and
`HKCU\Software\AdBot`. Both are written together and both are read on start. The
merge always takes the least generous reading: earliest first-run, shortest
trial, and any ban in either copy sticks. Deleting one to restart a trial does
nothing. Deleting both is possible, but then the server hands the original
expiry straight back.

**The vault is encrypted with a key derived from the fingerprint**, so a vault
copied to a second machine will not even decrypt. Each record also carries an
HMAC over its own contents, so editing the ciphertext is a detected failure
rather than a silent extension.

**Clock rollback is handled** by recording the highest wall-clock time the
machine has ever reported and treating that as "now" if the system clock is
behind it. Winding the BIOS clock back to 2020 buys nothing.

**Both directions of the network call are signed.**

```
request   HMAC(secret, "<licence_id>|<fingerprint>|<version>|<ts>|<nonce>")
response  HMAC(secret, "<licence_id>|<status>|<expires_at>|<server_time>")
```

Signing the *response* is the part that matters. Without it, anyone could add
`127.0.0.1  adbot-license.vercel.app` to their hosts file, serve
`{"status":"lifetime"}` from a local script, and be done. A forged reply fails
its signature and is discarded, which drops the app onto the offline path — the
local vault — rather than granting anything.

**A frozen build ignores its environment.** `ADBOT_LICENSE_SERVER` and friends
only work when running from source. Otherwise redirecting the exe at a fake
server would be a one-line bypass.

**The shared secret is not in this repository.** It lives in
`adbot/licensing/_secrets.py`, which is gitignored, and in `LICENSE_SECRET` on
Vercel. This repo is public: committing the secret would hand everyone the
ability to sign their own `lifetime` response. Copy `_secrets.example.py` to
`_secrets.py` on your build machine and fill it in — a build without it still
compiles, but production rejects every check-in from it.

### What this does not do

The shared secret is compiled into a binary you hand to customers, so someone
willing to reverse engineer it can extract it. That is true of every licence
scheme that has to work offline. This stops casual sharing — copying the exe and
its files to a friend's PC, resetting a trial, moving the clock — which is the
overwhelming majority of real-world loss. It is not proof against a determined
cracker, and no client-side scheme is.

---

## 4. Setting up the server

Already deployed at <https://adbot-license.vercel.app>. To recreate it or move it:

```bash
cd server
vercel link --yes --project adbot-license
vercel env add LICENSE_SECRET production --value "<64-hex-secret>" --yes
vercel env add ADMIN_PASSWORD production --value "<your password>" --yes
vercel env add TRIAL_DAYS production --value "7" --yes
vercel deploy --prod --yes
```

`LICENSE_SECRET` **must** be byte-identical to `SHARED_SECRET` in
`adbot/licensing/_secrets.py` on your build machine. If they differ by so much
as a newline, every check-in returns HTTP 403 and no customer can start the app.
Check it with:

```bash
curl https://adbot-license.vercel.app/api/health
```

### Storage — required

Vercel Functions are stateless and each endpoint is a separate instance, so
without a database the dashboard cannot see the devices `/api/verify`
registered. Attach a free Upstash Redis store:

1. Open <https://vercel.com/alisher168082-5221s-projects/adbot-license/stores>
2. **Create Database → Upstash → Redis**, accept the marketplace terms, pick the
   free plan, connect it to the `adbot-license` project
3. Redeploy: `vercel deploy --prod --yes --cwd server`

That injects `KV_REST_API_URL` and `KV_REST_API_TOKEN` automatically. Confirm
with `/api/health` — `"storage"` should read `redis`. Until then the server runs
in memory-only mode and the device list stays empty.

---

## 5. Using the dashboard

Open the URL, enter `ADMIN_PASSWORD`. The table lists every device that has ever
checked in. Click a row for the detail drawer.

**Columns** — Licence ID, hostname and OS, status with a green dot for devices
seen in the last 5 minutes, registration date, last check-in, time remaining.

**Search** covers Licence ID, fingerprint, hostname, OS, IP and your private
note.

### Actions

| Action | Effect |
|---|---|
| **Activate** *n* days | Paid licence running *n* days from now |
| **Add time** *n* days | Adds *n* days to whatever is left, so topping up never loses time |
| **Grant lifetime** | Never expires |
| **Restore** | Recomputes status from the dates — undoes a revoke or ban |
| **Deactivate** | Expires immediately, app stops on next launch |
| **Revoke** | Marks the licence dead |
| **Ban device** | Hard block, shown as "DEVICE BLOCKED" |
| **Unbind device** | Clears the fingerprint. The next machine to launch with this licence claims it — this is how you move a customer to a new PC |
| **Note** | Private, for you only — buyer name, order reference |
| **Message** | Shown to the customer on the expiry screen |
| **Delete registration** | Removes the record entirely. That machine registers as new on its next launch and **receives a fresh trial** — use unbind or revoke instead unless that is what you want |

Every change applies on the customer's next launch.

### Typical flows

**Someone buys.** They send you `ADB-XXXX-…`. Search it, **Activate 30 days**
(or **Grant lifetime**). Tell them to restart AdBot.

**Someone got a new PC.** Find their licence, **Unbind device**. They run AdBot
on the new machine; it claims the licence and re-binds. Their old machine now
computes a different Licence ID and gets nothing.

**Refund or chargeback.** **Revoke**, or **Ban device** if they are abusing it.

---

## 6. Troubleshooting

| Symptom | Cause |
|---|---|
| Every customer blocked, `/api/health` shows `secret_configured: false` | `LICENSE_SECRET` not set on the deployment |
| Check-ins return 403 | Secret mismatch between Vercel and the compiled exe — whitespace is the usual culprit |
| Dashboard empty but customers are running | No Redis store attached; see §4 |
| `stale request` | Customer's system clock is off by more than 5 minutes |
| Customer says "expired" but you activated them | They have not restarted the app; the check happens at launch |

Ask a customer to run `AdBot.exe --license` — it prints the Licence ID, status,
expiry and whether the server was reachable.

/**
 * The wire protocol shared with the Python client.
 *
 * Request signature   HMAC(secret, "<license_id>|<fingerprint>|<version>|<ts>|<nonce>")
 * Response signature  HMAC(secret, "<license_id>|<status>|<expires_at>|<server_time>")
 *
 * The request is signed over named fields rather than the raw body on purpose.
 * Signing raw bytes would mean Python's `json.dumps` and Node's `JSON.stringify`
 * had to agree byte for byte - they do not, once a non-ASCII hostname or an
 * escaped control character shows up. Fields cover everything that grants
 * access; the rest of the body is display metadata.
 *
 * Both sides must agree exactly, so the client's `client.py` and this file are
 * a matched pair - change one and you must change the other.
 */

import crypto from 'node:crypto';

// Trimmed: values pasted into a dashboard field or piped through a shell pick
// up stray whitespace, and a secret that differs by one newline rejects every
// customer with no visible reason why.
export const SECRET = (process.env.LICENSE_SECRET || '').trim();
export const TRIAL_DAYS = Number((process.env.TRIAL_DAYS || '7').trim());

/** Reject replays older than this. */
const CLOCK_SKEW_SECONDS = 300;

export const STATUS = {
  TRIAL: 'trial',
  ACTIVE: 'active',
  LIFETIME: 'lifetime',
  EXPIRED: 'expired',
  REVOKED: 'revoked',
  BANNED: 'banned',
};

export function sign(message) {
  return crypto.createHmac('sha256', SECRET).update(message).digest('hex');
}

function safeEqual(a, b) {
  const left = Buffer.from(String(a));
  const right = Buffer.from(String(b));
  if (left.length !== right.length) return false;
  return crypto.timingSafeEqual(left, right);
}

/**
 * Validate an incoming client request.
 * Returns { ok: true, payload } or { ok: false, error }.
 */
export function verifyRequest(headers, body) {
  if (!SECRET) {
    return { ok: false, error: 'server missing LICENSE_SECRET' };
  }

  const timestamp = headers['x-adbot-timestamp'];
  const nonce = headers['x-adbot-nonce'];
  const signature = headers['x-adbot-signature'];

  if (!timestamp || !nonce || !signature) {
    return { ok: false, error: 'missing signature headers' };
  }

  const age = Math.abs(Date.now() / 1000 - Number(timestamp));
  if (!Number.isFinite(age) || age > CLOCK_SKEW_SECONDS) {
    return { ok: false, error: 'stale request' };
  }

  // Depending on Content-Type and runtime, the body arrives already parsed, as
  // a string, or as a raw Buffer. Normalise all three.
  let payload = body;
  if (Buffer.isBuffer(payload)) payload = safeParse(payload.toString('utf8'));
  else if (typeof payload === 'string') payload = safeParse(payload);

  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    return { ok: false, error: 'malformed json' };
  }

  const licenseId = String(payload.license_id || '');
  const fingerprint = String(payload.fingerprint || '');
  const version = String(payload.app_version || '');
  if (!licenseId || !fingerprint) {
    return { ok: false, error: 'missing identity' };
  }

  const canonical = `${licenseId}|${fingerprint}|${version}|${timestamp}|${nonce}`;
  if (!safeEqual(signature, sign(canonical))) {
    return { ok: false, error: 'bad signature' };
  }

  return { ok: true, payload };
}

function safeParse(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

/** Build the signed reply the client will accept. */
export function signedResponse(licenseId, status, expiresAt, message) {
  const serverTime = new Date().toISOString().replace(/\.\d{3}Z$/, '+00:00');
  const expires = expiresAt || '';
  return {
    ok: true,
    license_id: licenseId,
    status,
    expires_at: expires,
    message: message || '',
    server_time: serverTime,
    signature: sign(`${licenseId}|${status}|${expires}|${serverTime}`),
  };
}

// --- status helpers --------------------------------------------------------

export function iso(date) {
  return new Date(date).toISOString().replace(/\.\d{3}Z$/, '+00:00');
}

export function daysFromNow(days) {
  return iso(Date.now() + days * 86400000);
}

/**
 * What the device's status *actually* is right now, as opposed to what is
 * stored. A device left as `active` with a past expiry is expired, and the
 * dashboard should say so without anyone having to run a cron job.
 */
export function effectiveStatus(device) {
  if (!device) return STATUS.EXPIRED;
  if (device.status === STATUS.BANNED) return STATUS.BANNED;
  if (device.status === STATUS.REVOKED) return STATUS.REVOKED;
  if (device.status === STATUS.LIFETIME) return STATUS.LIFETIME;

  if (!device.expires_at) return STATUS.EXPIRED;
  return Date.parse(device.expires_at) > Date.now()
    ? device.status
    : STATUS.EXPIRED;
}

export function isOnline(device) {
  if (!device?.last_seen) return false;
  return Date.now() - Date.parse(device.last_seen) < 300000;
}

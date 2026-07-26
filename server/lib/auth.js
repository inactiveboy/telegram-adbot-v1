/**
 * Admin session handling.
 *
 * One password, one signed cookie - there is exactly one administrator and no
 * registration flow, so a user table would be ceremony with no payoff.
 *
 * Cookie value is "<expiresMs>.<hmac>", HttpOnly + Secure + SameSite=Strict.
 * Nothing sensitive lives in it; it is a bearer token with an expiry that the
 * server can verify without storing sessions anywhere.
 */

import crypto from 'node:crypto';

const COOKIE_NAME = 'adbot_admin';
const SESSION_MS = 12 * 3600 * 1000;

const PASSWORD = (process.env.ADMIN_PASSWORD || '').trim();
const SECRET = (process.env.LICENSE_SECRET || '').trim();

function tokenFor(expiresAt) {
  const mac = crypto
    .createHmac('sha256', SECRET)
    .update(`admin:${expiresAt}`)
    .digest('hex');
  return `${expiresAt}.${mac}`;
}

export function checkPassword(candidate) {
  if (!PASSWORD) return false;
  const a = Buffer.from(String(candidate ?? ''));
  const b = Buffer.from(PASSWORD);
  // Pad to equal length so timingSafeEqual cannot throw and leak length.
  const length = Math.max(a.length, b.length);
  return crypto.timingSafeEqual(
    Buffer.concat([a], length),
    Buffer.concat([b], length),
  );
}

export function sessionCookie() {
  const expiresAt = Date.now() + SESSION_MS;
  return [
    `${COOKIE_NAME}=${tokenFor(expiresAt)}`,
    'Path=/',
    'HttpOnly',
    'Secure',
    'SameSite=Strict',
    `Max-Age=${Math.floor(SESSION_MS / 1000)}`,
  ].join('; ');
}

export function clearCookie() {
  return `${COOKIE_NAME}=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0`;
}

export function isAuthed(req) {
  const header = req.headers.cookie || '';
  const match = header
    .split(';')
    .map((part) => part.trim())
    .find((part) => part.startsWith(`${COOKIE_NAME}=`));
  if (!match) return false;

  const [expiresAt, mac] = match.slice(COOKIE_NAME.length + 1).split('.');
  if (!expiresAt || !mac) return false;
  if (Number(expiresAt) < Date.now()) return false;

  const expected = tokenFor(Number(expiresAt));
  const given = `${expiresAt}.${mac}`;
  if (given.length !== expected.length) return false;
  return crypto.timingSafeEqual(Buffer.from(given), Buffer.from(expected));
}

/** Guard for every admin endpoint. Returns true when the request may proceed. */
export function requireAuth(req, res) {
  if (isAuthed(req)) return true;
  res.status(401).json({ ok: false, error: 'not authenticated' });
  return false;
}

export function configured() {
  return Boolean(PASSWORD && SECRET);
}

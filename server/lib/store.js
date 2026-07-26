/**
 * Device storage.
 *
 * Backed by Upstash Redis over its REST API - no client library, just fetch,
 * which keeps this whole server at zero npm dependencies.
 *
 * Env (any one pair; the Vercel Upstash integration injects the first):
 *     KV_REST_API_URL / KV_REST_API_TOKEN
 *     UPSTASH_REDIS_REST_URL / UPSTASH_REDIS_REST_TOKEN
 *
 * With neither set the server falls back to an in-process Map so the deploy
 * still boots and the dashboard still renders. That fallback is per-instance
 * and evaporates constantly on serverless - it exists to prove the wiring, not
 * to run a business on. `isPersistent()` drives the warning banner in the UI.
 */

const INDEX_KEY = 'adbot:index';
const DEVICE_PREFIX = 'adbot:device:';

const REST_URL =
  process.env.KV_REST_API_URL || process.env.UPSTASH_REDIS_REST_URL || '';
const REST_TOKEN =
  process.env.KV_REST_API_TOKEN || process.env.UPSTASH_REDIS_REST_TOKEN || '';

const memory = new Map();

export function isPersistent() {
  return Boolean(REST_URL && REST_TOKEN);
}

async function redis(command) {
  const response = await fetch(REST_URL, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${REST_TOKEN}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(command),
    cache: 'no-store',
  });
  if (!response.ok) {
    throw new Error(`redis ${command[0]} failed: HTTP ${response.status}`);
  }
  const data = await response.json();
  return data.result;
}

/** One device record, or null. */
export async function getDevice(licenseId) {
  if (!isPersistent()) {
    return memory.get(licenseId) ?? null;
  }
  const raw = await redis(['GET', DEVICE_PREFIX + licenseId]);
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

export async function putDevice(device) {
  if (!isPersistent()) {
    memory.set(device.license_id, device);
    return device;
  }
  await redis(['SET', DEVICE_PREFIX + device.license_id, JSON.stringify(device)]);
  await redis(['SADD', INDEX_KEY, device.license_id]);
  return device;
}

export async function deleteDevice(licenseId) {
  if (!isPersistent()) {
    return memory.delete(licenseId);
  }
  await redis(['DEL', DEVICE_PREFIX + licenseId]);
  await redis(['SREM', INDEX_KEY, licenseId]);
  return true;
}

/** Every device, newest first. */
export async function listDevices() {
  if (!isPersistent()) {
    return [...memory.values()].sort(
      (a, b) => Date.parse(b.created_at || 0) - Date.parse(a.created_at || 0),
    );
  }

  const ids = (await redis(['SMEMBERS', INDEX_KEY])) || [];
  if (ids.length === 0) return [];

  const raw = await redis(['MGET', ...ids.map((id) => DEVICE_PREFIX + id)]);
  const devices = [];
  (raw || []).forEach((entry, index) => {
    if (!entry) {
      // Index entry with no record behind it - drop it so the list stays clean.
      redis(['SREM', INDEX_KEY, ids[index]]).catch(() => {});
      return;
    }
    try {
      devices.push(JSON.parse(entry));
    } catch {
      /* unparseable record: skip rather than break the whole dashboard */
    }
  });

  return devices.sort(
    (a, b) => Date.parse(b.created_at || 0) - Date.parse(a.created_at || 0),
  );
}

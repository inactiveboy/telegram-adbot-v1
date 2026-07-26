/**
 * POST /api/admin/action  {license_id, action, value}
 *
 * Every licence change goes through here. Nothing is pushed to the client -
 * AdBot asks on each launch, so a change made now is live the next time that
 * customer opens the app.
 */

import { isAuthed } from '../../lib/auth.js';
import { deleteDevice, getDevice, putDevice } from '../../lib/store.js';
import { STATUS, effectiveStatus, iso } from '../../lib/protocol.js';

const DAY_MS = 86400000;

export default async function handler(req, res) {
  if (!isAuthed(req)) {
    return res.status(401).json({ ok: false, error: 'not authenticated' });
  }
  if (req.method !== 'POST') {
    res.setHeader('Allow', 'POST');
    return res.status(405).json({ ok: false, error: 'method not allowed' });
  }

  const body = typeof req.body === 'string' ? safeParse(req.body) : req.body;
  const licenseId = String(body?.license_id || '');
  const action = String(body?.action || '');
  const value = body?.value;

  if (!licenseId || !action) {
    return res.status(400).json({ ok: false, error: 'license_id and action required' });
  }

  if (action === 'delete') {
    await deleteDevice(licenseId);
    return res.status(200).json({ ok: true, deleted: true });
  }

  const device = await getDevice(licenseId);
  if (!device) {
    return res.status(404).json({ ok: false, error: 'unknown licence' });
  }

  // Extending from whichever is later means topping up a live licence adds
  // time instead of silently throwing away what is left on it.
  const currentEnd = Math.max(Date.parse(device.expires_at || 0) || 0, Date.now());

  switch (action) {
    case 'activate': {
      const days = positiveDays(value, 30);
      device.status = STATUS.ACTIVE;
      device.expires_at = iso(Date.now() + days * DAY_MS);
      device.message = '';
      break;
    }
    case 'extend': {
      const days = positiveDays(value, 7);
      device.expires_at = iso(currentEnd + days * DAY_MS);
      // Topping up a trial keeps it a trial; topping up anything else makes
      // it a normal paid licence.
      if (device.status !== STATUS.TRIAL) device.status = STATUS.ACTIVE;
      device.message = '';
      break;
    }
    case 'lifetime':
      device.status = STATUS.LIFETIME;
      device.expires_at = '';
      device.message = '';
      break;

    case 'deactivate':
      device.status = STATUS.EXPIRED;
      device.expires_at = iso(Date.now());
      break;

    case 'revoke':
      device.status = STATUS.REVOKED;
      break;

    case 'ban':
      device.status = STATUS.BANNED;
      break;

    case 'restore':
      // Back to whatever the dates say it should be.
      device.status = device.expires_at ? STATUS.ACTIVE : STATUS.EXPIRED;
      device.message = '';
      device.status = effectiveStatus(device);
      break;

    case 'transfer':
      // Clear the bound machine; the next device to check in claims it.
      device.fingerprint = '';
      device.message = '';
      break;

    case 'note':
      device.note = String(value ?? '').slice(0, 500);
      break;

    case 'message':
      device.message = String(value ?? '').slice(0, 300);
      break;

    default:
      return res.status(400).json({ ok: false, error: `unknown action "${action}"` });
  }

  device.updated_at = iso(Date.now());
  await putDevice(device);

  return res.status(200).json({
    ok: true,
    device: { ...device, status: effectiveStatus(device) },
  });
}

function positiveDays(value, fallback) {
  const days = Number(value);
  return Number.isFinite(days) && days > 0 ? Math.min(days, 3650) : fallback;
}

function safeParse(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

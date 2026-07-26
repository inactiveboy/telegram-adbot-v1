/**
 * GET /api/admin/devices?q=<search>
 *
 * Returns every registered device with its live status folded in, plus a few
 * counters for the header strip.
 */

import { isAuthed } from '../../lib/auth.js';
import { isPersistent, listDevices } from '../../lib/store.js';
import { STATUS, effectiveStatus, isOnline } from '../../lib/protocol.js';

export default async function handler(req, res) {
  if (!isAuthed(req)) {
    return res.status(401).json({ ok: false, error: 'not authenticated' });
  }

  const query = String(req.query?.q || '').trim().toLowerCase();
  let devices = await listDevices();

  devices = devices.map((device) => ({
    ...device,
    status: effectiveStatus(device),
    online: isOnline(device),
  }));

  if (query) {
    devices = devices.filter((device) =>
      [
        device.license_id,
        device.fingerprint,
        device.note,
        device.status,
        device.last_ip,
        device.metadata?.hostname,
        device.metadata?.os,
      ]
        .filter(Boolean)
        .some((field) => String(field).toLowerCase().includes(query)),
    );
  }

  const summary = {
    total: devices.length,
    online: devices.filter((d) => d.online).length,
    trial: devices.filter((d) => d.status === STATUS.TRIAL).length,
    paid: devices.filter(
      (d) => d.status === STATUS.ACTIVE || d.status === STATUS.LIFETIME,
    ).length,
    blocked: devices.filter(
      (d) => d.status === STATUS.BANNED || d.status === STATUS.REVOKED,
    ).length,
  };

  return res.status(200).json({
    ok: true,
    persistent: isPersistent(),
    summary,
    devices,
  });
}

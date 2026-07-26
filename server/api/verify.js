/**
 * POST /api/verify - the only endpoint AdBot.exe talks to.
 *
 * First contact from a Licence ID registers the device and starts its trial.
 * Every later call refreshes last-seen and hands back the current verdict, so
 * anything you change on the dashboard lands on the customer's next launch.
 */

import { getDevice, putDevice } from '../lib/store.js';
import {
  STATUS,
  TRIAL_DAYS,
  daysFromNow,
  effectiveStatus,
  iso,
  signedResponse,
  verifyRequest,
} from '../lib/protocol.js';

export default async function handler(req, res) {
  if (req.method !== 'POST') {
    res.setHeader('Allow', 'POST');
    return res.status(405).json({ ok: false, error: 'method not allowed' });
  }

  const check = verifyRequest(req.headers, req.body);
  if (!check.ok) {
    // Deliberately vague: an attacker probing the endpoint learns nothing
    // about which part of their forgery was wrong.
    return res.status(403).json({ ok: false, error: 'rejected' });
  }

  const { license_id: licenseId, fingerprint, app_version: appVersion } = check.payload;
  const metadata = check.payload.metadata || {};
  const now = new Date();
  const ip = String(req.headers['x-forwarded-for'] || '').split(',')[0].trim();

  let device = await getDevice(licenseId);
  let firstContact = false;

  if (!device) {
    firstContact = true;
    device = {
      license_id: licenseId,
      fingerprint,
      status: STATUS.TRIAL,
      created_at: iso(now),
      expires_at: daysFromNow(TRIAL_DAYS),
      note: '',
      message: '',
      checks: 0,
    };
  }

  if (!device.fingerprint) {
    // Admin cleared it from the dashboard: this is a licence transfer, so the
    // next machine to check in claims it.
    device.fingerprint = fingerprint;
    device.message = '';
  } else if (device.fingerprint !== fingerprint) {
    // The Licence ID is derived from the fingerprint, so the two can only
    // disagree if someone hand-built the request. Treat it as forgery.
    device.status = STATUS.REVOKED;
    device.message = 'Device mismatch - contact support to transfer your licence.';
  }

  device.last_seen = iso(now);
  device.last_ip = ip;
  device.app_version = appVersion || '';
  device.metadata = metadata;
  device.checks = (device.checks || 0) + 1;
  if (firstContact) {
    device.first_seen = iso(now);
  }

  // Fold a lapsed expiry into the stored status so the dashboard shows the
  // truth without needing a scheduled job to sweep records.
  const status = effectiveStatus(device);
  device.status = status;

  await putDevice(device);

  const expiresAt = status === STATUS.LIFETIME ? '' : device.expires_at || '';
  return res.status(200).json(
    signedResponse(licenseId, status, expiresAt, device.message || ''),
  );
}

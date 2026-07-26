/**
 * GET /api/health - setup check.
 *
 * Reports whether the deployment is configured, never what it is configured
 * with. Useful right after a deploy and when a client starts getting rejected.
 */

import { isPersistent } from '../lib/store.js';

export default function handler(req, res) {
  return res.status(200).json({
    ok: true,
    service: 'adbot-license',
    secret_configured: Boolean(process.env.LICENSE_SECRET),
    admin_configured: Boolean(process.env.ADMIN_PASSWORD),
    storage: isPersistent() ? 'redis' : 'memory (not persistent)',
    trial_days: Number(process.env.TRIAL_DAYS || 7),
    node: process.version,
  });
}

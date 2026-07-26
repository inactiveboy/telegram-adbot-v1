/** POST /api/admin/login  {password} -> session cookie. */

import { checkPassword, clearCookie, configured, sessionCookie } from '../../lib/auth.js';

// Slows down anyone trying passwords in a loop without needing shared state.
const DELAY_MS = 400;

export default async function handler(req, res) {
  if (req.method === 'DELETE') {
    res.setHeader('Set-Cookie', clearCookie());
    return res.status(200).json({ ok: true });
  }

  if (req.method !== 'POST') {
    res.setHeader('Allow', 'POST, DELETE');
    return res.status(405).json({ ok: false, error: 'method not allowed' });
  }

  if (!configured()) {
    return res.status(500).json({
      ok: false,
      error: 'ADMIN_PASSWORD and LICENSE_SECRET are not set on this deployment',
    });
  }

  const body = typeof req.body === 'string' ? safeParse(req.body) : req.body;
  await new Promise((resolve) => setTimeout(resolve, DELAY_MS));

  if (!checkPassword(body?.password)) {
    return res.status(401).json({ ok: false, error: 'wrong password' });
  }

  res.setHeader('Set-Cookie', sessionCookie());
  return res.status(200).json({ ok: true });
}

function safeParse(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

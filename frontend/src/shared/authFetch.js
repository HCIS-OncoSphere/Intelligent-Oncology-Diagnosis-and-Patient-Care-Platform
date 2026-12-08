// Token handling for requests that do NOT go through api() — above all the DICOM viewer's image requests.
//
// api() renews an expired token on a 401 and retries, but a viewer that loads slices with its own fetch/XHR
// (Cornerstone3D's DICOMweb loader) would just fail halfway through a scroll when the 1-hour access token runs out.
//   - getAccessToken()  returns a token that is valid right now, renewing it first when it is expired or about to be.
//   - authFetch(url)    fetch() with the token attached; on a 401 it renews once and retries.
//   - authHeaders()     { Authorization } for libraries that take a header callback (Cornerstone's `beforeSend`).
// When the refresh token is gone or rejected the session is over: tokens are cleared, "oncosphere:session-expired"
// fires on window, and the call rejects with SessionExpiredError so the page can say "sign in again".

const LEEWAY_S = 60; // renew when fewer than this many seconds are left

export class SessionExpiredError extends Error {
  constructor() {
    super("Your session has expired. Please sign in again.");
    this.name = "SessionExpiredError";
    this.status = 401;
  }
}

const read = (k) => { try { return localStorage.getItem(k); } catch { return null; } };

/** Seconds until the JWT expires (negative if already expired); null when it can't be read. */
function secondsLeft(token) {
  try {
    const part = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    const { exp } = JSON.parse(atob(part.padEnd(Math.ceil(part.length / 4) * 4, "=")));
    return typeof exp === "number" ? exp - Date.now() / 1000 : null;
  } catch { return null; }
}

let inFlight = null; // one renewal at a time, however many slices ask at once

function renew() {
  if (inFlight) return inFlight;
  inFlight = (async () => {
    const refresh = read("refresh");
    if (!refresh) throw new SessionExpiredError();
    let res;
    try {
      res = await fetch("/api/auth/refresh/", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh }),
      });
    } catch { throw new Error("Could not reach the server to renew your session."); } // offline: keep the tokens
    if (!res.ok) {
      try { localStorage.removeItem("access"); localStorage.removeItem("refresh"); } catch { /* ignore */ }
      window.dispatchEvent(new Event("oncosphere:session-expired"));
      throw new SessionExpiredError();
    }
    const t = await res.json();
    if (t.access) localStorage.setItem("access", t.access);
    if (t.refresh) localStorage.setItem("refresh", t.refresh); // the server rotates refresh tokens
    return t.access;
  })().finally(() => { inFlight = null; });
  return inFlight;
}

export async function getAccessToken({ force = false } = {}) {
  const token = read("access");
  if (!force && token) {
    const left = secondsLeft(token);
    if (left === null || left > LEEWAY_S) return token;
  }
  return renew();
}

export async function authHeaders() {
  return { Authorization: `Bearer ${await getAccessToken()}` };
}

export async function authFetch(url, init = {}) {
  const send = async (token) => fetch(url, { ...init, headers: { ...(init.headers || {}), Authorization: `Bearer ${token}` } });
  let res = await send(await getAccessToken());
  if (res.status === 401) res = await send(await getAccessToken({ force: true })); // the server disagreed about the token
  return res;
}

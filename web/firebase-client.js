import { initializeApp } from 'firebase/app';
import {
  getAuth,
  GoogleAuthProvider,
  signInWithPopup,
  signOut as fbSignOut,
  onAuthStateChanged,
} from 'firebase/auth';
import {
  getFirestore,
  collection,
  doc,
  query,
  where,
  onSnapshot,
  setDoc,
  updateDoc,
  deleteDoc,
  serverTimestamp,
} from 'firebase/firestore';

export const OperationType = {
  CREATE: 'create',
  UPDATE: 'update',
  DELETE: 'delete',
  LIST: 'list',
  GET: 'get',
  WRITE: 'write',
};

const MAX_TAKES = 4;
const TRACK_KEY_RE = /^(?:(ep|expansion):[1-9][0-9]{0,2}|custom:[a-z0-9-]{1,80})$/;
const RESERVED_KEYS = new Set(['.', '..', '__proto__', 'constructor', 'prototype']);
const BAD_BAND_FILE_RE = /[/\\\x00-\x1f\x7f]/;
const BAD_URL_RE = /[\s\x00-\x1f\x7f"'<>\\`]/;
const CTRL_EXT_RE = /[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]/g;

let app = null;
let db = null;
let auth = null;
let unsubscribe = null;
let listeners = [];
let docsById = new Map();

const cloudState = {
  initialized: false,
  available: false,
  user: null,
  releases: Object.create(null), // bandFile -> null-proto map(trackKey -> { u, s, t, p, kw, n, tk?, at, docId })
  error: '',
  needsStandaloneBrowser: false,
  standaloneUrl: '',
  databaseId: '',
  projectId: '',
};

function notify() {
  const snap = getState();
  for (const fn of listeners) {
    try { fn(snap); } catch (_) {}
  }
}

function getState() {
  return {
    ...cloudState,
    user: cloudState.user
      ? {
          uid: cloudState.user.uid,
          email: cloudState.user.email || '',
          displayName: cloudState.user.displayName || '',
        }
      : null,
  };
}

function handleFirestoreError(error, operationType, path) {
  const u = auth ? auth.currentUser : null;
  const rawMsg = error instanceof Error ? error.message : String(error);
  const code = error && typeof error.code === 'string' ? error.code : '';
  const errInfo = {
    error: rawMsg,
    code: code || undefined,
    operationType,
    path: path || null,
    authInfo: {
      userId: u ? u.uid : null,
      email: u ? u.email : null,
      emailVerified: u ? u.emailVerified : null,
      isAnonymous: u ? u.isAnonymous : null,
      tenantId: u ? u.tenantId : null,
      providerInfo: u && Array.isArray(u.providerData)
        ? u.providerData.map((p) => ({ providerId: p.providerId, email: p.email }))
        : [],
    },
  };
  console.error('Firestore Error: ', JSON.stringify(errInfo));
  // Throw a sanitized error without PII (no email/providerInfo/userId) for UI banners.
  const safeErr = new Error(
    `Firestore ${operationType} failed${code ? ` (${code})` : ''}${path ? ` at ${path}` : ''}: ${rawMsg}`
  );
  if (code) safeErr.code = code;
  throw safeErr;
}

function isValidBandFile(raw) {
  const s = String(raw || '').trim();
  return (
    s.length >= 1 &&
    s.length <= 200 &&
    !RESERVED_KEYS.has(s) &&
    !BAD_BAND_FILE_RE.test(s)
  );
}

function normalizeUrl(raw) {
  const s = String(raw || '').trim();
  if (!s || BAD_URL_RE.test(s)) return '';
  try {
    const parsed = new URL(s);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return '';
    if (!parsed.host || parsed.username || parsed.password) return '';
    if (parsed.href.length > 2048 || BAD_URL_RE.test(parsed.href)) return '';
    return parsed.href;
  } catch {
    return '';
  }
}

function splitOutsideParens(text) {
  const parts = [];
  let buf = '';
  let depth = 0;
  for (const ch of String(text || '')) {
    if (ch === '(') {
      depth += 1;
      buf += ch;
    } else if (ch === ')') {
      if (depth > 0) depth -= 1;
      buf += ch;
    } else if (depth === 0 && (ch === ',' || ch === ';' || ch === '\n' || ch === '\r')) {
      parts.push(buf);
      buf = '';
    } else {
      buf += ch;
    }
  }
  if (buf) parts.push(buf);
  return parts;
}

function normalizeKeywords(rawKeywords, producedStyle) {
  let parts = [];
  if (Array.isArray(rawKeywords)) {
    for (const item of rawKeywords) {
      if (typeof item === 'string') parts.push(...splitOutsideParens(item));
    }
  } else if (typeof rawKeywords === 'string' && rawKeywords.trim()) {
    parts = splitOutsideParens(rawKeywords);
  }
  const autoMode = !parts.some((p) => p.replace(CTRL_EXT_RE, '').trim());
  if (autoMode && producedStyle) {
    parts = splitOutsideParens(String(producedStyle));
  }
  const out = [];
  const seen = new Set();
  const minLen = autoMode ? 2 : 1;
  const maxItems = autoMode ? 16 : 25;
  for (const p of parts) {
    const clean = p
      .replace(CTRL_EXT_RE, '')
      .replace(/[,;]+/g, ' ')
      .replace(/\s+/g, ' ')
      .trim()
      .replace(/^[. ]+|[. ]+$/g, '');
    if (clean.length < minLen || clean.length > 60) continue;
    if (autoMode && (clean.split('(').length !== clean.split(')').length)) continue;
    const low = clean.toLowerCase();
    if (seen.has(low)) continue;
    seen.add(low);
    out.push(clean);
    if (out.length >= maxItems) break;
  }
  return out;
}

function normalizeTakes(rawTakes, primaryUrl, primaryStatus) {
  const out = [];
  const seen = new Set();
  if (Array.isArray(rawTakes)) {
    for (const item of rawTakes) {
      if (!item || typeof item !== 'object') continue;
      const url = normalizeUrl(item.sunoUrl || item.suno_url || item.u || '');
      if (!url || seen.has(url)) continue;
      seen.add(url);
      const rawLabel = String(item.label || item.l || '')
        .replace(CTRL_EXT_RE, '')
        .replace(/\s+/g, ' ')
        .trim()
        .slice(0, 32)
        .trim();
      const label = rawLabel || `Take ${out.length + 1}`;
      const status =
        item.status === 'approved' || item.s === 'a'
          ? 'approved'
          : (item.status === 'generated' || item.s === 'g' ? 'generated' : (primaryStatus === 'approved' ? 'approved' : 'generated'));
      out.push({ label, sunoUrl: url, status });
      if (out.length >= MAX_TAKES) break;
    }
  }
  if (!out.length) {
    const fb = normalizeUrl(primaryUrl);
    if (fb) {
      out.push({
        label: 'Take 1',
        sunoUrl: fb,
        status: primaryStatus === 'approved' ? 'approved' : 'generated',
      });
    }
  }
  return out;
}

async function makeDocId(uid, bandFile, trackKey) {
  const input = new TextEncoder().encode(`${uid}/${bandFile}/${trackKey}`);
  const hashBuf = await crypto.subtle.digest('SHA-256', input);
  return Array.from(new Uint8Array(hashBuf))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

function timestampToIso(ts) {
  if (!ts) return '';
  if (typeof ts.toDate === 'function') {
    try { return ts.toDate().toISOString().slice(0, 19) + 'Z'; } catch { return ''; }
  }
  return typeof ts === 'string' ? ts : '';
}

let snapshotReadyUid = null;
let snapshotReadyPromise = Promise.resolve();
let resolveSnapshotReady = null;

function flushSnapshotReady() {
  if (resolveSnapshotReady) {
    resolveSnapshotReady();
    resolveSnapshotReady = null;
  }
}

async function waitForInitialSnapshot(uid) {
  if (snapshotReadyUid !== uid && auth && auth.currentUser && auth.currentUser.uid === uid) {
    startSubscription(auth.currentUser);
  }
  if (snapshotReadyUid === uid) {
    await Promise.race([snapshotReadyPromise, new Promise((r) => setTimeout(r, 5000))]);
  }
}

function startSubscription(user) {
  if (user && db && unsubscribe && snapshotReadyUid === user.uid) {
    notify();
    return;
  }
  flushSnapshotReady();
  if (unsubscribe) {
    unsubscribe();
    unsubscribe = null;
  }
  docsById = new Map();
  cloudState.releases = Object.create(null);
  if (!user || !db) {
    snapshotReadyUid = null;
    snapshotReadyPromise = Promise.resolve();
    resolveSnapshotReady = null;
    notify();
    return;
  }
  snapshotReadyUid = user.uid;
  snapshotReadyPromise = new Promise((r) => {
    resolveSnapshotReady = r;
  });
  const q = query(collection(db, 'sunoReleases'), where('ownerId', '==', user.uid));
  unsubscribe = onSnapshot(
    q,
    (snapshot) => {
      const nextReleases = Object.create(null);
      const nextDocs = new Map();
      snapshot.forEach((d) => {
        const data = d.data();
        const url = normalizeUrl(data.sunoUrl);
        if (
          !url ||
          typeof data.bandFile !== 'string' ||
          !isValidBandFile(data.bandFile) ||
          typeof data.trackKey !== 'string' ||
          !TRACK_KEY_RE.test(data.trackKey)
        ) {
          return;
        }
        nextDocs.set(d.id, data);
        if (!Object.hasOwn(nextReleases, data.bandFile)) {
          nextReleases[data.bandFile] = Object.create(null);
        }
        const status = data.status === 'approved' ? 'approved' : 'generated';
        const takes = normalizeTakes(data.takes, url, status);
        const rec = {
          u: takes.length ? takes[0].sunoUrl : url,
          s: status === 'approved' ? 'a' : 'g',
          t: typeof data.title === 'string' ? data.title : '',
          p: typeof data.producedStyle === 'string' ? data.producedStyle : '',
          kw: Array.isArray(data.workingKeywords) ? data.workingKeywords.filter((x) => typeof x === 'string') : [],
          n: typeof data.notes === 'string' ? data.notes : '',
          at: timestampToIso(data.updatedAt),
          docId: d.id,
        };
        if (takes.length > 1) {
          rec.tk = takes.map((tk) => ({
            u: tk.sunoUrl,
            l: tk.label,
            s: tk.status === 'approved' ? 'a' : 'g',
          }));
        }
        nextReleases[data.bandFile][data.trackKey] = rec;
      });
      docsById = nextDocs;
      cloudState.releases = nextReleases;
      cloudState.error = '';
      flushSnapshotReady();
      notify();
    },
    (err) => {
      cloudState.error = 'Could not sync releases from Firestore. Try signing in again.';
      flushSnapshotReady();
      notify();
      try {
        handleFirestoreError(err, OperationType.LIST, 'sunoReleases');
      } catch (_) {}
    }
  );
}

async function init() {
  if (cloudState.initialized) return getState();
  cloudState.initialized = true;

  if (location.protocol !== 'http:' && location.protocol !== 'https:') {
    cloudState.available = false;
    notify();
    return getState();
  }

  try {
    const res = await fetch('/firebase-applet-config.json', { cache: 'no-cache' });
    if (!res.ok) {
      cloudState.available = false;
      notify();
      return getState();
    }
    const cfg = await res.json();
    if (!cfg || !cfg.apiKey || !cfg.projectId || !cfg.firestoreDatabaseId) {
      cloudState.available = false;
      notify();
      return getState();
    }
    app = initializeApp(cfg);
    db = getFirestore(app, cfg.firestoreDatabaseId);
    auth = getAuth(app);
    cloudState.available = true;
    cloudState.projectId = cfg.projectId;
    cloudState.databaseId = cfg.firestoreDatabaseId;
    cloudState.standaloneUrl = window.location.href;

    let inFrame = false;
    try { inFrame = window.self !== window.top; } catch { inFrame = true; }
    if (inFrame) {
      cloudState.needsStandaloneBrowser = true;
    }

    onAuthStateChanged(auth, (user) => {
      cloudState.user = user || null;
      if (user) {
        cloudState.needsStandaloneBrowser = false;
        cloudState.error = '';
      }
      startSubscription(user);
    });
  } catch (_) {
    cloudState.available = false;
  }
  notify();
  return getState();
}

async function signIn() {
  if (!auth) throw new Error('Cloud sync is not configured.');

  const standaloneUrl = new URL(window.location.href);
  if (standaloneUrl.hostname === '127.0.0.1') {
    standaloneUrl.hostname = 'localhost';
    window.location.replace(standaloneUrl.toString());
    return null;
  }

  cloudState.standaloneUrl = standaloneUrl.toString();
  cloudState.error = '';
  try {
    const provider = new GoogleAuthProvider();
    const cred = await signInWithPopup(auth, provider);
    cloudState.needsStandaloneBrowser = false;
    notify();
    return cred.user;
  } catch (err) {
    const code = err && err.code ? err.code : '';
    if (
      code === 'auth/popup-blocked' ||
      code === 'auth/popup-closed-by-user' ||
      code === 'auth/cancelled-popup-request' ||
      code === 'auth/unauthorized-domain'
    ) {
      cloudState.needsStandaloneBrowser = true;
    }
    cloudState.error = err && err.message ? err.message : 'Google Sign-In failed.';
    notify();
    throw err;
  }
}

async function signOut() {
  if (!auth) return;
  await fbSignOut(auth);
  cloudState.error = '';
  notify();
}

async function saveRelease({ bandFile, trackKey, title, sunoUrl, status, takes, producedStyle, workingKeywords, notes }) {
  if (!auth || !db) throw new Error('Cloud sync is not configured.');
  if (!auth.currentUser) {
    const u = await signIn();
    if (!u) return null;
  }
  const user = auth.currentUser;
  const cleanFile = String(bandFile || '').trim();
  const cleanKey = String(trackKey || '').trim();
  const cleanTitle = String(title || '').replace(/[\x00-\x1f\x7f]/g, '').trim().slice(0, 200);
  const rawStatus = status === 'approved' ? 'approved' : 'generated';
  const cleanTakes = normalizeTakes(takes, sunoUrl, rawStatus);
  const cleanStatus = (rawStatus === 'approved' || cleanTakes.some((t) => t.status === 'approved')) ? 'approved' : 'generated';
  const cleanUrl = cleanTakes.length ? cleanTakes[0].sunoUrl : '';
  const cleanStyle = String(producedStyle || '').trim().slice(0, 1000);
  const cleanKeywords = normalizeKeywords(workingKeywords, cleanStyle);
  const cleanNotes = String(notes || '').replace(/[\x00-\x1f\x7f]/g, '').trim().slice(0, 500);

  if (!isValidBandFile(cleanFile)) {
    throw new Error('Invalid band filename.');
  }
  if (!TRACK_KEY_RE.test(cleanKey) || cleanKey.length > 100) throw new Error('Invalid track key.');
  if (!cleanUrl) throw new Error('Enter a valid http:// or https:// Suno URL.');

  await waitForInitialSnapshot(user.uid);

  const docId = await makeDocId(user.uid, cleanFile, cleanKey);
  const ref = doc(db, 'sunoReleases', docId);
  const existsLocally = docsById.has(docId);

  const mutableUpdate = {
    title: cleanTitle,
    sunoUrl: cleanUrl,
    status: cleanStatus,
    takes: cleanTakes.length > 1 ? cleanTakes : [],
    producedStyle: cleanStyle,
    workingKeywords: cleanKeywords,
    notes: cleanNotes,
    updatedAt: serverTimestamp(),
  };

  const createPayload = {
    ownerId: user.uid,
    bandFile: cleanFile,
    trackKey: cleanKey,
    ...mutableUpdate,
    createdAt: serverTimestamp(),
  };

  let opType = existsLocally ? OperationType.UPDATE : OperationType.CREATE;
  try {
    if (existsLocally) {
      try {
        await updateDoc(ref, mutableUpdate);
      } catch (err) {
        if (err && err.code === 'not-found') {
          opType = OperationType.CREATE;
          await setDoc(ref, createPayload);
        } else {
          throw err;
        }
      }
    } else {
      try {
        await setDoc(ref, createPayload);
      } catch (err) {
        if (err && err.code === 'permission-denied') {
          try {
            opType = OperationType.UPDATE;
            await updateDoc(ref, mutableUpdate);
          } catch (updateErr) {
            if (updateErr && updateErr.code === 'not-found') {
              opType = OperationType.CREATE;
              throw err;
            }
            throw updateErr;
          }
        } else {
          throw err;
        }
      }
    }
    cloudState.error = '';
    notify();
    return docId;
  } catch (err) {
    cloudState.error = 'Could not save track to Firestore. Check your sign-in status and input fields.';
    notify();
    handleFirestoreError(err, opType, 'sunoReleases/' + docId);
  }
}

async function deleteRelease(bandFile, trackKey) {
  if (!auth || !db) throw new Error('Cloud sync is not configured.');
  if (!auth.currentUser) throw new Error('Sign in with Google to remove cloud releases.');
  const cleanFile = String(bandFile || '').trim();
  const cleanKey = String(trackKey || '').trim();
  if (!isValidBandFile(cleanFile)) throw new Error('Invalid band filename.');
  if (!TRACK_KEY_RE.test(cleanKey) || cleanKey.length > 100) throw new Error('Invalid track key.');
  const user = auth.currentUser;
  const docId = await makeDocId(user.uid, cleanFile, cleanKey);
  try {
    await deleteDoc(doc(db, 'sunoReleases', docId));
    cloudState.error = '';
    notify();
    return true;
  } catch (err) {
    cloudState.error = 'Could not remove track from Firestore.';
    notify();
    handleFirestoreError(err, OperationType.DELETE, 'sunoReleases/' + docId);
  }
}

function onChange(cb) {
  if (typeof cb !== 'function') return () => {};
  listeners.push(cb);
  cb(getState());
  return () => { listeners = listeners.filter((x) => x !== cb); };
}

window.__FB_CLOUD__ = {
  init,
  signIn,
  signOut,
  saveRelease,
  deleteRelease,
  onChange,
  getState,
};

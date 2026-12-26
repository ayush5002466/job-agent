const RAW_BASE = "https://raw.githubusercontent.com/ayush5002466/job-agent/main";
const CDN_BASE = "https://cdn.jsdelivr.net/gh/ayush5002466/job-agent@main";
const API_RAW_BASE = "https://api.github.com/repos/ayush5002466/job-agent/contents";
const EXTENSION_JOBS_URL = `${RAW_BASE}/data/extension_jobs.json`;
const EXTENSION_JOBS_MIRRORS = [
  `${RAW_BASE}/data/extension_jobs.json`,
  `${CDN_BASE}/data/extension_jobs.json`,
  `${API_RAW_BASE}/data/extension_jobs.json?ref=main`,
];
const REMOTE_OVERRIDES_URL = `${RAW_BASE}/data/manual_overrides.json`;
const REMOTE_OVERRIDES_MIRRORS = [
  `${RAW_BASE}/data/manual_overrides.json`,
  `${CDN_BASE}/data/manual_overrides.json`,
  `${API_RAW_BASE}/data/manual_overrides.json?ref=main`,
];
const REMOTE_CONTACTS_URL = `${RAW_BASE}/data/manual_cold_contacts.json`;
const REMOTE_ANSWERS_URL = `${RAW_BASE}/data/answer_memory.json`;
const GITHUB_OVERRIDES_API =
  "https://api.github.com/repos/ayush5002466/job-agent/contents/data/manual_overrides.json";
const GITHUB_CONTACTS_API =
  "https://api.github.com/repos/ayush5002466/job-agent/contents/data/manual_cold_contacts.json";
const GITHUB_ANSWERS_API =
  "https://api.github.com/repos/ayush5002466/job-agent/contents/data/answer_memory.json";
const GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions";
const CACHE_TTL_MS = 5 * 60 * 1000;

const DELIVERY_STATUSES = [
  "QUEUED",
  "SENT_TO_GMAIL",
  "DELIVERY_PENDING",
  "TEMPORARY_DELIVERY_FAILURE",
  "DELIVERED",
  "PERMANENT_BOUNCE",
  "INVALID_ADDRESS",
  "SMTP_CONNECTION_REFUSED",
  "SMTP_TIMEOUT",
  "RATE_LIMITED",
  "UNKNOWN",
];

const PROTECTED_ADVANCED_STAGES = new Set([
  "ACKNOWLEDGED",
  "ASSESSMENT",
  "INTERVIEW",
  "OFFER",
]);

const SUBMITTED_LIKE_STAGES = new Set([
  "SUBMITTED",
  "ACKNOWLEDGED",
  "ASSESSMENT",
  "INTERVIEW",
  "OFFER",
]);

const ACTIVE_OUTREACH_STATUSES = new Set([
  "QUEUED",
  "SENT",
  "REPLIED",
  "SENT_TO_GMAIL",
  "DELIVERY_PENDING",
  "TEMPORARY_DELIVERY_FAILURE",
  "DELIVERED",
  "RATE_LIMITED",
]);

function normalizeOverrideEntry(rawVal) {
  if (!rawVal) return null;
  if (typeof rawVal === "string") {
    const status = rawVal.trim().toUpperCase();
    return status ? { status, updated_at: "", note: "", source: "sync", unsupported_fields: [] } : null;
  }
  if (typeof rawVal === "object") {
    const status = String(rawVal.status || "").trim().toUpperCase();
    if (!status) return null;
    return {
      status,
      updated_at: String(rawVal.updated_at || "").trim(),
      note: String(rawVal.note || "").trim(),
      source: String(rawVal.source || "extension").trim(),
      unsupported_fields: Array.isArray(rawVal.unsupported_fields) ? rawVal.unsupported_fields : [],
      form_report: rawVal.form_report && typeof rawVal.form_report === "object" ? rawVal.form_report : null,
    };
  }
  return null;
}

function parseIsoMs(ts) {
  if (!ts) return 0;
  const ms = Date.parse(String(ts));
  return Number.isFinite(ms) ? ms : 0;
}

function mergeOverrides(baseMap, incomingMap) {
  const merged = {};
  for (const map of [baseMap, incomingMap]) {
    if (!map || typeof map !== "object") continue;
    for (const [jid, rawVal] of Object.entries(map)) {
      const next = normalizeOverrideEntry(rawVal);
      if (!next) continue;
      const cur = normalizeOverrideEntry(merged[jid]);
      if (!cur) {
        merged[jid] = rawVal;
        continue;
      }
      const nextMs = parseIsoMs(next.updated_at);
      const curMs = parseIsoMs(cur.updated_at);
      if (nextMs && curMs) {
        if (nextMs >= curMs) merged[jid] = rawVal;
      } else if (nextMs && !curMs) {
        merged[jid] = rawVal;
      } else if (!nextMs && curMs) {
        continue;
      } else {
        merged[jid] = rawVal;
      }
    }
  }
  return merged;
}

function statusToCountKey(status) {
  if (status === "APPLY_ON_SITE") return "apply_yourself";
  if (status === "AWAITING_APPROVAL" || status === "DRAFTED") return "auto_queue";
  if (status === "NEEDS_MANUAL_CAPTCHA") return "needs_captcha";
  if (status === "UNSUPPORTED_FORM" || status === "NEEDS_MANUAL_ACTION") return "unsupported_form";
  if (status === "SUBMITTED") return "submitted";
  if (status === "ACKNOWLEDGED") return "acknowledged";
  if (status === "ASSESSMENT") return "assessment";
  if (status === "INTERVIEW") return "interview";
  if (status === "OFFER") return "offer";
  return null;
}

function applyOverridesToData(rawData, overrides, pendingContacts = []) {
  const data = rawData
    ? JSON.parse(JSON.stringify(rawData))
    : { counts: {}, jobs: [], submitted_urls: [], email_health: {}, outreach_registry: {} };
  data.counts = data.counts || {};
  data.jobs = Array.isArray(data.jobs) ? data.jobs : [];
  data.submitted_urls = Array.isArray(data.submitted_urls) ? data.submitted_urls : [];
  data.outreach_registry = data.outreach_registry || { emails: {}, active_domains: [], optouts: [] };
  data.outreach_registry.emails = data.outreach_registry.emails || {};
  data.outreach_registry.active_domains = Array.isArray(data.outreach_registry.active_domains)
    ? data.outreach_registry.active_domains
    : [];
  data.outreach_registry.optouts = Array.isArray(data.outreach_registry.optouts)
    ? data.outreach_registry.optouts
    : [];

  if (overrides && typeof overrides === "object") {
    const subSet = new Set(data.submitted_urls);
    for (const job of data.jobs) {
      const entry = normalizeOverrideEntry(overrides[job.job_id]);
      if (!entry || entry.status === job.status) continue;
      if (PROTECTED_ADVANCED_STAGES.has(job.status)) {
        const entryMs = parseIsoMs(entry.updated_at);
        const jobMs = parseIsoMs(job.updated_at);
        if (!(entryMs && jobMs && entryMs > jobMs)) continue;
      }
      if (
        job.status === "SUBMITTED" &&
        ["APPLY_ON_SITE", "NEEDS_MANUAL_CAPTCHA", "UNSUPPORTED_FORM", "NEEDS_MANUAL_ACTION"].includes(entry.status)
      ) {
        const entryMs = parseIsoMs(entry.updated_at);
        const jobMs = parseIsoMs(job.updated_at);
        if (!(entryMs && jobMs && entryMs > jobMs)) continue;
      }
      const oldKey = statusToCountKey(job.status);
      const nextKey = statusToCountKey(entry.status);
      if (oldKey && typeof data.counts[oldKey] === "number" && data.counts[oldKey] > 0) {
        data.counts[oldKey] -= 1;
      }
      if (nextKey) {
        data.counts[nextKey] = Number(data.counts[nextKey] || 0) + 1;
      }
      job.status = entry.status;
      if (entry.updated_at) job.updated_at = entry.updated_at;
      if (entry.note) job.manual_note = entry.note;
      if (SUBMITTED_LIKE_STAGES.has(entry.status) && job.url) {
        subSet.add(String(job.url).split("#")[0].replace(/\/+$/, "").toLowerCase());
      }
    }
    data.submitted_urls = Array.from(subSet);
  }

  for (const pc of pendingContacts || []) {
    const em = String(pc.email || "").trim().toLowerCase();
    const dom = em.includes("@") ? em.split("@")[1] : "";
    if (!em || !dom) continue;
    if (!data.outreach_registry.emails[em]) {
      data.outreach_registry.emails[em] = {
        status: "QUEUED",
        delivery_status: "QUEUED",
        company: pc.company || "",
        retry_count: 0,
        next_retry_at: "",
        error: "Queued locally (pending GitHub sync)",
      };
    }
    if (!data.outreach_registry.active_domains.includes(dom)) {
      data.outreach_registry.active_domains.push(dom);
    }
  }
  return data;
}

async function fetchJsonWithMirrors(urls, now, token = "") {
  let lastErr = null;
  let lastStatus = 0;
  for (const base of urls) {
    const isApi = base.startsWith(API_RAW_BASE);
    const sep = base.includes("?") ? "&" : "?";
    const url = isApi ? base : `${base}${sep}t=${now}`;
    const headers = isApi
      ? { Accept: "application/vnd.github.raw+json", ...(token ? { Authorization: `Bearer ${token}` } : {}) }
      : {};
    try {
      const resp = await fetch(url, { cache: "no-store", headers });
      if (resp.ok) {
        const json = await resp.json();
        return { ok: true, data: json };
      }
      lastStatus = resp.status;
    } catch (err) {
      lastErr = err;
    }
  }
  return { ok: false, status: lastStatus, error: lastErr };
}

async function fetchRemoteOverrides(now, token = "") {
  const res = await fetchJsonWithMirrors(REMOTE_OVERRIDES_MIRRORS, now, token);
  if (res.ok && res.data && typeof res.data === "object" && !Array.isArray(res.data)) {
    return res.data;
  }
  return {};
}

function buildSyncState(baseData, extras = {}) {
  const backendMeta = baseData?.backend_meta || {};
  const emailHealth = baseData?.email_health || {};
  return {
    connected: Boolean(extras.connected),
    lastSyncAt: extras.lastSyncAt || "",
    lastPushAt: extras.lastPushAt || "",
    lastError: extras.lastError || "",
    pendingCount: Number(extras.pendingCount || 0),
    pendingOverridesCount: Number(extras.pendingOverridesCount || 0),
    pendingContactsCount: Number(extras.pendingContactsCount || 0),
    backendExportedAt: backendMeta.exported_at || "",
    backendRunStatus: backendMeta.last_run_status || "UNKNOWN",
    backendRunAt: backendMeta.last_run_at || "",
    senderStatus: emailHealth.sender_status || "UNKNOWN",
    senderDetail: emailHealth.sender_detail || "",
  };
}

function utf8ToBase64(text) {
  const bytes = new TextEncoder().encode(text);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}

function base64ToUtf8(b64) {
  const bin = atob((b64 || "").replace(/\s+/g, ""));
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new TextDecoder().decode(bytes);
}

async function pushOverridesMapToGitHub(pendingMap, token) {
  if (!token || !pendingMap || !Object.keys(pendingMap).length) {
    return { synced: true, flushed: 0 };
  }
  const headers = {
    Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github+json",
    "Content-Type": "application/json",
  };
  for (let attempt = 0; attempt < 3; attempt++) {
    let sha = null;
    let remoteMap = {};
    const getResp = await fetch(`${GITHUB_OVERRIDES_API}?ref=main&t=${Date.now()}`, {
      headers,
      cache: "no-store",
    });
    if (getResp.ok) {
      const info = await getResp.json();
      sha = info.sha || null;
      if (info.content) {
        try {
          const decoded = JSON.parse(base64ToUtf8(info.content));
          if (decoded && typeof decoded === "object" && !Array.isArray(decoded)) remoteMap = decoded;
        } catch (_) {}
      }
    } else if (getResp.status !== 404) {
      return { synced: false, error: `GitHub GET ${getResp.status}` };
    }

    const merged = mergeOverrides(remoteMap, pendingMap);
    const keys = Object.keys(pendingMap);
    const summaryLabel =
      keys.length === 1
        ? `${keys[0]} -> ${normalizeOverrideEntry(pendingMap[keys[0]])?.status || "UPDATED"}`
        : `${keys.length} extension status updates`;
    const payload = {
      message: `chore: sync ${summaryLabel} [skip ci]`,
      content: utf8ToBase64(JSON.stringify(merged, null, 2)),
      branch: "main",
    };
    if (sha) payload.sha = sha;

    const putResp = await fetch(GITHUB_OVERRIDES_API, {
      method: "PUT",
      headers,
      body: JSON.stringify(payload),
    });
    if (putResp.ok) {
      await chrome.storage.local.set({ remoteOverrides: merged });
      return { synced: true, flushed: keys.length, merged };
    }
    if (putResp.status !== 409) {
      return { synced: false, error: `GitHub PUT ${putResp.status}` };
    }
  }
  return { synced: false, error: "Conflict retrying GitHub overrides sync" };
}

async function pushContactsListToGitHub(pendingContacts, token) {
  if (!token || !Array.isArray(pendingContacts) || !pendingContacts.length) {
    return { synced: true, flushed: 0 };
  }
  const headers = {
    Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github+json",
    "Content-Type": "application/json",
  };
  for (let attempt = 0; attempt < 3; attempt++) {
    let sha = null;
    let remoteList = [];
    const getResp = await fetch(`${GITHUB_CONTACTS_API}?ref=main&t=${Date.now()}`, {
      headers,
      cache: "no-store",
    });
    if (getResp.ok) {
      const info = await getResp.json();
      sha = info.sha || null;
      if (info.content) {
        try {
          const decoded = JSON.parse(base64ToUtf8(info.content));
          if (Array.isArray(decoded)) remoteList = decoded;
        } catch (_) {}
      }
    } else if (getResp.status !== 404) {
      return { synced: false, error: `GitHub Contacts GET ${getResp.status}` };
    }

    const byEmail = {};
    for (const item of remoteList) {
      if (item && typeof item === "object" && item.email) {
        byEmail[String(item.email).trim().toLowerCase()] = item;
      }
    }
    let added = 0;
    for (const item of pendingContacts) {
      const em = String(item?.email || "").trim().toLowerCase();
      if (!em || byEmail[em]) continue;
      byEmail[em] = item;
      added += 1;
    }
    const nextList = Object.values(byEmail);
    const payload = {
      message: `chore: queue ${added || pendingContacts.length} outreach contact(s) from extension [skip ci]`,
      content: utf8ToBase64(JSON.stringify(nextList, null, 2)),
      branch: "main",
    };
    if (sha) payload.sha = sha;

    const putResp = await fetch(GITHUB_CONTACTS_API, {
      method: "PUT",
      headers,
      body: JSON.stringify(payload),
    });
    if (putResp.ok) {
      return { synced: true, flushed: pendingContacts.length };
    }
    if (putResp.status !== 409) {
      return { synced: false, error: `GitHub Contacts PUT ${putResp.status}` };
    }
  }
  return { synced: false, error: "Conflict retrying GitHub contacts sync" };
}

async function pushAnswerMemoryToGitHub(pendingAnswers, token) {
  if (!token || !pendingAnswers || !Object.keys(pendingAnswers).length) {
    return { synced: true, flushed: 0 };
  }
  const headers = {
    Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github+json",
    "Content-Type": "application/json",
  };
  for (let attempt = 0; attempt < 3; attempt++) {
    let sha = null;
    let remoteMap = {};
    const getResp = await fetch(`${GITHUB_ANSWERS_API}?ref=main&t=${Date.now()}`, { headers, cache: "no-store" });
    if (getResp.ok) {
      const info = await getResp.json();
      sha = info.sha || null;
      if (info.content) {
        try {
          const arr = JSON.parse(base64ToUtf8(info.content));
          if (Array.isArray(arr)) {
            for (const item of arr) {
              if (item?.answer_key) remoteMap[item.answer_key] = item;
            }
          }
        } catch (_) {}
      }
    } else if (getResp.status !== 404) {
      return { synced: false, error: `GitHub Answers GET ${getResp.status}` };
    }

    const merged = { ...remoteMap, ...pendingAnswers };
    const nextList = Object.values(merged);
    const payload = {
      message: `chore: sync ${Object.keys(pendingAnswers).length} verified application answer(s) [skip ci]`,
      content: utf8ToBase64(JSON.stringify(nextList, null, 2)),
      branch: "main",
    };
    if (sha) payload.sha = sha;

    const putResp = await fetch(GITHUB_ANSWERS_API, {
      method: "PUT",
      headers,
      body: JSON.stringify(payload),
    });
    if (putResp.ok) return { synced: true, flushed: Object.keys(pendingAnswers).length };
    if (putResp.status !== 409) return { synced: false, error: `GitHub Answers PUT ${putResp.status}` };
  }
  return { synced: false, error: "Conflict retrying GitHub answers sync" };
}

async function flushPendingQueue(tokenOverride = "") {
  const stored = await chrome.storage.local.get([
    "pendingOverrides",
    "pendingContacts",
    "pendingAnswerMemory",
    "githubToken",
    "syncState",
    "jobAgentData",
  ]);
  const token = String(tokenOverride || stored.githubToken || "").trim();
  const pendingOverrides = { ...(stored.pendingOverrides || {}) };
  const pendingContacts = Array.isArray(stored.pendingContacts) ? [...stored.pendingContacts] : [];
  const pendingAnswers = { ...(stored.pendingAnswerMemory || {}) };
  const totalPending = Object.keys(pendingOverrides).length + pendingContacts.length + Object.keys(pendingAnswers).length;
  const prevState = stored.syncState || {};

  if (!totalPending) {
    return {
      ok: true,
      flushed: 0,
      syncState: buildSyncState(stored.jobAgentData, { ...prevState, pendingCount: 0, pendingOverridesCount: 0, pendingContactsCount: 0 }),
    };
  }
  if (!token) {
    const syncState = buildSyncState(stored.jobAgentData, {
      ...prevState,
      lastError: "Saved locally — add GitHub PAT in popup to flush pending updates.",
      pendingCount: totalPending,
      pendingOverridesCount: Object.keys(pendingOverrides).length,
      pendingContactsCount: pendingContacts.length,
    });
    await chrome.storage.local.set({ syncState });
    return { ok: false, flushed: 0, error: syncState.lastError, syncState };
  }

  let flushed = 0;
  let lastError = "";
  let nextPendingOv = pendingOverrides;
  let nextPendingCt = pendingContacts;
  let nextPendingAns = pendingAnswers;

  if (Object.keys(pendingOverrides).length) {
    try {
      const ovRes = await pushOverridesMapToGitHub(pendingOverrides, token);
      if (ovRes.synced) {
        flushed += ovRes.flushed || Object.keys(pendingOverrides).length;
        nextPendingOv = {};
      } else {
        lastError = ovRes.error || "Failed to sync overrides";
      }
    } catch (err) {
      lastError = `Offline / network error: ${String(err).slice(0, 120)}`;
    }
  }

  if (pendingContacts.length) {
    try {
      const ctRes = await pushContactsListToGitHub(pendingContacts, token);
      if (ctRes.synced) {
        flushed += ctRes.flushed || pendingContacts.length;
        nextPendingCt = [];
      } else {
        lastError = lastError || ctRes.error || "Failed to sync contacts";
      }
    } catch (err) {
      lastError = lastError || `Offline / network error: ${String(err).slice(0, 120)}`;
    }
  }

  if (Object.keys(pendingAnswers).length) {
    try {
      const anRes = await pushAnswerMemoryToGitHub(pendingAnswers, token);
      if (anRes.synced) {
        flushed += anRes.flushed || Object.keys(pendingAnswers).length;
        nextPendingAns = {};
      } else {
        lastError = lastError || anRes.error || "Failed to sync answer memory";
      }
    } catch (err) {
      lastError = lastError || `Offline / network error: ${String(err).slice(0, 120)}`;
    }
  }

  const remaining = Object.keys(nextPendingOv).length + nextPendingCt.length + Object.keys(nextPendingAns).length;
  const nowIso = new Date().toISOString();
  const syncState = buildSyncState(stored.jobAgentData, {
    ...prevState,
    connected: !lastError,
    lastPushAt: flushed ? nowIso : prevState.lastPushAt || "",
    lastError,
    pendingCount: remaining,
    pendingOverridesCount: Object.keys(nextPendingOv).length,
    pendingContactsCount: nextPendingCt.length,
  });
  await chrome.storage.local.set({
    pendingOverrides: nextPendingOv,
    pendingContacts: nextPendingCt,
    pendingAnswerMemory: nextPendingAns,
    syncState,
  });
  return { ok: remaining === 0, flushed, error: lastError, syncState };
}

async function fetchExtensionJobs(force = false) {
  const stored = await chrome.storage.local.get([
    "jobAgentData",
    "jobAgentFetchedAt",
    "localOverrides",
    "pendingOverrides",
    "pendingContacts",
    "githubToken",
    "syncState",
  ]);
  const now = Date.now();
  let localOv = stored.localOverrides || {};
  let pendingOv = stored.pendingOverrides || {};
  let pendingCt = Array.isArray(stored.pendingContacts) ? stored.pendingContacts : [];
  let syncState = stored.syncState || buildSyncState(stored.jobAgentData, {});

  if (
    !force &&
    stored.jobAgentData &&
    stored.jobAgentFetchedAt &&
    now - stored.jobAgentFetchedAt < CACHE_TTL_MS
  ) {
    const mergedOv = mergeOverrides(localOv, pendingOv);
    const data = applyOverridesToData(stored.jobAgentData, mergedOv, pendingCt);
    return { data, syncState };
  }

  // Opportunistically flush pending offline queue when reconnecting or forced syncing
  if ((Object.keys(pendingOv).length || pendingCt.length) && (stored.githubToken || "").trim()) {
    const flushRes = await flushPendingQueue(stored.githubToken);
    syncState = flushRes.syncState;
    const updatedStored = await chrome.storage.local.get(["pendingOverrides", "pendingContacts"]);
    pendingOv = updatedStored.pendingOverrides || {};
    pendingCt = Array.isArray(updatedStored.pendingContacts) ? updatedStored.pendingContacts : [];
  }

  try {
    const token = String(stored.githubToken || "").trim();
    const [jobsRes, remoteOv] = await Promise.all([
      fetchJsonWithMirrors(EXTENSION_JOBS_MIRRORS, now, token),
      fetchRemoteOverrides(now, token),
    ]);
    if (jobsRes.ok && jobsRes.data) {
      const baseData = jobsRes.data;
      const mergedOverrides = mergeOverrides(remoteOv, mergeOverrides(localOv, pendingOv));
      const syncedData = applyOverridesToData(baseData, mergedOverrides, pendingCt);
      const pendingCount = Object.keys(pendingOv).length + pendingCt.length;
      syncState = buildSyncState(syncedData, {
        ...syncState,
        connected: true,
        lastSyncAt: new Date(now).toISOString(),
        lastError: pendingCount ? syncState.lastError : "",
        pendingCount,
        pendingOverridesCount: Object.keys(pendingOv).length,
        pendingContactsCount: pendingCt.length,
      });
      await chrome.storage.local.set({
        jobAgentData: syncedData,
        jobAgentFetchedAt: now,
        remoteOverrides: remoteOv,
        localOverrides: mergedOverrides,
        syncState,
      });
      return { data: syncedData, syncState };
    }
    const errTxt = jobsRes.status
      ? `Backend fetch HTTP ${jobsRes.status}`
      : `Offline or unreachable (${String(jobsRes.error || "Network error").slice(0, 90)})`;
    syncState = buildSyncState(stored.jobAgentData, {
      ...syncState,
      connected: false,
      lastError: errTxt,
      pendingCount: Object.keys(pendingOv).length + pendingCt.length,
      pendingOverridesCount: Object.keys(pendingOv).length,
      pendingContactsCount: pendingCt.length,
    });
  } catch (err) {
    syncState = buildSyncState(stored.jobAgentData, {
      ...syncState,
      connected: false,
      lastError: `Offline or unreachable (${String(err).slice(0, 90)})`,
      pendingCount: Object.keys(pendingOv).length + pendingCt.length,
      pendingOverridesCount: Object.keys(pendingOv).length,
      pendingContactsCount: pendingCt.length,
    });
  }
  await chrome.storage.local.set({ syncState });
  const mergedOv = mergeOverrides(localOv, pendingOv);
  return {
    data: applyOverridesToData(stored.jobAgentData || { counts: {}, jobs: [] }, mergedOv, pendingCt),
    syncState,
  };
}

async function setJobStatus(jobId, status, extra = {}) {
  if (!jobId || !status) return { ok: false, error: "Missing jobId/status" };
  const stored = await chrome.storage.local.get([
    "localOverrides",
    "pendingOverrides",
    "pendingContacts",
    "jobAgentData",
    "githubToken",
    "syncState",
  ]);
  const tsNow = new Date().toISOString();
  const entry = {
    status: String(status).trim().toUpperCase(),
    updated_at: tsNow,
    source: "extension",
    note: String(extra.note || "").slice(0, 220),
    unsupported_fields: Array.isArray(extra.unsupported_fields) ? extra.unsupported_fields.slice(0, 10) : [],
    form_report: extra.form_report && typeof extra.form_report === "object" ? extra.form_report : undefined,
  };

  const localOv = mergeOverrides(stored.localOverrides || {}, { [jobId]: entry });
  const pendingOv = mergeOverrides(stored.pendingOverrides || {}, { [jobId]: entry });
  const pendingCt = Array.isArray(stored.pendingContacts) ? stored.pendingContacts : [];
  const nextData = applyOverridesToData(stored.jobAgentData || { counts: {}, jobs: [] }, localOv, pendingCt);

  await chrome.storage.local.set({
    localOverrides: localOv,
    pendingOverrides: pendingOv,
    jobAgentData: nextData,
  });

  const token = (stored.githubToken || "").trim();
  if (!token) {
    const syncState = buildSyncState(nextData, {
      ...(stored.syncState || {}),
      lastError: "Saved locally — add GitHub PAT in popup for cross-device sync.",
      pendingCount: Object.keys(pendingOv).length + pendingCt.length,
      pendingOverridesCount: Object.keys(pendingOv).length,
      pendingContactsCount: pendingCt.length,
    });
    await chrome.storage.local.set({ syncState });
    return { ok: true, synced: false, queued: true, error: syncState.lastError, data: nextData, syncState };
  }

  const flushRes = await flushPendingQueue(token);
  return {
    ok: true,
    synced: flushRes.ok,
    queued: !flushRes.ok,
    error: flushRes.error || "",
    data: nextData,
    syncState: flushRes.syncState,
  };
}

function checkOutreachDuplicate(data, email, pendingContacts = []) {
  const em = String(email || "").trim().toLowerCase();
  if (!em || !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(em)) {
    return { blocked: true, reason: "Invalid email format." };
  }
  const dom = em.split("@")[1];
  const reg = data?.outreach_registry || {};
  const optouts = Array.isArray(reg.optouts) ? reg.optouts : [];
  if (optouts.includes(em) || optouts.includes(dom)) {
    return { blocked: true, reason: `${em} / @${dom} is opted out / suppressed.` };
  }
  const existingEmail = reg.emails?.[em];
  if (existingEmail && ACTIVE_OUTREACH_STATUSES.has(existingEmail.delivery_status || existingEmail.status)) {
    const ds = existingEmail.delivery_status || existingEmail.status;
    return {
      blocked: true,
      reason: `Duplicate prevented: ${em} is already ${ds} in CareerOS.`,
    };
  }
  const activeDomains = Array.isArray(reg.active_domains) ? reg.active_domains : [];
  if (activeDomains.includes(dom)) {
    return {
      blocked: true,
      reason: `Duplicate prevented: @${dom} already has an active/pending outreach email.`,
    };
  }
  if (
    (pendingContacts || []).some((c) => {
      const ce = String(c?.email || "").trim().toLowerCase();
      return ce === em || ce.endsWith(`@${dom}`);
    })
  ) {
    return {
      blocked: true,
      reason: `Duplicate prevented: @${dom} is already queued locally for sync.`,
    };
  }
  return { blocked: false, email: em, domain: dom };
}

async function queueOutreachContact(payload) {
  const stored = await chrome.storage.local.get([
    "jobAgentData",
    "pendingContacts",
    "pendingOverrides",
    "githubToken",
    "syncState",
  ]);
  const data = stored.jobAgentData || { counts: {}, jobs: [], outreach_registry: { emails: {}, active_domains: [], optouts: [] } };
  const pendingCt = Array.isArray(stored.pendingContacts) ? [...stored.pendingContacts] : [];
  const pendingOv = stored.pendingOverrides || {};

  const check = checkOutreachDuplicate(data, payload?.email, pendingCt);
  if (check.blocked) {
    return { ok: false, duplicate: true, error: check.reason, data, syncState: stored.syncState };
  }

  const contact = {
    email: check.email,
    company: String(payload?.company || check.domain.split(".")[0]).trim(),
    role_focus: String(payload?.role_focus || "Hiring Manager / Warm Referral").trim().slice(0, 160),
    source: "Extension Manual Outreach",
    source_url: String(payload?.source_url || "").trim().slice(0, 300),
    updated_at: new Date().toISOString(),
  };
  pendingCt.push(contact);
  const nextData = applyOverridesToData(data, stored.localOverrides || {}, pendingCt);
  await chrome.storage.local.set({ pendingContacts: pendingCt, jobAgentData: nextData });

  const token = String(stored.githubToken || "").trim();
  if (!token) {
    const syncState = buildSyncState(nextData, {
      ...(stored.syncState || {}),
      pendingCount: Object.keys(pendingOv).length + pendingCt.length,
      pendingOverridesCount: Object.keys(pendingOv).length,
      pendingContactsCount: pendingCt.length,
      lastError: "Outreach queued locally — add GitHub PAT in popup to sync.",
    });
    await chrome.storage.local.set({ syncState });
    return {
      ok: true,
      synced: false,
      queued: true,
      message: `Queued ${check.email} locally (will sync when GitHub PAT is set).`,
      data: nextData,
      syncState,
    };
  }

  const flushRes = await flushPendingQueue(token);
  return {
    ok: true,
    synced: flushRes.ok,
    queued: !flushRes.ok,
    message: flushRes.ok
      ? `Queued ${check.email} & synced to CareerOS 24×7 outreach!`
      : `Queued ${check.email} locally (${flushRes.error || "retry scheduled"}).`,
    error: flushRes.error || "",
    data: nextData,
    syncState: flushRes.syncState,
  };
}

async function generateAiAnswerWithGroq(payload) {
  const { groqApiKey } = await chrome.storage.local.get(["groqApiKey"]);
  const key = String(groqApiKey || "").trim();
  if (!key) return { ok: false, reason: "no_groq_key" };

  const prompt = [
    "Answer this job application question concisely and truthfully in first-person English (under 90 words).",
    "RULES: Only use facts from CANDIDATE_SUMMARY. Never invent past jobs, years of experience, or GPA.",
    "CANDIDATE_SUMMARY: " + JSON.stringify(payload.profileSummary || {}),
    `COMPANY: ${payload.company || "Company"}`,
    `ROLE: ${payload.jobTitle || "Engineering Role"}`,
    `JOB_DESCRIPTION_EXCERPT: ${String(payload.jobDescription || "").slice(0, 900)}`,
    `QUESTION: ${payload.question || ""}`,
    payload.options?.length ? `AVAILABLE_OPTIONS: ${JSON.stringify(payload.options)}` : "",
    "Return JSON: {\"answer\": \"your truthful answer\"}",
  ].filter(Boolean).join("\n");

  for (const model of ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]) {
    try {
      const resp = await fetch(GROQ_CHAT_URL, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${key}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          model,
          messages: [{ role: "user", content: prompt }],
          response_format: { type: "json_object" },
          temperature: 0.2,
          max_tokens: 220,
        }),
      });
      if (!resp.ok) continue;
      const data = await resp.json();
      const raw = data?.choices?.[0]?.message?.content || "";
      const parsed = JSON.parse(raw);
      if (parsed?.answer) return { ok: true, answer: String(parsed.answer).trim(), source: `groq:${model}` };
    } catch (_) {}
  }
  return { ok: false, reason: "groq_failed" };
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg?.type === "GET_JOB_DATA") {
    fetchExtensionJobs(Boolean(msg.force))
      .then((res) => sendResponse({ ok: true, data: res.data, syncState: res.syncState }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg?.type === "GET_SYNC_STATE") {
    chrome.storage.local
      .get(["syncState"])
      .then((res) => sendResponse({ ok: true, syncState: res.syncState || {} }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg?.type === "SET_JOB_STATUS") {
    setJobStatus(msg.jobId, msg.status, {
      note: msg.note,
      unsupported_fields: msg.unsupported_fields,
      form_report: msg.form_report,
    })
      .then((res) => sendResponse(res))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg?.type === "FLUSH_SYNC_QUEUE") {
    flushPendingQueue()
      .then(async (res) => {
        const fetched = await fetchExtensionJobs(true);
        sendResponse({
          ok: res.ok,
          flushed: res.flushed,
          error: res.error,
          data: fetched.data,
          syncState: fetched.syncState,
        });
      })
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg?.type === "QUEUE_OUTREACH_CONTACT") {
    queueOutreachContact(msg.contact)
      .then((res) => sendResponse(res))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg?.type === "SAVE_ANSWER_MEMORY") {
    (async () => {
      const rec = msg.record;
      if (!rec?.answer_key) return sendResponse({ ok: false, error: "Invalid record" });
      const st = await chrome.storage.local.get(["pendingAnswerMemory", "githubToken"]);
      const nextPend = { ...(st.pendingAnswerMemory || {}), [rec.answer_key]: rec };
      await chrome.storage.local.set({ pendingAnswerMemory: nextPend });
      if ((st.githubToken || "").trim()) {
        await flushPendingQueue(st.githubToken);
      }
      sendResponse({ ok: true });
    })().catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg?.type === "SAVE_FORM_REPORT") {
    (async () => {
      const tabKey = String(sender?.tab?.id || "last");
      const report = msg.report;
      await chrome.storage.local.set({ lastFormReport: report, [`formReport_${tabKey}`]: report });
      sendResponse({ ok: true });
    })().catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg?.type === "GET_LAST_FORM_REPORT") {
    (async () => {
      const tabKey = String(msg.tabId || "last");
      const st = await chrome.storage.local.get([`formReport_${tabKey}`, "lastFormReport"]);
      sendResponse({ ok: true, report: st[`formReport_${tabKey}`] || st.lastFormReport || null });
    })().catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg?.type === "GENERATE_AI_ANSWER") {
    generateAiAnswerWithGroq(msg.payload || {})
      .then((res) => sendResponse(res))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
});

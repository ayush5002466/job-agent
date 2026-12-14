const RAW_BASE = "https://raw.githubusercontent.com/ayush5002466/job-agent/main";
const EXTENSION_JOBS_URL = `${RAW_BASE}/data/extension_jobs.json`;
const REMOTE_OVERRIDES_URL = `${RAW_BASE}/data/manual_overrides.json`;
const GITHUB_OVERRIDES_API =
  "https://api.github.com/repos/ayush5002466/job-agent/contents/data/manual_overrides.json";
const CACHE_TTL_MS = 5 * 60 * 1000;

function statusToCountKey(status) {
  if (status === "APPLY_ON_SITE") return "apply_yourself";
  if (status === "AWAITING_APPROVAL" || status === "DRAFTED") return "auto_queue";
  if (status === "NEEDS_MANUAL_CAPTCHA") return "needs_captcha";
  if (status === "SUBMITTED") return "submitted";
  return null;
}

function applyOverridesToData(rawData, overrides) {
  const data = rawData ? JSON.parse(JSON.stringify(rawData)) : { counts: {}, jobs: [] };
  if (!overrides || typeof overrides !== "object") return data;
  data.counts = data.counts || {};
  for (const job of data.jobs || []) {
    const nextStatus = overrides[job.job_id];
    if (!nextStatus || nextStatus === job.status) continue;
    const oldKey = statusToCountKey(job.status);
    const nextKey = statusToCountKey(nextStatus);
    if (oldKey && typeof data.counts[oldKey] === "number" && data.counts[oldKey] > 0) {
      data.counts[oldKey] -= 1;
    }
    if (nextKey && typeof data.counts[nextKey] === "number") {
      data.counts[nextKey] += 1;
    }
    job.status = nextStatus;
  }
  return data;
}

async function fetchRemoteOverrides(now) {
  try {
    const r = await fetch(`${REMOTE_OVERRIDES_URL}?t=${now}`, { cache: "no-store" });
    if (r.ok) {
      const parsed = await r.json();
      if (parsed && typeof parsed === "object") return parsed;
    }
  } catch (_) {}
  return {};
}

async function fetchExtensionJobs(force = false) {
  const stored = await chrome.storage.local.get([
    "jobAgentData",
    "jobAgentFetchedAt",
    "localOverrides",
  ]);
  const now = Date.now();
  const localOv = stored.localOverrides || {};

  if (!force && stored.jobAgentData && stored.jobAgentFetchedAt && now - stored.jobAgentFetchedAt < CACHE_TTL_MS) {
    return applyOverridesToData(stored.jobAgentData, localOv);
  }
  try {
    const [jobsResp, remoteOv] = await Promise.all([
      fetch(`${EXTENSION_JOBS_URL}?t=${now}`, { cache: "no-store" }),
      fetchRemoteOverrides(now),
    ]);
    if (jobsResp.ok) {
      const baseData = await jobsResp.json();
      const mergedOverrides = { ...remoteOv, ...localOv };
      const syncedData = applyOverridesToData(baseData, mergedOverrides);
      await chrome.storage.local.set({
        jobAgentData: syncedData,
        jobAgentFetchedAt: now,
        remoteOverrides: remoteOv,
      });
      return syncedData;
    }
  } catch (_) {}
  return applyOverridesToData(stored.jobAgentData || { counts: {}, jobs: [] }, localOv);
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

async function pushOverrideToGitHub(jobId, status, token) {
  const headers = {
    Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github+json",
    "Content-Type": "application/json",
  };
  for (let attempt = 0; attempt < 2; attempt++) {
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
          if (decoded && typeof decoded === "object") remoteMap = decoded;
        } catch (_) {}
      }
    } else if (getResp.status !== 404) {
      return { synced: false, error: `GitHub GET ${getResp.status}` };
    }
    const merged = { ...remoteMap, [jobId]: status };
    const payload = {
      message: `chore: sync ${jobId} -> ${status} [skip ci]`,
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
      return { synced: true };
    }
    if (putResp.status !== 409) {
      return { synced: false, error: `GitHub PUT ${putResp.status}` };
    }
  }
  return { synced: false, error: "Conflict retrying GitHub sync" };
}

async function setJobStatus(jobId, status) {
  if (!jobId || !status) return { ok: false, error: "Missing jobId/status" };
  const stored = await chrome.storage.local.get(["localOverrides", "jobAgentData", "githubToken"]);
  const localOv = { ...(stored.localOverrides || {}), [jobId]: status };
  const nextData = applyOverridesToData(stored.jobAgentData || { counts: {}, jobs: [] }, localOv);
  await chrome.storage.local.set({ localOverrides: localOv, jobAgentData: nextData });

  const token = (stored.githubToken || "").trim();
  if (!token) {
    return { ok: true, synced: false, data: nextData };
  }
  try {
    const res = await pushOverrideToGitHub(jobId, status, token);
    return { ok: true, synced: res.synced, error: res.error, data: nextData };
  } catch (err) {
    return { ok: true, synced: false, error: String(err), data: nextData };
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type === "GET_JOB_DATA") {
    fetchExtensionJobs(Boolean(msg.force))
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg?.type === "SET_JOB_STATUS") {
    setJobStatus(msg.jobId, msg.status)
      .then((res) => sendResponse(res))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
});

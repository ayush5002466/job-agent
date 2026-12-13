const EXTENSION_JOBS_URL =
  "https://raw.githubusercontent.com/ayush5002466/job-agent/main/data/extension_jobs.json";
const CACHE_TTL_MS = 5 * 60 * 1000;

async function fetchExtensionJobs(force = false) {
  const cached = await chrome.storage.local.get(["jobAgentData", "jobAgentFetchedAt"]);
  const now = Date.now();
  if (!force && cached.jobAgentData && cached.jobAgentFetchedAt && now - cached.jobAgentFetchedAt < CACHE_TTL_MS) {
    return cached.jobAgentData;
  }
  try {
    const resp = await fetch(`${EXTENSION_JOBS_URL}?t=${now}`, { cache: "no-store" });
    if (resp.ok) {
      const data = await resp.json();
      await chrome.storage.local.set({ jobAgentData: data, jobAgentFetchedAt: now });
      return data;
    }
  } catch (err) {
    // Fall back to cached copy if offline or rate-limited
  }
  return cached.jobAgentData || { counts: {}, jobs: [] };
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type === "GET_JOB_DATA") {
    fetchExtensionJobs(Boolean(msg.force))
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
});

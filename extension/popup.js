const DASHBOARD_URL = "https://ayush-job-agent.streamlit.app";
let currentTabStatus = "APPLY_ON_SITE";
let loadedData = null;

function renderPopup() {
  const counts = loadedData?.counts || {};
  document.getElementById("c-apply").textContent = counts.apply_yourself ?? "-";
  document.getElementById("c-queue").textContent = counts.auto_queue ?? "-";
  document.getElementById("c-captcha").textContent = counts.needs_captcha ?? "-";
  document.getElementById("c-sent").textContent = counts.submitted ?? "-";

  const listEl = document.getElementById("job-list");
  listEl.textContent = "";

  const jobs = (loadedData?.jobs || []).filter((j) => j.status === currentTabStatus).slice(0, 40);
  if (!jobs.length) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent = "No jobs synced yet — click Sync after the next workflow run.";
    listEl.appendChild(empty);
    return;
  }

  for (const job of jobs) {
    const a = document.createElement("a");
    a.className = "item";
    a.href = job.url;
    a.target = "_blank";

    const titleDiv = document.createElement("div");
    titleDiv.className = "item-title";
    titleDiv.textContent = `${job.title} @ ${job.company}`;

    const metaDiv = document.createElement("div");
    metaDiv.className = "item-meta";
    const parts = [`Score: ${job.score ?? 0}`];
    if (job.freshness === "First 24h") parts.push("🔥 <24h");
    if (job.is_mnc) parts.push("MNC");
    if (job.outreach_status && job.outreach_status !== "NONE") parts.push(`✉️ ${job.outreach_status}`);
    metaDiv.textContent = parts.join(" · ");

    a.appendChild(titleDiv);
    a.appendChild(metaDiv);
    listEl.appendChild(a);
  }
}

function loadData(force = false) {
  chrome.runtime.sendMessage({ type: "GET_JOB_DATA", force }, (resp) => {
    if (resp?.ok) {
      loadedData = resp.data;
      renderPopup();
    }
  });
}

for (const btn of document.querySelectorAll(".tab")) {
  btn.addEventListener("click", () => {
    for (const b of document.querySelectorAll(".tab")) b.classList.remove("active");
    btn.classList.add("active");
    currentTabStatus = btn.dataset.st;
    renderPopup();
  });
}

document.getElementById("refresh-btn").addEventListener("click", () => loadData(true));
document.getElementById("open-dash-btn").addEventListener("click", () => {
  chrome.tabs.create({ url: DASHBOARD_URL });
});
document.getElementById("fill-tab-btn").addEventListener("click", async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab?.id) {
    chrome.tabs.sendMessage(tab.id, { type: "TRIGGER_FILL_FROM_POPUP" }, () => window.close());
  }
});

chrome.storage.local.get(["githubToken"], (res) => {
  const inp = document.getElementById("sync-token");
  const msg = document.getElementById("sync-token-msg");
  if (res?.githubToken) {
    inp.value = res.githubToken;
    msg.textContent = "Sync token saved on this browser.";
  } else {
    msg.textContent = "Optional: save your GitHub PAT here on both Laptop & Phone to sync Submitted marks live.";
  }
});

document.getElementById("save-token-btn").addEventListener("click", () => {
  const token = (document.getElementById("sync-token").value || "").trim();
  const msg = document.getElementById("sync-token-msg");
  chrome.storage.local.set({ githubToken: token }, () => {
    msg.textContent = token ? "Saved! Syncing status updates to GitHub." : "Token cleared.";
    loadData(true);
  });
});

loadData(false);

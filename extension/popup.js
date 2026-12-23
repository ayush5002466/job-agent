const DASHBOARD_URL = "https://ayush-job-agent.streamlit.app";
let currentTabStatus = "APPLY_ON_SITE";
let loadedData = null;
let loadedSyncState = null;

function formatShortTime(iso) {
  if (!iso) return "--";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(0, 16);
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function formatDeliveryLabel(ds) {
  const map = {
    QUEUED: "Email: Queued",
    SENT_TO_GMAIL: "Email: Accepted by Gmail",
    DELIVERY_PENDING: "Email: Delivery Pending",
    TEMPORARY_DELIVERY_FAILURE: "Email: Temp Failure (Retry)",
    DELIVERED: "Email: Confirmed Delivered",
    PERMANENT_BOUNCE: "Email: Permanent Bounce",
    INVALID_ADDRESS: "Email: Invalid Address",
    SMTP_CONNECTION_REFUSED: "Email: SMTP Refused",
    SMTP_TIMEOUT: "Email: SMTP Timeout",
    RATE_LIMITED: "Email: Rate Limited",
    UNKNOWN: "Email: Unknown",
  };
  return map[ds] || "";
}

function renderSyncTelemetry() {
  const s = loadedSyncState || {};
  const badgeEl = document.getElementById("conn-badge");
  const timeEl = document.getElementById("sync-time");
  const errEl = document.getElementById("sync-error-line");
  const flushBtn = document.getElementById("flush-btn");

  const pending = Number(s.pendingCount || 0);
  if (s.connected) {
    badgeEl.className = "dot-ok";
    badgeEl.textContent = pending > 0 ? `Backend Connected · ${pending} pending` : "Backend Connected";
  } else {
    badgeEl.className = "dot-warn";
    badgeEl.textContent = pending > 0 ? `Offline Cache · ${pending} pending` : "Offline / Cached";
  }

  const runTxt = s.backendRunStatus && s.backendRunStatus !== "UNKNOWN" ? `Run: ${s.backendRunStatus}` : "";
  timeEl.textContent = `Sync ${formatShortTime(s.lastSyncAt)}${runTxt ? ` · ${runTxt}` : ""}`;

  if (s.lastError) {
    errEl.style.display = "block";
    errEl.textContent = s.lastError;
  } else {
    errEl.style.display = "none";
    errEl.textContent = "";
  }

  if (pending > 0) {
    flushBtn.style.display = "inline-block";
    flushBtn.textContent = `Retry (${pending})`;
  } else {
    flushBtn.style.display = "none";
  }

  const eh = loadedData?.email_health || {};
  document.getElementById("e-accepted").textContent = eh.SENT_TO_GMAIL ?? eh.accepted_by_gmail ?? "-";
  document.getElementById("e-delivered").textContent = eh.DELIVERED ?? eh.confirmed_delivered ?? "-";
  document.getElementById("e-pending").textContent = eh.pending_or_retry ?? "-";
  document.getElementById("e-bounced").textContent = eh.bounced_or_invalid ?? "-";

  const shEl = document.getElementById("sender-health");
  const senderSt = eh.sender_status || s.senderStatus || "HEALTHY";
  shEl.textContent = `Sender: ${senderSt}`;
  shEl.style.color = senderSt === "HEALTHY" ? "#10b981" : "#f59e0b";

  const ri = loadedData?.recruiter_intel || {};
  const riEl = document.getElementById("recruiter-intel-line");
  if (riEl) {
    const hum = Number(ri.human_actionable_count || 0);
    const aut = Number(ri.automated_count || 0);
    riEl.textContent = hum > 0
      ? `💬 Recruiter Replies: ${hum} Human Actionable · ${aut} Automated (no action)`
      : `Recruiter Replies: 0 Human · ${aut} Automated (no action)`;
    riEl.style.color = hum > 0 ? "#10b981" : "#94a3b8";
  }
}

function renderPopup() {
  renderSyncTelemetry();

  const counts = loadedData?.counts || {};
  document.getElementById("c-apply").textContent = counts.apply_yourself ?? "-";
  document.getElementById("c-queue").textContent = counts.auto_queue ?? "-";
  document.getElementById("c-captcha").textContent = counts.needs_captcha ?? "-";
  document.getElementById("c-sent").textContent = counts.submitted ?? "-";

  const listEl = document.getElementById("job-list");
  listEl.textContent = "";

  const jobs = (loadedData?.jobs || [])
    .filter((j) => {
      if (currentTabStatus === "UNSUPPORTED_FORM") {
        return j.status === "UNSUPPORTED_FORM" || j.status === "NEEDS_MANUAL_ACTION";
      }
      if (currentTabStatus === "AWAITING_APPROVAL") {
        return j.status === "AWAITING_APPROVAL" || j.status === "DRAFTED";
      }
      return j.status === currentTabStatus;
    })
    .slice(0, 40);

  if (!jobs.length) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent = "No jobs synced in this stage yet — click Sync.";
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
    if (job.priority_tier) parts.unshift(job.priority_tier);
    if (job.freshness === "First 24h") parts.push("🔥 <24h");
    if (job.is_mnc) parts.push("MNC");
    const delivLabel = formatDeliveryLabel(job.delivery_status);
    if (delivLabel) parts.push(delivLabel);
    else if (job.outreach_status && job.outreach_status !== "NONE") parts.push(`✉️ ${job.outreach_status}`);
    if (job.recruiter_category) {
      parts.push(job.recruiter_is_human ? `💬 ${job.recruiter_category}` : `🤖 ${job.recruiter_category}`);
    }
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
      loadedSyncState = resp.syncState || loadedSyncState;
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
document.getElementById("flush-btn").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "FLUSH_SYNC_QUEUE" }, (resp) => {
    if (resp?.data) loadedData = resp.data;
    if (resp?.syncState) loadedSyncState = resp.syncState;
    renderPopup();
  });
});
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
    chrome.runtime.sendMessage({ type: "FLUSH_SYNC_QUEUE" }, () => loadData(true));
  });
});

loadData(false);

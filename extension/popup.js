const DASHBOARD_URL = "https://ayush-job-agent.streamlit.app";
let currentTabStatus = "APPLY_ON_SITE";
let loadedData = null;

function renderPopup() {
  const counts = loadedData?.counts || {};
  document.getElementById("c-apply").textContent = counts.apply_yourself ?? "-";
  document.getElementById("c-queue").textContent = counts.auto_queue ?? "-";
  document.getElementById("c-captcha").textContent = counts.needs_captcha ?? "-";
  document.getElementById("c-sent").textContent = counts.submitted ?? "-";

  const query = (document.getElementById("search-box").value || "").trim().toLowerCase();
  const listEl = document.getElementById("job-list");
  listEl.textContent = "";

  const jobs = (loadedData?.jobs || [])
    .filter((j) => j.status === currentTabStatus)
    .filter((j) => !query || `${j.title} ${j.company}`.toLowerCase().includes(query))
    .slice(0, 50);

  if (!jobs.length) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent = query
      ? "No matching jobs in this section."
      : "No jobs synced yet (push worker update & wait for next 15-min run, then click Sync).";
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
    metaDiv.textContent = `Score: ${job.score ?? 0}`;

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

function loadProfileForm() {
  chrome.runtime.sendMessage({ type: "GET_PROFILE" }, (resp) => {
    const p = resp?.profile || {};
    document.getElementById("pf-phone").value = p.phone || "";
    document.getElementById("pf-location").value = p.location || "";
    document.getElementById("pf-linkedin").value = p.linkedin || "";
    document.getElementById("pf-portfolio").value = p.portfolio || "";
    document.getElementById("pf-github").value = p.github || "";
    document.getElementById("pf-school").value = p.school || "";
    document.getElementById("pf-cover").value = p.defaultCoverLetter || "";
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

document.getElementById("search-box").addEventListener("input", renderPopup);
document.getElementById("refresh-btn").addEventListener("click", () => loadData(true));
document.getElementById("open-dash-btn").addEventListener("click", () => {
  chrome.tabs.create({ url: DASHBOARD_URL });
});

document.getElementById("profile-toggle").addEventListener("click", (e) => {
  const jobsPanel = document.getElementById("jobs-panel");
  const profPanel = document.getElementById("profile-panel");
  const showingProf = !profPanel.classList.contains("show");
  profPanel.classList.toggle("show", showingProf);
  jobsPanel.classList.toggle("show", !showingProf);
  e.target.classList.toggle("active", showingProf);
  if (showingProf) loadProfileForm();
});

document.getElementById("save-profile-btn").addEventListener("click", () => {
  const payload = {
    phone: document.getElementById("pf-phone").value.trim(),
    location: document.getElementById("pf-location").value.trim(),
    linkedin: document.getElementById("pf-linkedin").value.trim(),
    portfolio: document.getElementById("pf-portfolio").value.trim(),
    github: document.getElementById("pf-github").value.trim(),
    school: document.getElementById("pf-school").value.trim(),
    defaultCoverLetter: document.getElementById("pf-cover").value.trim(),
  };
  chrome.runtime.sendMessage({ type: "SAVE_PROFILE", profile: payload }, (resp) => {
    const msg = document.getElementById("save-msg");
    msg.textContent = resp?.ok ? "Saved! Click Fill on any tab to use updated values." : "Save failed.";
    setTimeout(() => (msg.textContent = ""), 2500);
  });
});

document.getElementById("fill-tab-btn").addEventListener("click", async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab?.id) {
    chrome.tabs.sendMessage(tab.id, { type: "TRIGGER_FILL_FROM_POPUP" }, () => {
      window.close();
    });
  }
});

loadData(false);

const DASHBOARD_URL = "https://ayush-job-agent.streamlit.app";
const HR_SHEET_URL = "https://docs.google.com/spreadsheets/d/1l-_oPYkww68l_Gookk0rC1Do472LA5dFzJZCenYPUPY/edit";
let currentTabStatus = "APPLY_ON_SITE";
let loadedData = null;
let loadedSyncState = null;
let currentReport = null;
let currentProfile = null;

function setOpStatus(msg) {
  const el = document.getElementById("op-status");
  if (el) el.textContent = msg;
}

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

function renderReportUI(report, openReviewOnAnalyse = false) {
  currentReport = report || null;
  document.getElementById("cur-company").textContent = report?.company || "No application form";
  document.getElementById("cur-title").textContent = report?.jobTitle || "Open a job page";
  document.getElementById("cur-platform").textContent = report?.platform || "--";
  if (report) {
    const done = Number(report.filledCount || 0) + Number(report.alreadyFilledCount || 0);
    const optCnt = Number(report.optionalUnansweredCount || 0);
    const revCnt = Number(report.manualReviewCount || report.needsReviewCount || 0);
    const reqLeft = Number(report.unresolvedRequiredCount || 0);
    document.getElementById("cur-fields").textContent = `${report.totalDetected || 0} det · ${done} filled`;
    document.getElementById("cur-opt-rev").textContent = `Opt: ${optCnt} · Rev: ${revCnt} · Unk: ${report.unknownCount || 0}`;
    document.getElementById("cur-req-status").textContent = `ReqLeft: ${reqLeft} · ${report.validationStatus || "--"}`;
    document.getElementById("cur-resume").textContent = report.resumeStatus || "--";
    document.getElementById("cur-pct").textContent = `${report.completionPercent || 0}%`;
    document.getElementById("prog-fill").style.width = `${Math.min(100, Number(report.completionPercent || 0))}%`;
    setOpStatus(
      `Status: ${report.validationStatus} · Filled ${done}/${report.totalDetected} · Optional: ${optCnt} · Manual review: ${revCnt} · Req unanswered: ${reqLeft} · Resume: ${report.resumeStatus}`
    );
    if (openReviewOnAnalyse) {
      renderReviewQuestions(true);
    }
  }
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
      ? `💬 Recruiter Replies: ${hum} Human Actionable · ${aut} Automated`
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
    empty.textContent = "No jobs synced in this stage yet — click Sync with CareerOS.";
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
    metaDiv.textContent = parts.join(" · ");

    a.appendChild(titleDiv);
    a.appendChild(metaDiv);
    listEl.appendChild(a);
  }
}

async function sendToActiveTab(message) {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id) return null;
  return new Promise((resolve) => {
    chrome.tabs.sendMessage(tab.id, message, (resp) => {
      if (chrome.runtime.lastError) return resolve(null);
      resolve(resp || null);
    });
  });
}

function renderReviewQuestions(forceOpen = false) {
  const panel = document.getElementById("review-panel");
  const isOpen = panel.style.display === "block";
  if (isOpen && !forceOpen) {
    panel.style.display = "none";
    return;
  }
  panel.style.display = "block";
  panel.textContent = "";

  const items = (currentReport?.fields || []).filter((f) =>
    ["NEEDS_REVIEW", "UNKNOWN_FIELD", "DROPDOWN_FAILED", "UPLOAD_FAILED", "VALIDATION_ERROR"].includes(f.status)
  );
  if (!items.length) {
    const d = document.createElement("div");
    d.className = "empty";
    d.textContent = currentReport
      ? "All detected fields are verified!"
      : "Click Analyse Application first to inspect unresolved fields.";
    panel.appendChild(d);
    return;
  }

  for (const item of items) {
    const wrap = document.createElement("div");
    wrap.className = "rev-item";

    const head = document.createElement("div");
    head.style.cssText = "font-weight:600;color:#fde68a;margin-bottom:2px;";
    head.textContent = `[${item.status}] ${item.label}`;
    wrap.appendChild(head);

    const sub = document.createElement("div");
    sub.style.cssText = "font-size:9.5px;color:#94a3b8;";
    sub.textContent = `${item.category} · ${item.detail || ""}`;
    wrap.appendChild(sub);

    const isRestricted = item.category === "E_LEGAL_DECLARATIONS" || item.category === "F_SENSITIVE_DISCLOSURES";
    let inputEl;
    if (Array.isArray(item.options) && item.options.length) {
      inputEl = document.createElement("select");
      const blankOpt = document.createElement("option");
      blankOpt.value = "";
      blankOpt.textContent = item.category === "F_SENSITIVE_DISCLOSURES" ? "-- Leave Optional / Choose --" : "-- Select option --";
      inputEl.appendChild(blankOpt);
      for (const opt of item.options) {
        const o = document.createElement("option");
        o.value = opt;
        o.textContent = opt;
        inputEl.appendChild(o);
      }
    } else {
      inputEl = document.createElement("input");
      inputEl.placeholder = "Type verified answer...";
    }
    wrap.appendChild(inputEl);

    const row = document.createElement("div");
    row.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:6px;";
    const chkLbl = document.createElement("label");
    chkLbl.style.cssText = "font-size:9.5px;color:#cbd5e1;display:flex;align-items:center;gap:4px;";
    const chk = document.createElement("input");
    chk.type = "checkbox";
    chk.style.width = "auto";
    chk.checked = !isRestricted;
    chkLbl.appendChild(chk);
    chkLbl.appendChild(
      document.createTextNode(
        isRestricted
          ? item.category === "E_LEGAL_DECLARATIONS"
            ? "Company-only confirmation"
            : "Consent & save choice"
          : "Remember answer"
      )
    );
    row.appendChild(chkLbl);

    const applyBtn = document.createElement("button");
    applyBtn.className = "mini-btn";
    applyBtn.textContent = "Apply";
    applyBtn.addEventListener("click", async () => {
      const val = (inputEl.value || "").trim();
      if (!val) return;
      applyBtn.disabled = true;
      const res = await sendToActiveTab({
        type: "APPLY_REVIEW_ANSWER",
        payload: {
          label: item.label,
          canonicalField: item.canonicalField,
          category: item.category,
          value: val,
          saveForReuse: chk.checked,
          scopeCompanyOnly: item.category === "E_LEGAL_DECLARATIONS",
        },
      });
      applyBtn.disabled = false;
      if (res?.report) {
        renderReportUI(res.report);
        setOpStatus(`Applied "${item.label}"${chk.checked ? " & saved to Answer Memory" : ""}.`);
        wrap.remove();
      }
    });
    row.appendChild(applyBtn);
    wrap.appendChild(row);
    panel.appendChild(wrap);
  }
}

function toggleProfilePanel() {
  const panel = document.getElementById("profile-panel");
  if (panel.style.display === "block") {
    panel.style.display = "none";
    return;
  }
  panel.style.display = "block";
  const p = currentProfile || loadedData?.candidate_profile || {};
  const per = p.personal || {};
  const edu = p.education || {};
  const pref = p.preferences || {};
  const lnk = p.links || {};
  panel.innerHTML = "";

  const lines = [
    ["Candidate", `${per.full_name || "Ayush Saraswat"} (${per.city || "Kanpur"}, ${per.state || "UP"}, ${per.country || "India"})`],
    ["Email / Phone", `${per.email || "ayushsaraswat861@gmail.com"} · ${per.phone || "+919555171241"}`],
    ["Education", `${edu.degree || "B.Tech"} · ${edu.branch || "CSE"} (${edu.specialisation || "AI"}) · ${edu.college || "PSIT"}, ${edu.university || "AKTU"} (${edu.expected_graduation || "2028"})`],
    ["Skills", (p.skills?.all || ["Java", "Spring Boot", "Python", "React", "PostgreSQL", "Docker"]).slice(0, 14).join(", ")],
    ["LinkedIn", lnk.linkedin || "https://www.linkedin.com/in/ayush-saraswat/"],
    ["GitHub", lnk.github || "https://github.com/ayush5002466"],
    ["Portfolio", lnk.portfolio || "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/"],
    ["Resume", `${p.resume?.filename || "Ayush_Saraswat_resume.pdf"} (Approved PDF + TXT fallback)`],
  ];
  for (const [k, v] of lines) {
    const row = document.createElement("div");
    row.style.marginBottom = "4px";
    row.innerHTML = `<span style="color:#38bdf8;font-weight:600;"></span>: <span style="color:#e2e8f0;"></span>`;
    row.children[0].textContent = k;
    row.children[1].textContent = v;
    panel.appendChild(row);
  }

  // Editable verified profile fields (Postal Code, CGPA, Notice Period, Optional Voluntary Consent & Custom Resume Upload)
  const formWrap = document.createElement("div");
  formWrap.style.cssText = "border-top:1px solid #1e293b;margin-top:6px;padding-top:6px;";
  formWrap.innerHTML = `
    <div style="font-weight:600;color:#38bdf8;margin-bottom:4px;">Edit Missing Verified Fields & Consent</div>
    <input id="pf-postal" placeholder="Postal / PIN Code (optional)" style="width:100%;background:#0b1120;color:#f8fafc;border:1px solid #334155;border-radius:5px;padding:4px 6px;margin-bottom:4px;" />
    <input id="pf-cgpa" placeholder="Verified CGPA / % (leave blank if unverified)" style="width:100%;background:#0b1120;color:#f8fafc;border:1px solid #334155;border-radius:5px;padding:4px 6px;margin-bottom:4px;" />
    <input id="pf-notice" placeholder="Notice Period (e.g., Immediate)" style="width:100%;background:#0b1120;color:#f8fafc;border:1px solid #334155;border-radius:5px;padding:4px 6px;margin-bottom:4px;" />
    <label style="font-size:10px;color:#94a3b8;display:block;margin-bottom:2px;">Optional Approved Resume Override (.pdf / .doc / .docx / .txt):</label>
    <input id="pf-resume-file" type="file" accept=".pdf,.doc,.docx,.txt" style="width:100%;font-size:10px;color:#cbd5e1;margin-bottom:5px;" />
    <button class="mini-btn" id="pf-save-btn" style="width:100%;background:#065f46;border-color:#10b981;color:#ecfdf5;">Save Profile Updates</button>
  `;
  panel.appendChild(formWrap);

  document.getElementById("pf-postal").value = per.postal_code || "";
  document.getElementById("pf-cgpa").value = edu.cgpa_or_percentage || "";
  document.getElementById("pf-notice").value = pref.notice_period || "Immediate";

  document.getElementById("pf-save-btn").addEventListener("click", async () => {
    const patch = {
      personal: { postal_code: document.getElementById("pf-postal").value.trim() },
      education: { cgpa_or_percentage: document.getElementById("pf-cgpa").value.trim() },
      preferences: { notice_period: document.getElementById("pf-notice").value.trim() || "Immediate" },
    };
    const st = await chrome.storage.local.get(["candidateProfilePatch"]);
    const prev = st.candidateProfilePatch || {};
    const mergedPatch = {
      personal: { ...(prev.personal || {}), ...patch.personal },
      education: { ...(prev.education || {}), ...patch.education },
      preferences: { ...(prev.preferences || {}), ...patch.preferences },
    };
    const toStore = { candidateProfilePatch: mergedPatch };

    const fileInp = document.getElementById("pf-resume-file");
    if (fileInp?.files?.[0]) {
      const f = fileInp.files[0];
      const buf = await f.arrayBuffer();
      let bin = "";
      const bytes = new Uint8Array(buf);
      for (const b of bytes) bin += String.fromCharCode(b);
      toStore.customApprovedResumeBase64 = btoa(bin);
      toStore.customApprovedResumeName = f.name;
      toStore.customApprovedResumeMime = f.type || "";
    }
    await chrome.storage.local.set(toStore);
    setOpStatus("Saved profile updates cleanly to local storage.");
    panel.style.display = "none";
  });
}

function copyTextWithBtn(text, btn) {
  if (!text) return;
  navigator.clipboard.writeText(text).then(() => {
    const old = btn.textContent;
    btn.textContent = "Copied!";
    setTimeout(() => { btn.textContent = old; }, 1100);
  });
}

function loadData(force = false) {
  chrome.runtime.sendMessage({ type: "GET_JOB_DATA", force }, (resp) => {
    if (resp?.ok) {
      loadedData = resp.data;
      loadedSyncState = resp.syncState || loadedSyncState;
      if (loadedData?.candidate_profile) currentProfile = loadedData.candidate_profile;
      renderPopup();
    }
  });
}

async function initActiveTabContext() {
  const resp = await sendToActiveTab({ type: "GET_CURRENT_FORM_REPORT" });
  if (resp?.profile) currentProfile = resp.profile;
  if (resp?.report) renderReportUI(resp.report);
  else setOpStatus("Open a job application tab and click Analyse Application or Fill Form.");
}

for (const btn of document.querySelectorAll(".tab")) {
  btn.addEventListener("click", () => {
    for (const b of document.querySelectorAll(".tab")) b.classList.remove("active");
    btn.classList.add("active");
    currentTabStatus = btn.dataset.st;
    renderPopup();
  });
}

document.getElementById("refresh-btn").addEventListener("click", () => {
  setOpStatus("Syncing with CareerOS backend...");
  loadData(true);
});
document.getElementById("flush-btn").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "FLUSH_SYNC_QUEUE" }, (resp) => {
    if (resp?.data) loadedData = resp.data;
    if (resp?.syncState) loadedSyncState = resp.syncState;
    renderPopup();
  });
});
document.getElementById("open-dash-btn").addEventListener("click", () => chrome.tabs.create({ url: DASHBOARD_URL }));
document.getElementById("top-dash-btn")?.addEventListener("click", () => chrome.tabs.create({ url: DASHBOARD_URL }));
document.getElementById("dash-open-main-btn")?.addEventListener("click", () => chrome.tabs.create({ url: DASHBOARD_URL }));
document.getElementById("dash-hr-sheet-btn")?.addEventListener("click", () => chrome.tabs.create({ url: HR_SHEET_URL }));
document.getElementById("open-profile-btn").addEventListener("click", toggleProfilePanel);
document.getElementById("review-btn").addEventListener("click", () => renderReviewQuestions(false));

document.getElementById("analyse-btn").addEventListener("click", async () => {
  setOpStatus("Analysing active application form...");
  const resp = await sendToActiveTab({ type: "TRIGGER_ANALYSE_FROM_POPUP" });
  if (resp?.report) renderReportUI(resp.report, true);
  else setOpStatus("Could not access form on active tab (reload page if newly installed).");
});

document.getElementById("fill-tab-btn").addEventListener("click", async () => {
  setOpStatus("Filling fields, selecting dropdowns & attaching resume PDF...");
  const resp = await sendToActiveTab({ type: "TRIGGER_FILL_FROM_POPUP" });
  if (resp?.report) renderReportUI(resp.report);
  else setOpStatus("No editable application form responded on this tab.");
});

document.getElementById("gen-answers-btn").addEventListener("click", async () => {
  setOpStatus("Generating truthful contextual answers for open questions...");
  const resp = await sendToActiveTab({ type: "TRIGGER_AI_FROM_POPUP" });
  if (resp?.report) renderReportUI(resp.report);
  else setOpStatus("Could not run contextual generator on this tab.");
});

document.getElementById("verify-btn").addEventListener("click", async () => {
  setOpStatus("Verifying all visible fields & validation rules...");
  const resp = await sendToActiveTab({ type: "TRIGGER_VERIFY_FROM_POPUP" });
  if (resp?.report) renderReportUI(resp.report);
  else setOpStatus("Verification failed — reload tab.");
});

document.getElementById("cp-email").addEventListener("click", (e) => copyTextWithBtn(currentProfile?.personal?.email || "ayushsaraswat861@gmail.com", e.target));
document.getElementById("cp-phone").addEventListener("click", (e) => copyTextWithBtn(currentProfile?.personal?.phone || "+919555171241", e.target));
document.getElementById("cp-linkedin").addEventListener("click", (e) => copyTextWithBtn(currentProfile?.links?.linkedin || "https://www.linkedin.com/in/ayush-saraswat/", e.target));
document.getElementById("cp-github").addEventListener("click", (e) => copyTextWithBtn(currentProfile?.links?.github || "https://github.com/ayush5002466", e.target));
document.getElementById("cp-portfolio").addEventListener("click", (e) => copyTextWithBtn(currentProfile?.links?.portfolio || "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/", e.target));
document.getElementById("cp-cover").addEventListener("click", (e) => copyTextWithBtn(currentProfile?.resume?.default_cover_letter || "", e.target));

chrome.storage.local.get(["githubToken", "groqApiKey"], (res) => {
  const inp = document.getElementById("sync-token");
  const gInp = document.getElementById("groq-key");
  const msg = document.getElementById("sync-token-msg");
  if (res?.githubToken) inp.value = res.githubToken;
  if (res?.groqApiKey) gInp.value = res.groqApiKey;
  msg.textContent = res?.githubToken
    ? "GitHub PAT saved on this browser."
    : "Optional: add GitHub PAT for 2-way cross-device sync & optional Groq key for contextual answers.";
});

document.getElementById("save-token-btn").addEventListener("click", () => {
  const token = (document.getElementById("sync-token").value || "").trim();
  const msg = document.getElementById("sync-token-msg");
  chrome.storage.local.set({ githubToken: token }, () => {
    msg.textContent = token ? "GitHub PAT saved! Syncing queue..." : "GitHub token cleared.";
    chrome.runtime.sendMessage({ type: "FLUSH_SYNC_QUEUE" }, () => loadData(true));
  });
});

document.getElementById("save-groq-btn").addEventListener("click", () => {
  const key = (document.getElementById("groq-key").value || "").trim();
  const msg = document.getElementById("sync-token-msg");
  chrome.storage.local.set({ groqApiKey: key }, () => {
    msg.textContent = key ? "Groq AI key saved locally (never uploaded to GitHub)." : "Groq AI key cleared.";
  });
});

loadData(false);
initActiveTabContext();

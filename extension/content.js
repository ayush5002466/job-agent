(() => {
  "use strict";
  const NS = (globalThis.CareerOS = globalThis.CareerOS || {});

  let cachedJobsData = null;
  let cachedSyncState = null;
  let lastMatchedJob = null;
  let lastReport = null;
  let lastProfile = null;
  let hostEl = null;
  let shadow = null;
  let pendingCorrectionPrompt = null;

  function normalizeUrl(u) {
    return (u || "").split("#")[0].replace(/\/+$/, "").toLowerCase();
  }

  function findMatchedJob(data) {
    if (!data || !Array.isArray(data.jobs)) return null;
    const cur = normalizeUrl(window.location.href);
    const curNoQuery = cur.split("?")[0];
    for (const j of data.jobs) {
      const ju = normalizeUrl(j.url);
      if (!ju) continue;
      if (cur === ju || cur.startsWith(ju) || ju.startsWith(cur)) return j;
      if (ju.split("?")[0].length > 18 && curNoQuery === ju.split("?")[0]) return j;
      const ghCur = cur.match(/gh_jid=(\d+)/);
      if (ghCur && ju.includes(ghCur[1])) return j;
    }
    return null;
  }

  function isAlreadySubmittedUrl(data) {
    if (!data || !Array.isArray(data.submitted_urls)) return false;
    const cur = normalizeUrl(window.location.href);
    const curNoQ = cur.split("?")[0];
    return data.submitted_urls.some((su) => su && (cur === su || curNoQ === su.split("?")[0] || (su.length > 22 && cur.startsWith(su))));
  }

  function detectCaptchaChallenge() {
    const queryDeep = NS.FormDetector?.querySelectorAllDeep || ((r, s) => Array.from(r.querySelectorAll(s)));
    const isVis = NS.FormDetector?.isVisible || (() => true);
    for (const f of queryDeep(document, "iframe")) {
      const src = (f.src || "").toLowerCase();
      const title = (f.title || "").toLowerCase();
      if (/recaptcha|hcaptcha|turnstile|challenges\.cloudflare|captcha/.test(src + " " + title) && isVis(f)) {
        return true;
      }
    }
    const widget = queryDeep(document, "[class*='captcha' i], #cf-turnstile, .g-recaptcha, .h-captcha").find(isVis);
    return Boolean(widget);
  }

  function detectVerifiedConfirmation() {
    const txt = (document.body?.innerText || "").slice(0, 5000).toLowerCase();
    const hasConfirmPhrase =
      /\b(thank you for applying|thanks for applying|application (?:has been )?submitted|application received|we have received your application|successfully submitted your application)\b/i.test(
        txt
      );
    if (!hasConfirmPhrase) return false;
    if (lastReport && lastReport.unresolvedRequiredCount > 0) return false;
    return true;
  }

  function formatDeliveryBadge(deliveryStatus, retryCount = 0) {
    const map = {
      QUEUED: "✉️ Queued for Gmail",
      SENT_TO_GMAIL: "✉️ Accepted by Gmail (delivery unconfirmed)",
      DELIVERY_PENDING: "⏳ Gmail Delivery Pending",
      TEMPORARY_DELIVERY_FAILURE: `⚠️ Temp Failure (retry #${retryCount || 1})`,
      DELIVERED: "✅ Confirmed Delivered",
      PERMANENT_BOUNCE: "❌ Permanent Bounce",
      INVALID_ADDRESS: "❌ Invalid Address",
      SMTP_CONNECTION_REFUSED: "⚠️ SMTP Refused (Retrying)",
      SMTP_TIMEOUT: "⚠️ SMTP Timeout (Retrying)",
      RATE_LIMITED: "⚠️ Gmail Rate Limited",
      UNKNOWN: "✉️ Delivery Unknown",
    };
    return map[deliveryStatus] || "";
  }

  function updateDrawerStatus(msg, report = null) {
    if (!shadow) return;
    const statusEl = shadow.getElementById("ja-status");
    if (statusEl) statusEl.textContent = msg;
    const syncEl = shadow.getElementById("ja-sync-health");
    if (syncEl && cachedSyncState) {
      const pending = Number(cachedSyncState.pendingCount || 0);
      syncEl.textContent = cachedSyncState.connected
        ? `Backend Online${pending ? ` · ${pending} queued` : ""}`
        : `Offline Mode${pending ? ` · ${pending} queued` : ""}`;
    }
    const progEl = shadow.getElementById("ja-progress");
    if (progEl && report) {
      const done = Number(report.filledCount || 0) + Number(report.alreadyFilledCount || 0);
      progEl.textContent = `${report.platform} · ${done}/${report.totalDetected} filled · Opt:${report.optionalUnansweredCount || 0} · Rev:${report.manualReviewCount || 0} · ReqLeft:${report.unresolvedRequiredCount || 0} · Resume:${report.resumeStatus}`;
    }
  }

  function showRememberPrompt(corr) {
    pendingCorrectionPrompt = corr;
    if (!shadow) return;
    const box = shadow.getElementById("ja-remember-box");
    const txt = shadow.getElementById("ja-remember-txt");
    if (box && txt) {
      txt.textContent = `Save corrected answer for "${(corr.question || corr.canonicalField).slice(0, 42)}"?`;
      box.style.display = "block";
    }
  }

  async function runAutomationAction({ dryRunAnalyseOnly = false, allowAi = false } = {}) {
    if (!NS.FormFiller) {
      updateDrawerStatus("Extension modules still initializing — reload tab.");
      return null;
    }
    if (lastMatchedJob?.job_id && !dryRunAnalyseOnly) {
      try { sessionStorage.setItem(`careeros_interacted_${lastMatchedJob.job_id}`, "1"); } catch (_) {}
    }

    updateDrawerStatus(dryRunAnalyseOnly ? "Analysing form fields..." : "Filling form & verifying fields...");
    try {
      const { report, profile } = await NS.FormFiller.runFormAutomation({
        matchedJob: lastMatchedJob,
        allowAi,
        dryRunAnalyseOnly,
        onCorrection: showRememberPrompt,
      });
      lastReport = report;
      lastProfile = profile;

      // Persist report to background so popup always reflects truthful live status
      chrome.runtime.sendMessage({ type: "SAVE_FORM_REPORT", report }, () => {});

      // Notify child frames as well
      if (window === window.top && !dryRunAnalyseOnly) {
        for (const frame of document.querySelectorAll("iframe")) {
          try {
            frame.contentWindow?.postMessage({ type: "JOB_AGENT_FILL", allowAi }, "*");
          } catch (_) {}
        }
      }

      const hasCaptcha = detectCaptchaChallenge();
      if (hasCaptcha && lastMatchedJob?.job_id && lastMatchedJob.status !== "SUBMITTED" && lastMatchedJob.status !== "NEEDS_MANUAL_CAPTCHA") {
        syncJobStatusMessage(lastMatchedJob.job_id, "NEEDS_MANUAL_CAPTCHA", {
          note: "CAPTCHA challenge detected by CareerOS V2",
          form_report: report,
        });
      }

      const done = report.filledCount + report.alreadyFilledCount;
      const summaryParts = dryRunAnalyseOnly
        ? [`Analysed ${report.totalDetected} fields on ${report.platform}`]
        : [`Filled ${done}/${report.totalDetected} · ${report.validationStatus}`];
      if (!dryRunAnalyseOnly && (report.resumeStatus === "Uploaded" || report.resumeStatus === "VERIFIED_ATTACHED")) {
        summaryParts.push("Resume: Uploaded");
      }
      if (report.uploadFailedCount > 0 || report.resumeStatus === "UPLOAD_FAILED") summaryParts.push("⚠️ Resume upload failed");
      if (report.dropdownFailedCount > 0) summaryParts.push(`⚠️ ${report.dropdownFailedCount} dropdown(s) failed`);
      if (report.unresolvedRequiredCount > 0) summaryParts.push(`Required left: ${report.unresolvedRequiredCount}`);
      else if (report.optionalUnansweredCount > 0) summaryParts.push(`Optional: ${report.optionalUnansweredCount}`);
      if (hasCaptcha) summaryParts.push("🛑 CAPTCHA present");

      updateDrawerStatus(summaryParts.join(" · ") + ".", report);
      return report;
    } catch (err) {
      console.error("[CareerOS:Content] Automation failed:", err);
      updateDrawerStatus(`Error: ${String(err).slice(0, 100)}`);
      return null;
    }
  }

  function syncJobStatusMessage(jobId, status, extra = {}, onDone = null) {
    if (!jobId) return;
    chrome.runtime.sendMessage(
      {
        type: "SET_JOB_STATUS",
        jobId,
        status,
        note: extra.note || "",
        unsupported_fields: extra.unsupported_fields || [],
        form_report: extra.form_report || lastReport || undefined,
      },
      (resp) => {
        if (resp?.data) cachedJobsData = resp.data;
        if (resp?.syncState) cachedSyncState = resp.syncState;
        if (typeof onDone === "function") onDone(resp);
      }
    );
  }

  function copyValue(text, btn) {
    if (!text) return;
    navigator.clipboard.writeText(text).then(() => {
      const old = btn.textContent;
      btn.textContent = "Copied!";
      setTimeout(() => { btn.textContent = old; }, 1200);
    });
  }

  async function renderWidget(forceShow = false) {
    if (window !== window.top || hostEl) return;
    lastMatchedJob = findMatchedJob(cachedJobsData);
    const isAppPage = NS.FormDetector?.isJobOrFormPage?.(cachedJobsData, lastMatchedJob);
    if (!forceShow && !isAppPage) return;

    lastProfile = await NS.ProfileManager?.loadProfile?.();
    const links = lastProfile?.links || {};
    const per = lastProfile?.personal || {};

    hostEl = document.createElement("div");
    hostEl.id = "job-agent-floating-root";
    hostEl.style.cssText = "position:fixed;bottom:24px;right:24px;z-index:2147483647;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;";
    shadow = hostEl.attachShadow({ mode: "open" });

    const iconUrl = chrome.runtime.getURL("icons/icon48.png");
    const pageInfo = NS.FormDetector?.detectCompanyAndTitle?.(lastMatchedJob) || { company: "Careers", jobTitle: "Application" };
    const platform = NS.FormDetector?.detectPlatform?.() || "Web Form";
    const jobBadge = `${pageInfo.company} · ${pageInfo.jobTitle.slice(0, 34)}`;
    const metaTags = [platform];
    if (lastMatchedJob?.priority_tier) metaTags.push(lastMatchedJob.priority_tier);
    if (lastMatchedJob?.freshness === "First 24h") metaTags.push("🔥 <24h");
    if (lastMatchedJob?.is_mnc) metaTags.push("🏢 MNC");
    const delivBadge = formatDeliveryBadge(lastMatchedJob?.delivery_status, lastMatchedJob?.retry_count);
    if (delivBadge) metaTags.push(delivBadge);

    const coverText = lastMatchedJob?.cover_letter || lastProfile?.resume?.default_cover_letter || "";
    const alreadyDone = isAlreadySubmittedUrl(cachedJobsData);
    const confirmedNow = detectVerifiedConfirmation();
    const captchaNow = detectCaptchaChallenge();

    let defaultStatusMsg = "Ready — click Fill & Attach Resume or open popup for field-by-field review.";
    if (alreadyDone) defaultStatusMsg = "⚠️ Already marked SUBMITTED in CareerOS — avoid duplicate application.";
    else if (confirmedNow) defaultStatusMsg = "✅ Submission confirmation detected — click Mark Submitted to sync.";
    else if (captchaNow) defaultStatusMsg = "🛑 CAPTCHA challenge detected — complete manually after autofill.";

    const syncHealthTxt = cachedSyncState
      ? `${cachedSyncState.connected ? "Backend Online" : "Offline Mode"}${cachedSyncState.pendingCount ? ` · ${cachedSyncState.pendingCount} pending` : ""}`
      : "Synced";
    const canQueueOutreach = Boolean(lastMatchedJob && (!lastMatchedJob.delivery_status || lastMatchedJob.delivery_status === "NONE"));

    shadow.innerHTML = `
      <style>
        .ja-wrap { display:flex; flex-direction:column; align-items:flex-end; gap:10px; }
        .ja-card {
          display:none; width:min(310px, calc(100vw - 32px)); background:linear-gradient(160deg, #0b1120 0%, #111827 100%); color:#f8fafc;
          border:1px solid rgba(56,189,248,0.35); border-radius:16px;
          box-shadow:0 18px 44px rgba(0,0,0,0.55); padding:13px; font-size:12px;
        }
        .ja-card.open { display:block; }
        .ja-head { display:flex; align-items:center; justify-content:space-between; margin-bottom:4px; }
        .ja-title { font-weight:800; font-size:13px; background:linear-gradient(90deg, #38bdf8, #818cf8); -webkit-background-clip:text; -webkit-text-fill-color:transparent; }
        .ja-close { background:none; border:none; color:#94a3b8; cursor:pointer; font-size:17px; line-height:1; }
        .ja-health { font-size:9.5px; color:#94a3b8; margin-bottom:4px; }
        .ja-job { font-size:11.5px; font-weight:600; color:#e2e8f0; margin-bottom:3px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
        .ja-tags { font-size:10px; color:#38bdf8; margin-bottom:6px; line-height:1.35; }
        .ja-status {
          background:rgba(15,23,42,0.9); border-left:3px solid #10b981; padding:7px 9px;
          border-radius:8px; font-size:11px; color:#cbd5e1; margin-bottom:7px; line-height:1.35;
        }
        .ja-primary {
          width:100%; background:linear-gradient(135deg,#6366f1,#06b6d4); color:#fff; border:none;
          border-radius:9px; padding:9px; font-weight:700; font-size:12px; cursor:pointer; margin-bottom:6px;
        }
        .ja-grid { display:grid; grid-template-columns:1fr 1fr; gap:5px; }
        .ja-copy {
          background:rgba(30,41,59,0.85); color:#e2e8f0; border:1px solid rgba(148,163,184,0.22); border-radius:7px;
          padding:5px; font-size:10.5px; cursor:pointer; text-align:center;
        }
        .ja-fab {
          width:50px; height:50px; border-radius:9999px; border:2px solid rgba(56,189,248,0.8);
          background:linear-gradient(135deg,#6366f1,#06b6d4); box-shadow:0 8px 24px rgba(6,182,212,0.35);
          cursor:pointer; display:flex; align-items:center; justify-content:center; padding:0;
        }
        .ja-fab img { width:32px; height:32px; border-radius:50%; pointer-events:none; }
      </style>
      <div class="ja-wrap">
        <div class="ja-card" id="ja-card">
          <div class="ja-head">
            <span class="ja-title">CareerOS V2 Assistant</span>
            <button class="ja-close" id="ja-close" title="Close">×</button>
          </div>
          <div class="ja-health" id="ja-sync-health">${syncHealthTxt}</div>
          <div class="ja-job" id="ja-job-title"></div>
          <div class="ja-tags" id="ja-progress">${metaTags.join(" · ")}</div>
          <div class="ja-status" id="ja-status">${defaultStatusMsg}</div>
          <button class="ja-primary" id="ja-fill-btn">Fill Form & Attach Resume</button>
          <div class="ja-grid" style="margin-bottom:6px;">
            <button class="ja-copy" id="ja-analyse-btn">Analyse</button>
            <button class="ja-copy" id="ja-ai-btn">Generate Answers</button>
            <button class="ja-copy" id="cp-email">Copy Email</button>
            <button class="ja-copy" id="cp-phone">Copy Phone</button>
            <button class="ja-copy" id="cp-linkedin">Copy LinkedIn</button>
            <button class="ja-copy" id="cp-github">Copy GitHub</button>
            <button class="ja-copy" id="cp-portfolio">Copy Portfolio</button>
            <button class="ja-copy" id="cp-cover">Cover Letter</button>
          </div>
          <div id="ja-remember-box" style="display:none;background:#1e293b;border:1px solid #38bdf8;border-radius:8px;padding:6px;margin-bottom:6px;">
            <div id="ja-remember-txt" style="font-size:10px;color:#e2e8f0;margin-bottom:4px;"></div>
            <div style="display:flex;gap:4px;">
              <button class="ja-copy" id="ja-rem-yes" style="flex:1;background:#065f46;border-color:#10b981;">Save Answer</button>
              <button class="ja-copy" id="ja-rem-no" style="flex:1;">Skip</button>
            </div>
          </div>
          <div class="ja-grid" id="ja-sync-row" style="${lastMatchedJob ? "" : "display:none;"}">
            <button class="ja-copy" id="mark-sub-btn" style="background:#065f46;border-color:#10b981;color:#ecfdf5;">✅ Mark Submitted</button>
            <button class="ja-copy" id="mark-rej-btn" style="background:#451a1a;border-color:#ef4444;color:#fee2e2;">🗑️ Closed</button>
            <button class="ja-copy" id="mark-man-btn" style="grid-column:span 2;background:#1e293b;border-color:#f59e0b;color:#fde68a;">⚠️ Needs Manual / Unsupported</button>
          </div>
          <div id="ja-outreach-box" style="margin-top:6px;${canQueueOutreach ? "" : "display:none;"}">
            <div style="display:flex;gap:4px;">
              <input id="ja-hr-email" type="email" placeholder="HR / HM email for referral" style="flex:1;background:#1e293b;color:#f8fafc;border:1px solid #334155;border-radius:6px;padding:4px 6px;font-size:10.5px;" />
              <button class="ja-copy" id="ja-hr-btn" style="padding:4px 7px;">Queue</button>
            </div>
          </div>
        </div>
        <button class="ja-fab" id="ja-fab" title="CareerOS V2 Autofill">
          <img src="${iconUrl}" alt="CareerOS" />
        </button>
      </div>
    `;

    const jt = shadow.getElementById("ja-job-title");
    if (jt) { jt.textContent = jobBadge; jt.title = jobBadge; }
    document.documentElement.appendChild(hostEl);

    const card = shadow.getElementById("ja-card");
    shadow.getElementById("ja-fab").addEventListener("click", async () => {
      card.classList.add("open");
      await runAutomationAction({ dryRunAnalyseOnly: false, allowAi: true });
    });
    shadow.getElementById("ja-close").addEventListener("click", () => card.classList.remove("open"));
    shadow.getElementById("ja-fill-btn").addEventListener("click", () => runAutomationAction({ dryRunAnalyseOnly: false, allowAi: false }));
    shadow.getElementById("ja-analyse-btn").addEventListener("click", () => runAutomationAction({ dryRunAnalyseOnly: true, allowAi: false }));
    shadow.getElementById("ja-ai-btn").addEventListener("click", () => runAutomationAction({ dryRunAnalyseOnly: false, allowAi: true }));

    shadow.getElementById("cp-email").addEventListener("click", (e) => copyValue(per.email || "ayushsaraswat861@gmail.com", e.target));
    shadow.getElementById("cp-phone").addEventListener("click", (e) => copyValue(per.phone || "+919555171241", e.target));
    shadow.getElementById("cp-linkedin").addEventListener("click", (e) => copyValue(links.linkedin || "https://www.linkedin.com/in/ayush-saraswat/", e.target));
    shadow.getElementById("cp-github").addEventListener("click", (e) => copyValue(links.github || "https://github.com/ayush5002466", e.target));
    shadow.getElementById("cp-portfolio").addEventListener("click", (e) => copyValue(links.portfolio || "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/", e.target));
    shadow.getElementById("cp-cover").addEventListener("click", (e) => copyValue(coverText, e.target));

    shadow.getElementById("ja-rem-yes")?.addEventListener("click", async () => {
      if (pendingCorrectionPrompt && NS.AnswerMemory) {
        await NS.AnswerMemory.saveConfirmedAnswer({
          question: pendingCorrectionPrompt.question || pendingCorrectionPrompt.canonicalField,
          canonicalField: pendingCorrectionPrompt.canonicalField,
          answerValue: pendingCorrectionPrompt.newValue,
          category: pendingCorrectionPrompt.category,
          company: pageInfo.company,
          atsPlatform: platform,
        });
        updateDrawerStatus("Saved verified answer to Answer Memory.");
      }
      pendingCorrectionPrompt = null;
      shadow.getElementById("ja-remember-box").style.display = "none";
    });
    shadow.getElementById("ja-rem-no")?.addEventListener("click", () => {
      pendingCorrectionPrompt = null;
      shadow.getElementById("ja-remember-box").style.display = "none";
    });

    const markJob = (newStatus, btn) => {
      if (!lastMatchedJob?.job_id) return;
      btn.disabled = true;
      const unresolved = (lastReport?.fields || [])
        .filter((f) => ["NEEDS_REVIEW", "UNKNOWN_FIELD", "DROPDOWN_FAILED", "UPLOAD_FAILED", "VALIDATION_ERROR"].includes(f.status))
        .map((f) => f.label)
        .slice(0, 8);
      syncJobStatusMessage(
        lastMatchedJob.job_id,
        newStatus,
        {
          note:
            newStatus === "SUBMITTED"
              ? detectVerifiedConfirmation()
                ? "Verified submission confirmation page"
                : "Confirmed submitted by user in extension"
              : newStatus === "UNSUPPORTED_FORM"
              ? `Unresolved fields: ${unresolved.join(", ") || "portal custom fields"}`
              : "Marked closed in extension",
          unsupported_fields: unresolved,
          form_report: lastReport,
        },
        (resp) => {
          btn.disabled = false;
          updateDrawerStatus(
            resp?.ok
              ? resp.synced
                ? `Synced ${newStatus} across devices!`
                : `Saved ${newStatus} locally (pending PAT/network).`
              : "Could not update status."
          );
        }
      );
    };
    shadow.getElementById("mark-sub-btn")?.addEventListener("click", (e) => markJob("SUBMITTED", e.target));
    shadow.getElementById("mark-rej-btn")?.addEventListener("click", (e) => markJob("REJECTED", e.target));
    shadow.getElementById("mark-man-btn")?.addEventListener("click", (e) => markJob("UNSUPPORTED_FORM", e.target));

    shadow.getElementById("ja-hr-btn")?.addEventListener("click", (e) => {
      const btn = e.target;
      const email = (shadow.getElementById("ja-hr-email")?.value || "").trim();
      if (!email) return;
      btn.disabled = true;
      chrome.runtime.sendMessage(
        {
          type: "QUEUE_OUTREACH_CONTACT",
          contact: { email, company: pageInfo.company, role_focus: pageInfo.jobTitle, source_url: window.location.href },
        },
        (resp) => {
          btn.disabled = false;
          if (resp?.data) cachedJobsData = resp.data;
          if (resp?.syncState) cachedSyncState = resp.syncState;
          updateDrawerStatus(resp?.ok ? resp.message || `Queued ${email}` : resp?.error || "Duplicate blocked.");
        }
      );
    });
  }

  window.addEventListener("message", async (event) => {
    if (event.data?.type === "JOB_AGENT_FILL") {
      if (NS.FormFiller) {
        const res = await NS.FormFiller.runFormAutomation({ matchedJob: lastMatchedJob, allowAi: Boolean(event.data.allowAi) });
        try { window.top.postMessage({ type: "JOB_AGENT_FILL_RESULT", report: res.report }, "*"); } catch (_) {}
      }
    }
  });

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg?.type === "TRIGGER_ANALYSE_FROM_POPUP" || msg?.type === "TRIGGER_FILL_FROM_POPUP" || msg?.type === "TRIGGER_AI_FROM_POPUP" || msg?.type === "TRIGGER_VERIFY_FROM_POPUP") {
      (async () => {
        await renderWidget(true);
        if (window === window.top && shadow) {
          shadow.getElementById("ja-card")?.classList.add("open");
        }
        const dryRun = msg.type === "TRIGGER_ANALYSE_FROM_POPUP";
        const allowAi = msg.type === "TRIGGER_AI_FROM_POPUP";
        if (msg.type === "TRIGGER_VERIFY_FROM_POPUP" && NS.FormValidator) {
          const profile = await NS.ProfileManager.loadProfile();
          const meta = NS.FormDetector.detectCompanyAndTitle(lastMatchedJob);
          meta.platform = NS.FormDetector.detectPlatform();
          const report = NS.FormValidator.validateFormState([], meta);
          lastReport = report;
          lastProfile = profile;
          chrome.runtime.sendMessage({ type: "SAVE_FORM_REPORT", report }, () => {});
          updateDrawerStatus(`Verified ${report.filledCount + report.alreadyFilledCount}/${report.totalDetected} filled (${report.completionPercent}%) · ${report.validationStatus}`, report);
          sendResponse({ ok: true, report, profile: lastProfile });
          return;
        }
        const report = await runAutomationAction({ dryRunAnalyseOnly: dryRun, allowAi });
        sendResponse({ ok: Boolean(report), report, profile: lastProfile });
      })();
      return true;
    }

    if (msg?.type === "GET_CURRENT_FORM_REPORT") {
      (async () => {
        if (!lastProfile && NS.ProfileManager) lastProfile = await NS.ProfileManager.loadProfile();
        if (!lastReport && NS.FormDetector && NS.FormValidator) {
          const meta = NS.FormDetector.detectCompanyAndTitle(lastMatchedJob);
          meta.platform = NS.FormDetector.detectPlatform();
          lastReport = NS.FormValidator.validateFormState([], meta);
        }
        sendResponse({ ok: true, report: lastReport, profile: lastProfile });
      })();
      return true;
    }

    if (msg?.type === "APPLY_REVIEW_ANSWER") {
      (async () => {
        const { label, canonicalField, category, value, saveForReuse, scopeCompanyOnly } = msg.payload || {};
        if (!value) return sendResponse({ ok: false, error: "Empty value" });
        const analysis = NS.FormDetector.analysePage(lastMatchedJob);
        let applied = 0;
        for (const ctx of analysis.contexts) {
          const mapped = NS.SemanticFieldMapper.classifyField(ctx);
          const sameLabel = ctx.questionLabel && label && ctx.questionLabel.toLowerCase().includes(label.toLowerCase().slice(0, 24));
          if (sameLabel || (canonicalField && canonicalField !== "unknown" && mapped.canonicalField === canonicalField)) {
            const el = ctx.element;
            if (ctx.controlType === "select-one" || ctx.controlType === "custom_select") {
              const r = await NS.DropdownEngine.selectDropdown(el, mapped.canonicalField, value, ctx.questionLabel);
              if (r.ok) applied++;
            } else if (ctx.controlType === "radio" || ctx.controlType === "checkbox") {
              NS.DropdownEngine.clickLikeHuman(el);
              applied++;
            } else {
              NS.DropdownEngine.setNativeValue(el, value);
              applied++;
            }
          }
        }
        if (saveForReuse && NS.AnswerMemory) {
          if (["gender", "disability", "race_ethnicity", "veteran"].includes(canonicalField) && NS.ProfileManager) {
            await NS.ProfileManager.saveConsentDisclosure(canonicalField, value);
          } else {
            await NS.AnswerMemory.saveConfirmedAnswer({
              question: label || canonicalField,
              canonicalField,
              answerValue: value,
              category: category || "G_UNKNOWN",
              company: analysis.company,
              atsPlatform: analysis.platform,
              forceCompanyOnly: Boolean(scopeCompanyOnly),
            });
          }
        }
        const report = NS.FormValidator.validateFormState([], { platform: analysis.platform, company: analysis.company, jobTitle: analysis.jobTitle });
        lastReport = report;
        chrome.runtime.sendMessage({ type: "SAVE_FORM_REPORT", report }, () => {});
        sendResponse({ ok: applied > 0, applied, report });
      })();
      return true;
    }
  });

  function init() {
    chrome.runtime.sendMessage({ type: "GET_JOB_DATA" }, (resp) => {
      if (resp?.ok) {
        cachedJobsData = resp.data;
        cachedSyncState = resp.syncState || null;
      }
      renderWidget(false);
    });
    setTimeout(() => renderWidget(false), 1200);
    if (window === window.top && NS.FormDetector?.observeDynamicFormChanges) {
      NS.FormDetector.observeDynamicFormChanges(({ currentCount }) => {
        if (shadow && hostEl) {
          updateDrawerStatus(`Dynamic step / ${currentCount} fields detected — click Fill Form & Attach Resume (manual edits preserved).`);
        }
      });
    }
  }

  init();
})();

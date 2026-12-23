(() => {
  "use strict";
  const NS = (globalThis.CareerOS = globalThis.CareerOS || {});

  const NON_REUSABLE_CATEGORIES = new Set([
    "E_LEGAL_DECLARATIONS",
    "LEGAL_DECLARATION",
    "F_SENSITIVE_DISCLOSURES",
    "SENSITIVE_DISCLOSURE",
  ]);

  function normalizeQuestion(q) {
    return String(q || "")
      .toLowerCase()
      .replace(/[*?:()[\]{}"'`]/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 260);
  }

  function makeAnswerKey(question, canonicalField = "", scope = "universal", company = "") {
    const nq = normalizeQuestion(question);
    const prefix = scope === "company_specific" && company ? `co:${company.toLowerCase().replace(/[^a-z0-9]+/g, "_")}:` : "uni:";
    if (canonicalField && ["first_name", "last_name", "full_name", "email", "phone", "linkedin", "github", "portfolio"].includes(canonicalField)) {
      return `${prefix}field:${canonicalField}`;
    }
    let h = 0;
    const src = `${canonicalField}|${nq}`;
    for (let i = 0; i < src.length; i++) {
      h = (h * 31 + src.charCodeAt(i)) >>> 0;
    }
    return `${prefix}${h.toString(16)}`;
  }

  function tokenOverlapScore(a, b) {
    const ta = new Set(normalizeQuestion(a).split(" ").filter((w) => w.length > 2));
    const tb = new Set(normalizeQuestion(b).split(" ").filter((w) => w.length > 2));
    if (!ta.size || !tb.size) return 0;
    let hits = 0;
    for (const w of ta) if (tb.has(w)) hits++;
    return hits / Math.max(ta.size, tb.size);
  }

  async function loadAllAnswers() {
    let localMem = {};
    let backendList = [];
    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      try {
        const st = await chrome.storage.local.get(["verifiedAnswerMemory", "jobAgentData"]);
        if (st.verifiedAnswerMemory && typeof st.verifiedAnswerMemory === "object") {
          localMem = st.verifiedAnswerMemory;
        }
        if (Array.isArray(st.jobAgentData?.verified_answers)) {
          backendList = st.jobAgentData.verified_answers;
        }
      } catch (err) {
        console.warn("[CareerOS:AnswerMemory] Failed reading storage:", err);
      }
    }
    const merged = { ...localMem };
    for (const item of backendList) {
      if (item?.answer_key && item?.confirmed && !merged[item.answer_key]) {
        merged[item.answer_key] = item;
      }
    }
    return merged;
  }

  async function findStoredAnswer(question, canonicalField = "", company = "") {
    const all = await loadAllAnswers();
    const entries = Object.values(all).filter((e) => e && e.confirmed && e.answer_value !== undefined && e.answer_value !== "");
    const nq = normalizeQuestion(question);
    const compLow = String(company || "").trim().toLowerCase();

    // 1. Exact company-scoped match first
    if (compLow) {
      const compExact = entries.find(
        (e) => String(e.company || "").trim().toLowerCase() === compLow && normalizeQuestion(e.normalized_question) === nq
      );
      if (compExact) return compExact;
    }

    // 2. Universal exact question or high-similarity reusable match (never reuse legal declarations across companies)
    const universal = entries.filter(
      (e) => e.scope !== "company_specific" && !NON_REUSABLE_CATEGORIES.has(e.category)
    );
    const exactUni = universal.find((e) => normalizeQuestion(e.normalized_question) === nq);
    if (exactUni) return exactUni;

    if (canonicalField && canonicalField !== "unknown") {
      const canonMatch = universal.find((e) => e.canonical_field === canonicalField);
      if (canonMatch) return canonMatch;
    }

    let best = null;
    let bestScore = 0;
    for (const e of universal) {
      const sc = tokenOverlapScore(nq, e.normalized_question);
      if (sc >= 0.72 && sc > bestScore) {
        best = e;
        bestScore = sc;
      }
    }
    return best;
  }

  async function saveConfirmedAnswer({
    question,
    canonicalField = "",
    answerValue,
    category = "G_UNKNOWN",
    company = "",
    atsPlatform = "",
    forceCompanyOnly = false,
  }) {
    const isRestricted = forceCompanyOnly || NON_REUSABLE_CATEGORIES.has(category);
    const scope = isRestricted ? "company_specific" : "universal";
    const answer_key = makeAnswerKey(question, canonicalField, scope, company);
    const record = {
      answer_key,
      normalized_question: normalizeQuestion(question),
      canonical_field: canonicalField || "unknown",
      answer_value: String(answerValue ?? "").trim(),
      category,
      scope,
      company: String(company || "").trim(),
      ats_platform: String(atsPlatform || "").trim(),
      confirmed: true,
      updated_at: new Date().toISOString(),
    };
    if (!record.normalized_question || !record.answer_value) {
      return { ok: false, error: "Empty question or answer" };
    }

    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      const st = await chrome.storage.local.get(["verifiedAnswerMemory"]);
      const mem = { ...(st.verifiedAnswerMemory || {}), [answer_key]: record };
      await chrome.storage.local.set({ verifiedAnswerMemory: mem });
    }
    if (typeof chrome !== "undefined" && chrome.runtime?.sendMessage) {
      try {
        await new Promise((resolve) => {
          chrome.runtime.sendMessage({ type: "SAVE_ANSWER_MEMORY", record }, () => resolve());
        });
      } catch (_) {}
    }
    return { ok: true, record };
  }

  function attachCorrectionWatcher(el, meta, onCorrectionDetected) {
    if (!el || el.dataset?.careerosWatched === "1") return;
    try {
      el.dataset.careerosWatched = "1";
    } catch (_) {
      return;
    }
    const initialVal = el.type === "checkbox" || el.type === "radio" ? String(Boolean(el.checked)) : String(el.value || "").trim();
    const handler = () => {
      const curVal = el.type === "checkbox" || el.type === "radio" ? String(Boolean(el.checked)) : String(el.value || "").trim();
      if (!curVal || curVal === initialVal) return;
      if (typeof onCorrectionDetected === "function") {
        onCorrectionDetected({
          element: el,
          question: meta.questionLabel || meta.label || "",
          canonicalField: meta.canonicalField || "unknown",
          category: meta.questionCategory || "G_UNKNOWN",
          newValue: curVal,
          oldValue: initialVal,
        });
      }
    };
    el.addEventListener("change", handler);
  }

  NS.AnswerMemory = {
    NON_REUSABLE_CATEGORIES,
    normalizeQuestion,
    makeAnswerKey,
    loadAllAnswers,
    findStoredAnswer,
    saveConfirmedAnswer,
    attachCorrectionWatcher,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = NS.AnswerMemory;
  }
})();

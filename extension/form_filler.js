(() => {
  "use strict";
  const NS = (globalThis.CareerOS = globalThis.CareerOS || {});

  let isExtensionWriting = false;
  const manuallyEditedElements = new WeakSet();

  function attachManualEditProtector(el) {
    if (!el || el.dataset?.careerosManualGuard === "1") return;
    try { el.dataset.careerosManualGuard = "1"; } catch (_) { return; }
    const markManual = (ev) => {
      if (isExtensionWriting) return;
      if (ev && ev.isTrusted === false) return;
      manuallyEditedElements.add(el);
    };
    el.addEventListener("input", markManual, true);
    el.addEventListener("change", markManual, true);
  }

  function markManualEditForTest(el) {
    if (el) manuallyEditedElements.add(el);
  }

  function sleep(ms) {
    return new Promise((r) => setTimeout(r, ms));
  }

  function clickRadioOrToggle(grp, desiredAnswer) {
    const target = String(desiredAnswer || "").trim().toLowerCase();
    if (!grp || !target) return false;

    const radios = Array.from(grp.querySelectorAll("input[type='radio']"));
    if (radios.length) {
      if (radios.some((r) => r.checked)) return "ALREADY_FILLED";
      for (const r of radios) {
        const lbl = (NS.FormDetector?.readContainerQuestionText?.(r) || r.value || "").toLowerCase();
        if (lbl === target || lbl.includes(target) || target.includes(lbl)) {
          NS.DropdownEngine.clickLikeHuman(r);
          if (!r.checked) {
            r.checked = true;
            r.dispatchEvent(new Event("change", { bubbles: true }));
          }
          return Boolean(r.checked);
        }
      }
      return false;
    }

    const ynBtns = Array.from(grp.querySelectorAll("button")).filter((b) =>
      ["yes", "no", "true", "false", "i agree", "decline"].includes((b.innerText || "").trim().toLowerCase())
    );
    if (ynBtns.length) {
      const btn = ynBtns.find((b) => (b.innerText || "").trim().toLowerCase() === target || (b.innerText || "").trim().toLowerCase().includes(target));
      if (btn) {
        NS.DropdownEngine.clickLikeHuman(btn);
        return true;
      }
    }
    return false;
  }

  async function fillSingleControl(ctx, mapped, plan, profile, jobMeta) {
    const el = ctx.element;
    const FS = NS.FormValidator.FIELD_STATUS;
    const de = NS.DropdownEngine;
    attachManualEditProtector(el);

    if (manuallyEditedElements.has(el)) {
      return {
        element: el,
        mapped,
        category: plan.category,
        status: FS.ALREADY_FILLED,
        detail: "Preserved user manual edit",
      };
    }

    if (mapped.canonicalField === "search_ignore" || el.disabled || el.readOnly) {
      return { element: el, mapped, category: plan.category, status: FS.NOT_APPLICABLE, detail: "Ignored / read-only" };
    }

    if (ctx.controlType === "file") {
      if (mapped.canonicalField === "non_resume_file") {
        return { element: el, mapped, category: plan.category, status: FS.NOT_APPLICABLE, detail: "Non-resume file field" };
      }
      const up = await NS.ResumeUploader.uploadResumeToField(el, profile);
      return { element: el, mapped, category: plan.category, status: up.status, detail: up.detail, resumeOutcome: up };
    }

    if (!plan.autoFillAllowed || plan.answer == null || plan.answer === "") {
      const already = NS.FormValidator.hasNonEmptyValue(el, ctx.controlType);
      return {
        element: el,
        mapped,
        category: plan.category,
        status: already ? FS.ALREADY_FILLED : plan.category === "G_UNKNOWN" ? FS.UNKNOWN_FIELD : FS.NEEDS_REVIEW,
        detail: plan.reason || "Review / confirm manually",
      };
    }

    if (ctx.controlType === "select" || ctx.controlType === "select-one" || ctx.controlType === "custom_select") {
      const res = await de.selectDropdown(el, mapped.canonicalField, plan.answer, ctx.questionLabel);
      return {
        element: el,
        mapped,
        category: plan.category,
        status: res.status,
        detail: res.selectedText || res.status,
      };
    }

    if (ctx.controlType === "radio") {
      const grp = el.closest?.("fieldset, [role='radiogroup'], [class*='field' i], [class*='question' i], div") || el.parentElement;
      const done = clickRadioOrToggle(grp, plan.answer);
      return {
        element: el,
        mapped,
        category: plan.category,
        status: done === "ALREADY_FILLED" ? FS.ALREADY_FILLED : done ? FS.FILLED_SUCCESSFULLY : FS.NEEDS_REVIEW,
        detail: done ? String(plan.answer) : "Radio option not matched",
      };
    }

    if (ctx.controlType === "checkbox") {
      if (el.checked) return { element: el, mapped, category: plan.category, status: FS.ALREADY_FILLED, detail: "Checked" };
      const ansLow = String(plan.answer).toLowerCase();
      if (["yes", "true", "checked", "agree", "1"].some((t) => ansLow.includes(t))) {
        de.clickLikeHuman(el);
        if (!el.checked) {
          el.checked = true;
          el.dispatchEvent(new Event("change", { bubbles: true }));
        }
        return { element: el, mapped, category: plan.category, status: el.checked ? FS.FILLED_SUCCESSFULLY : FS.NEEDS_REVIEW, detail: "Checked" };
      }
      return { element: el, mapped, category: plan.category, status: FS.NEEDS_REVIEW, detail: "Requires confirmation" };
    }

    // Text, Email, Tel, Url, Date, Textarea
    if (String(el.value || "").trim()) {
      return { element: el, mapped, category: plan.category, status: FS.ALREADY_FILLED, detail: String(el.value).slice(0, 60) };
    }

    let finalVal = String(plan.answer);
    if (ctx.controlType === "date") {
      if (mapped.canonicalField === "graduation_date") finalVal = `${profile?.education?.expected_graduation || "2028"}-05-15`;
      else if (mapped.canonicalField === "start_date") finalVal = "2027-05-15";
    }
    if (el.maxLength > 0 && finalVal.length > el.maxLength) {
      finalVal = finalVal.slice(0, el.maxLength);
    }

    de.setNativeValue(el, finalVal);
    el.dispatchEvent(new Event("blur", { bubbles: true }));
    await sleep(40);
    const stuck = String(el.value || "").trim().length > 0;
    return {
      element: el,
      mapped,
      category: plan.category,
      status: stuck ? FS.FILLED_SUCCESSFULLY : FS.NEEDS_REVIEW,
      detail: stuck ? finalVal.slice(0, 60) : "Value rejected by field",
    };
  }

  async function runFormAutomation({ matchedJob = null, allowAi = false, dryRunAnalyseOnly = false, onCorrection = null } = {}) {
    const profile = await NS.ProfileManager.loadProfile();
    const jobMeta = {
      ...(NS.FormDetector.detectCompanyAndTitle(matchedJob) || {}),
      location: matchedJob?.location || NS.FormDetector.detectJobLocation?.() || "",
      cover_letter: matchedJob?.cover_letter || "",
      description: matchedJob?.description || "",
    };

    const records = [];
    const seenElements = new Set();
    let resumeOutcome = null;

    const executePass = async () => {
      const analysis = NS.FormDetector.analysePage(matchedJob);
      const handledRadios = new Set();
      isExtensionWriting = true;

      try {
        for (const ctx of analysis.contexts) {
          const el = ctx.element;
          attachManualEditProtector(el);
          if (seenElements.has(el)) continue;
          if (el.type === "radio") {
            const rKey = el.name || ctx.questionLabel || "radio";
            if (handledRadios.has(rKey)) continue;
            handledRadios.add(rKey);
          }
          seenElements.add(el);

          const mapped = NS.SemanticFieldMapper.classifyField(ctx);
          const plan = await NS.QuestionIntelligence.resolveQuestionPlan(ctx, mapped, profile, jobMeta, allowAi);

          if (dryRunAnalyseOnly) {
            records.push({
              element: el,
              mapped,
              category: plan.category,
              status: plan.autoFillAllowed ? FS_READY_CHECK() : FS_UNKNOWN_OR_REVIEW(plan),
              detail: plan.reason || (plan.answer ? `Will fill with verified profile (${plan.source || "profile"})` : "Ready to fill"),
            });
            continue;
          }

          const outcome = await fillSingleControl(ctx, mapped, plan, profile, jobMeta);
          if (outcome.resumeOutcome) resumeOutcome = outcome.resumeOutcome;
          records.push(outcome);

          if (NS.AnswerMemory && typeof onCorrection === "function") {
            NS.AnswerMemory.attachCorrectionWatcher(
              el,
              {
                questionLabel: ctx.questionLabel,
                canonicalField: mapped.canonicalField,
                questionCategory: plan.category,
              },
              onCorrection
            );
          }
        }
      } finally {
        isExtensionWriting = false;
      }
      return analysis;
    };

    function FS_READY_CHECK() {
      return NS.FormValidator.FIELD_STATUS.NEEDS_REVIEW;
    }
    function FS_UNKNOWN_OR_REVIEW(plan) {
      return plan.category === "G_UNKNOWN" ? NS.FormValidator.FIELD_STATUS.UNKNOWN_FIELD : NS.FormValidator.FIELD_STATUS.NEEDS_REVIEW;
    }

    const pass1 = await executePass();
    if (!dryRunAnalyseOnly) {
      // Wait for cascading dependent fields (e.g. Country -> State / Work Auth) and fill newly visible fields
      await sleep(650);
      await executePass();
    }

    const report = NS.FormValidator.validateFormState(
      records,
      { platform: pass1.platform, company: pass1.company, jobTitle: pass1.jobTitle },
      resumeOutcome
    );
    return { report, records, profile };
  }

  NS.FormFiller = {
    runFormAutomation,
    fillSingleControl,
    markManualEditForTest,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = NS.FormFiller;
  }
})();

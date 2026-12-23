(() => {
  "use strict";
  const NS = (globalThis.CareerOS = globalThis.CareerOS || {});

  const FIELD_STATUS = {
    FILLED_SUCCESSFULLY: "FILLED_SUCCESSFULLY",
    ALREADY_FILLED: "ALREADY_FILLED",
    NEEDS_REVIEW: "NEEDS_REVIEW",
    UNKNOWN_FIELD: "UNKNOWN_FIELD",
    DROPDOWN_FAILED: "DROPDOWN_FAILED",
    UPLOAD_FAILED: "UPLOAD_FAILED",
    VALIDATION_ERROR: "VALIDATION_ERROR",
    NOT_APPLICABLE: "NOT_APPLICABLE",
  };

  function detectVisibleErrorForField(el) {
    if (!el) return "";
    if (el.getAttribute?.("aria-invalid") === "true") {
      const descId = el.getAttribute("aria-describedby");
      if (descId) {
        const msgEl = document.getElementById(descId) || el.getRootNode?.()?.getElementById?.(descId);
        if (msgEl?.innerText) return msgEl.innerText.trim().slice(0, 120);
      }
      return "Marked aria-invalid=true by form";
    }
    if (typeof el.checkValidity === "function" && el.willValidate && !el.checkValidity()) {
      return el.validationMessage || "HTML5 validation error";
    }
    const container = el.closest?.("[data-automation-id='formField'], [class*='field' i], [class*='question' i], .form-group");
    const errNode = container?.querySelector?.("[role='alert'], [class*='error' i], [data-automation-id*='error' i]");
    if (errNode && NS.FormDetector?.isVisible?.(errNode) && (errNode.innerText || "").trim()) {
      return errNode.innerText.trim().slice(0, 120);
    }
    return "";
  }

  function hasNonEmptyValue(el, controlType) {
    if (!el) return false;
    if (controlType === "file") return Boolean(el.files && el.files.length > 0);
    if (controlType === "checkbox" || controlType === "radio") {
      const grp = el.closest?.("fieldset, [role='radiogroup'], [class*='field' i], [class*='question' i]");
      if (grp) {
        return Array.from(grp.querySelectorAll(`input[type='${controlType}']`)).some((x) => x.checked);
      }
      return Boolean(el.checked);
    }
    if (el.tagName === "SELECT") {
      const txt = (el.options[el.selectedIndex]?.text || "").trim();
      return Boolean(el.value) && !NS.DropdownEngine?.isPlaceholderOptionText?.(txt);
    }
    if (controlType === "custom_select") {
      const disp = NS.DropdownEngine?.readCustomSelectDisplayValue?.(el) || "";
      return Boolean(disp) && !NS.DropdownEngine?.isPlaceholderOptionText?.(disp);
    }
    return Boolean(String(el.value || "").trim());
  }

  function validateFormState(fieldRecords, pageMeta = {}, resumeOutcome = null) {
    const fd = NS.FormDetector;
    const sm = NS.SemanticFieldMapper;
    const qi = NS.QuestionIntelligence;

    const recordMap = new Map();
    for (const r of fieldRecords || []) {
      if (r?.element) recordMap.set(r.element, r);
    }

    const analysis = fd ? fd.analysePage() : { contexts: [] };
    const validatedFields = [];
    const groupedRadioNames = new Set();

    for (const ctx of analysis.contexts) {
      const el = ctx.element;
      if (el.type === "radio") {
        const key = el.name || ctx.questionLabel || "radio";
        if (groupedRadioNames.has(key)) continue;
        groupedRadioNames.add(key);
      }

      const prevRec = recordMap.get(el);
      const mapped = prevRec?.mapped || (sm ? sm.classifyField(ctx) : { canonicalField: "unknown" });
      const qCat = prevRec?.category || (qi ? qi.classifyQuestionCategory(mapped.canonicalField, ctx) : "G_UNKNOWN");
      const errMsg = detectVisibleErrorForField(el);
      const populated = hasNonEmptyValue(el, ctx.controlType);

      let status = prevRec?.status || FIELD_STATUS.NOT_APPLICABLE;
      let detail = prevRec?.detail || "";

      if (mapped.canonicalField === "search_ignore" || mapped.canonicalField === "non_resume_file" || el.disabled || el.readOnly) {
        status = FIELD_STATUS.NOT_APPLICABLE;
      } else if (errMsg) {
        status = mapped.canonicalField === "resume" ? FIELD_STATUS.UPLOAD_FAILED : FIELD_STATUS.VALIDATION_ERROR;
        detail = errMsg;
      } else if (mapped.canonicalField === "resume") {
        if (resumeOutcome?.status === FIELD_STATUS.UPLOAD_FAILED) {
          status = FIELD_STATUS.UPLOAD_FAILED;
          detail = resumeOutcome.detail;
        } else if (populated) {
          status = prevRec?.status === FIELD_STATUS.FILLED_SUCCESSFULLY ? FIELD_STATUS.FILLED_SUCCESSFULLY : FIELD_STATUS.ALREADY_FILLED;
          detail = resumeOutcome?.fileName || el.files?.[0]?.name || "Attached";
        } else {
          status = FIELD_STATUS.UPLOAD_FAILED;
          detail = "Resume file not attached";
        }
      } else if (prevRec?.status === FIELD_STATUS.DROPDOWN_FAILED && !populated) {
        status = FIELD_STATUS.DROPDOWN_FAILED;
      } else if (populated) {
        status = prevRec?.status === FIELD_STATUS.FILLED_SUCCESSFULLY ? FIELD_STATUS.FILLED_SUCCESSFULLY : FIELD_STATUS.ALREADY_FILLED;
        if (!detail) detail = ctx.controlType === "checkbox" || ctx.controlType === "radio" ? "Selected" : String(el.value || NS.DropdownEngine?.readCustomSelectDisplayValue?.(el) || "").slice(0, 80);
      } else if (
        qCat === "E_LEGAL_DECLARATIONS" ||
        qCat === "F_SENSITIVE_DISCLOSURES" ||
        mapped.canonicalField === "postal_code" ||
        mapped.canonicalField === "gpa_or_grades" ||
        prevRec?.status === FIELD_STATUS.NEEDS_REVIEW
      ) {
        status = FIELD_STATUS.NEEDS_REVIEW;
        detail = prevRec?.detail || "Requires explicit user review / confirmation";
      } else {
        status = mapped.canonicalField === "unknown" ? FIELD_STATUS.UNKNOWN_FIELD : FIELD_STATUS.NEEDS_REVIEW;
        detail = prevRec?.detail || "Left blank — review manually";
      }

      validatedFields.push({
        label: (ctx.questionLabel || mapped.canonicalField || "Field").slice(0, 90),
        canonicalField: mapped.canonicalField,
        category: qCat,
        controlType: ctx.controlType,
        required: ctx.required,
        status,
        detail,
        options: (ctx.options || []).slice(0, 12),
      });
    }

    const actionable = validatedFields.filter((f) => f.status !== FIELD_STATUS.NOT_APPLICABLE);
    const filledCount = actionable.filter((f) => f.status === FIELD_STATUS.FILLED_SUCCESSFULLY).length;
    const alreadyFilledCount = actionable.filter((f) => f.status === FIELD_STATUS.ALREADY_FILLED).length;
    const optionalUnanswered = actionable.filter(
      (f) =>
        !f.required &&
        (f.category === "F_SENSITIVE_DISCLOSURES" ||
          (f.status === FIELD_STATUS.NEEDS_REVIEW || f.status === FIELD_STATUS.UNKNOWN_FIELD))
    );
    const optionalUnansweredCount = optionalUnanswered.length;
    const needsReviewCount = actionable.filter((f) => f.status === FIELD_STATUS.NEEDS_REVIEW).length;
    const unknownCount = actionable.filter((f) => f.status === FIELD_STATUS.UNKNOWN_FIELD).length;
    const dropdownFailedCount = actionable.filter((f) => f.status === FIELD_STATUS.DROPDOWN_FAILED).length;
    const uploadFailedCount = actionable.filter((f) => f.status === FIELD_STATUS.UPLOAD_FAILED).length;
    const validationErrorCount = actionable.filter((f) => f.status === FIELD_STATUS.VALIDATION_ERROR).length;
    const unresolvedRequired = actionable.filter(
      (f) =>
        f.required &&
        f.category !== "F_SENSITIVE_DISCLOSURES" &&
        ![FIELD_STATUS.FILLED_SUCCESSFULLY, FIELD_STATUS.ALREADY_FILLED].includes(f.status)
    );
    const manualReviewCount = actionable.filter(
      (f) =>
        (f.category === "E_LEGAL_DECLARATIONS" || f.required) &&
        f.status === FIELD_STATUS.NEEDS_REVIEW
    ).length;

    const totalDetected = actionable.length;
    const completedTotal = filledCount + alreadyFilledCount;
    const completionPercent = totalDetected > 0 ? Math.round((completedTotal / totalDetected) * 100) : 0;

    let resumeStatus = "NO_RESUME_FIELD";
    const resumeFields = actionable.filter((f) => f.canonicalField === "resume");
    if (resumeFields.length) {
      resumeStatus = resumeFields.some((f) => f.status === FIELD_STATUS.UPLOAD_FAILED)
        ? "UPLOAD_FAILED"
        : "Uploaded";
    }

    const validationStatus =
      unresolvedRequired.length > 0 || dropdownFailedCount > 0 || uploadFailedCount > 0 || validationErrorCount > 0
        ? "ACTION_REQUIRED"
        : "READY FOR REVIEW";

    return {
      platform: pageMeta.platform || analysis.platform || "Unknown",
      company: pageMeta.company || analysis.company || "",
      jobTitle: pageMeta.jobTitle || analysis.jobTitle || "",
      url: typeof window !== "undefined" ? window.location.href : "",
      analyzedAt: new Date().toISOString(),
      totalDetected,
      filledCount,
      alreadyFilledCount,
      optionalUnansweredCount,
      manualReviewCount,
      needsReviewCount,
      unknownCount,
      dropdownFailedCount,
      uploadFailedCount,
      validationErrorCount,
      unresolvedRequiredCount: unresolvedRequired.length,
      completionPercent,
      resumeStatus,
      validationStatus,
      fields: validatedFields.slice(0, 80),
    };
  }

  NS.FormValidator = {
    FIELD_STATUS,
    validateFormState,
    hasNonEmptyValue,
    detectVisibleErrorForField,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = NS.FormValidator;
  }
})();

(() => {
  "use strict";
  const NS = (globalThis.CareerOS = globalThis.CareerOS || {});

  function sleep(ms) {
    return new Promise((r) => setTimeout(r, ms));
  }

  function clickLikeHuman(el) {
    if (!el) return;
    try { el.scrollIntoView({ block: "nearest", inline: "nearest" }); } catch (_) {}
    const opts = { bubbles: true, cancelable: true, view: window, button: 0 };
    try { el.dispatchEvent(new PointerEvent("pointerdown", opts)); } catch (_) {}
    el.dispatchEvent(new MouseEvent("mousedown", opts));
    try { el.dispatchEvent(new PointerEvent("pointerup", opts)); } catch (_) {}
    el.dispatchEvent(new MouseEvent("mouseup", opts));
    el.dispatchEvent(new MouseEvent("click", opts));
  }

  function setNativeValue(el, value) {
    if (!el || value == null) return false;
    const proto =
      el.tagName === "TEXTAREA"
        ? window.HTMLTextAreaElement.prototype
        : el.tagName === "SELECT"
        ? window.HTMLSelectElement.prototype
        : window.HTMLInputElement.prototype;
    const desc = Object.getOwnPropertyDescriptor(proto, "value");
    if (desc && desc.set) {
      desc.set.call(el, value);
    } else {
      el.value = value;
    }
    try {
      el.dispatchEvent(new InputEvent("input", { bubbles: true, cancelable: true, inputType: "insertText", data: String(value) }));
    } catch (_) {
      el.dispatchEvent(new Event("input", { bubbles: true }));
    }
    el.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  function buildSynonymCandidates(canonicalField, rawAnswer, questionText = "") {
    const base = String(rawAnswer || "").trim();
    const list = [];
    if (base) list.push(base);

    const add = (...vals) => {
      for (const v of vals) {
        if (v && !list.includes(v)) list.push(v);
      }
    };

    switch (canonicalField) {
      case "country":
        add("India", "IN", "Republic of India");
        break;
      case "country_code":
        add("India (+91)", "+91 (India)", "India +91", "+91", "India");
        break;
      case "state":
        add("Uttar Pradesh", "UP");
        break;
      case "city":
      case "location_preference":
        add("Kanpur", "Bengaluru", "Bangalore", "India", "Remote", "Noida", "Hyderabad");
        break;
      case "nationality":
        add("Indian", "India");
        break;
      case "degree":
        add("Bachelor of Technology", "B.Tech", "Bachelor's Degree", "Bachelors", "Bachelor", "Undergraduate", "B.E.");
        break;
      case "major":
      case "specialisation":
        add("Computer Science Engineering with Artificial Intelligence", "Computer Science & Engineering", "Computer Science", "Artificial Intelligence", "Software Engineering", "Information Technology");
        break;
      case "university":
      case "college":
        add("Pranveer Singh Institute of Technology (PSIT)", "Pranveer Singh Institute of Technology", "PSIT", "AKTU", "Dr. A.P.J. Abdul Kalam Technical University", "Other");
        break;
      case "graduation_year":
        add("2028");
        break;
      case "graduation_month":
        add("May", "05", "June");
        break;
      case "how_did_you_hear":
      case "referral_source":
        add("Company Careers Website", "Company Website", "PayPal Careers", "Careers Website", "Careers Page", "Job Board", "LinkedIn", "Online Job Board", "Internet Search", "Other");
        break;
      case "previous_employee":
        add("No", "I have never worked", "Never");
        break;
      case "work_authorisation":
      case "sponsorship":
      case "relocation":
      case "currently_enrolled":
      case "privacy_consent":
      case "plagiarism_declaration":
        add(base, base.toLowerCase().startsWith("y") ? "Yes" : "No", base.toLowerCase().startsWith("y") ? "I Agree" : "No", "Confirm", "Accept");
        break;
      case "remote_preference":
        add("Hybrid", "Remote", "Onsite", "Open");
        break;
      case "gender":
      case "disability":
      case "race_ethnicity":
      case "veteran":
        // Strictly match exact user-consented disclosure string + neutral equivalent only if user chose decline
        if (/decline|prefer not|do not wish/i.test(base)) {
          add("Decline to self-identify", "Prefer not to say", "I do not wish to answer", "Prefer not to disclose");
        }
        break;
      default:
        break;
    }

    if (/years of .*experience/i.test(questionText)) {
      add("0", "0-1", "Less than 1", "Fresher", "None");
    }
    return list;
  }

  function matchDropdownOption(canonicalField, rawAnswer, options, questionText = "") {
    if (!Array.isArray(options) || !options.length || !rawAnswer) return null;
    const candidates = buildSynonymCandidates(canonicalField, rawAnswer, questionText);
    const norm = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9+]+/g, " ").trim();
    const isFalsePositiveOpt = (optNorm) => {
      if (canonicalField === "country" || canonicalField === "country_code") {
        if (/\b(british indian ocean|indiana|indonesia)\b/.test(optNorm)) return true;
        if (canonicalField === "country_code" && /\+91\d/.test(optNorm)) return true;
      }
      return false;
    };

    // 1. Exact case-insensitive match
    for (const c of candidates) {
      const nc = norm(c);
      const exact = options.find((opt) => !isFalsePositiveOpt(norm(opt)) && norm(opt) === nc);
      if (exact) return exact;
    }
    // 2. Prefix / startsWith match
    for (const c of candidates) {
      const nc = norm(c);
      if (nc.length < 2) continue;
      const pref = options.find(
        (opt) => !isFalsePositiveOpt(norm(opt)) && (norm(opt).startsWith(nc) || (nc.startsWith(norm(opt)) && norm(opt).length >= 2))
      );
      if (pref) return pref;
    }
    // 3. Substring / word boundary match
    for (const c of candidates) {
      const nc = norm(c);
      if (nc.length < 2) continue;
      const sub = options.find((opt) => {
        const no = norm(opt);
        if (isFalsePositiveOpt(no)) return false;
        return no.includes(nc) || (no.length >= 4 && nc.includes(no));
      });
      if (sub) return sub;
    }
    return null;
  }

  function isPlaceholderOptionText(text) {
    const t = String(text || "").trim().toLowerCase();
    return !t || /^(select|please select|select one|select\.\.\.|choose|choose\.\.\.|make a selection|--.*--|none selected)$/i.test(t);
  }

  function readCustomSelectDisplayValue(trigger) {
    const container =
      trigger.closest?.("[data-automation-id='selectWidget'], [class*='control' i], .select-shell, [role='combobox']") ||
      trigger;
    const selectedTag = container.querySelector?.(
      "[class*='singleValue' i], [class*='selected' i], [data-automation-id='selectedItem'], span[class*='value' i]"
    );
    const txt = (selectedTag?.innerText || trigger.value || container.innerText || "").trim();
    return txt;
  }

  function findVisibleOptions(beforeSet, trigger) {
    const fd = NS.FormDetector;
    const queryDeep = fd?.querySelectorAllDeep || ((root, sel) => Array.from(root.querySelectorAll(sel)));
    const isVis = fd?.isVisible || ((e) => Boolean(e && (e.offsetWidth || e.offsetHeight || e.getClientRects().length)));

    const selectors = [
      "[role='listbox'] [role='option']",
      "div[role='option']",
      "li[role='option']",
      "[role='listbox'] li",
      "[data-radix-popper-content-wrapper] [role='option']",
      "[data-radix-collection-item][role='option']",
      "[role='menuitemradio']",
      "[id^='headlessui-listbox-options'] [role='option']",
      "[id^='headlessui-combobox-options'] [role='option']",
      "[data-headlessui-state] [role='option']",
      "[data-automation-id='promptOption']",
      "[id*='react-select'][id*='option']",
      "[class*='select__option' i]",
      "[class*='dropdown-item' i]",
      "[class*='menu-item' i]",
    ].join(", ");

    // Prefer aria-controls listbox if explicitly linked
    const ctrlId = trigger.getAttribute?.("aria-controls") || trigger.getAttribute?.("aria-owns");
    if (ctrlId) {
      const lb = document.getElementById(ctrlId) || trigger.getRootNode?.()?.getElementById?.(ctrlId);
      if (lb) {
        const scoped = Array.from(lb.querySelectorAll("[role='option'], li, div[data-value]")).filter(
          (o) => isVis(o) && (o.innerText || "").trim()
        );
        if (scoped.length) return scoped;
      }
    }

    const all = queryDeep(document, selectors).filter((el) => {
      if (!isVis(el)) return false;
      const txt = (el.innerText || "").trim().toLowerCase();
      return txt && !/^(no options|loading|searching|type to search|no results)/.test(txt);
    });
    const fresh = all.filter((el) => !beforeSet.has(el));
    return fresh.length ? fresh : all;
  }

  function findSearchInputInsideOpenMenu(trigger) {
    const fd = NS.FormDetector;
    const queryDeep = fd?.querySelectorAllDeep || ((root, sel) => Array.from(root.querySelectorAll(sel)));
    const isVis = fd?.isVisible || (() => true);
    if (trigger.tagName === "INPUT") return trigger;
    const searchInputs = queryDeep(
      document,
      "[role='listbox'] input, [class*='dropdown' i] input[type='search'], [class*='dropdown' i] input[type='text'], [data-automation-id='searchBox'] input"
    ).filter((el) => isVis(el) && el !== trigger);
    return searchInputs[0] || null;
  }

  async function selectNativeDropdown(sel, canonicalField, rawAnswer, questionText) {
    const curText = (sel.options[sel.selectedIndex]?.text || "").trim();
    if (sel.value && !isPlaceholderOptionText(curText)) {
      return { ok: true, status: "ALREADY_FILLED", selectedText: curText };
    }
    const enabledOpts = Array.from(sel.options).filter((o) => !o.disabled && String(o.value || "") !== "");
    const optionTexts = enabledOpts.map((o) => (o.textContent || o.innerText || "").trim()).filter(Boolean);
    const matched = matchDropdownOption(canonicalField, rawAnswer, optionTexts, questionText);
    if (!matched) {
      return { ok: false, status: "NEEDS_REVIEW", selectedText: "", availableOptions: optionTexts.slice(0, 20) };
    }
    const optEl = enabledOpts.find((o) => (o.textContent || o.innerText || "").trim() === matched);
    if (!optEl) return { ok: false, status: "DROPDOWN_FAILED", selectedText: "" };

    optEl.selected = true;
    setNativeValue(sel, optEl.value);
    await sleep(120);
    const verified = (sel.options[sel.selectedIndex]?.text || "").trim() === matched || sel.value === optEl.value;
    return {
      ok: verified,
      status: verified ? "FILLED_SUCCESSFULLY" : "DROPDOWN_FAILED",
      selectedText: matched,
    };
  }

  async function selectCustomDropdown(trigger, canonicalField, rawAnswer, questionText) {
    const curDisplay = readCustomSelectDisplayValue(trigger);
    const matchedCur = matchDropdownOption(canonicalField, rawAnswer, [curDisplay], questionText);
    if (curDisplay && !isPlaceholderOptionText(curDisplay) && matchedCur) {
      return { ok: true, status: "ALREADY_FILLED", selectedText: curDisplay };
    }

    const searchQueries = buildSynonymCandidates(canonicalField, rawAnswer, questionText).slice(0, 3);

    for (let attempt = 0; attempt < 2; attempt++) {
      const fd = NS.FormDetector;
      const queryDeep = fd?.querySelectorAllDeep || ((r, s) => Array.from(r.querySelectorAll(s)));
      const beforeSet = new Set(queryDeep(document, "[role='option'], li[role='option'], [role='listbox'] li, [data-automation-id='promptOption']"));

      trigger.focus?.();
      clickLikeHuman(trigger);
      if (trigger.tagName === "INPUT" && attempt > 0) {
        trigger.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", keyCode: 40, bubbles: true }));
      }
      await sleep(340);

      let candidates = findVisibleOptions(beforeSet, trigger);
      const searchBox = findSearchInputInsideOpenMenu(trigger);
      if ((!candidates.length || candidates.length > 25) && searchBox) {
        for (const qStr of searchQueries) {
          setNativeValue(searchBox, qStr);
          await sleep(450);
          candidates = findVisibleOptions(beforeSet, trigger);
          if (candidates.length > 0 && candidates.length <= 25) break;
        }
      }

      if (!candidates.length) {
        document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", keyCode: 27, bubbles: true }));
        await sleep(160);
        continue;
      }

      const optTexts = candidates.map((o) => (o.innerText || "").trim()).filter(Boolean);
      const chosenText = matchDropdownOption(canonicalField, rawAnswer, optTexts, questionText);
      if (!chosenText) {
        document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", keyCode: 27, bubbles: true }));
        return { ok: false, status: "NEEDS_REVIEW", selectedText: "", availableOptions: optTexts.slice(0, 20) };
      }

      const targetOpt = candidates.find((o) => (o.innerText || "").trim() === chosenText);
      if (targetOpt) {
        clickLikeHuman(targetOpt);
        await sleep(260);
        const afterDisplay = readCustomSelectDisplayValue(trigger);
        const stuck =
          Boolean(matchDropdownOption(canonicalField, rawAnswer, [afterDisplay], questionText)) ||
          trigger.getAttribute?.("aria-expanded") === "false";
        if (stuck || afterDisplay.toLowerCase().includes(chosenText.toLowerCase().slice(0, 6))) {
          return { ok: true, status: "FILLED_SUCCESSFULLY", selectedText: chosenText };
        }
      }
    }

    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", keyCode: 27, bubbles: true }));
    return { ok: false, status: "DROPDOWN_FAILED", selectedText: "" };
  }

  async function selectDropdown(el, canonicalField, rawAnswer, questionText = "") {
    if (!el) return { ok: false, status: "DROPDOWN_FAILED" };
    if (el.tagName === "SELECT") {
      return selectNativeDropdown(el, canonicalField, rawAnswer, questionText);
    }
    return selectCustomDropdown(el, canonicalField, rawAnswer, questionText);
  }

  NS.DropdownEngine = {
    clickLikeHuman,
    setNativeValue,
    buildSynonymCandidates,
    matchDropdownOption,
    isPlaceholderOptionText,
    readCustomSelectDisplayValue,
    selectNativeDropdown,
    selectCustomDropdown,
    selectDropdown,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = NS.DropdownEngine;
  }
})();

(() => {
  "use strict";
  const NS = (globalThis.CareerOS = globalThis.CareerOS || {});

  const EXTENSION_HOST_ROOT_ID = "job-agent-floating-root";

  const KNOWN_APPLICATION_HOSTS = [
    "ashbyhq.com",
    "greenhouse.io",
    "lever.co",
    "myworkdayjobs.com",
    "myworkdaysite.com",
    "eightfold.ai",
    "smartrecruiters.com",
    "oraclecloud.com",
    "careers.oracle.com",
    "successfactors.com",
    "successfactors.eu",
    "icims.com",
    "taleo.net",
    "paypal.com",
    "pypl",
    "amazon.jobs",
    "careers.microsoft.com",
    "google.com/about/careers",
    "careers.google.com",
    "salesforce.com",
    "linkedin.com/jobs",
    "internshala.com",
    "unstop.com",
    "wellfound.com",
    "foundit.in",
    "monsterindia.com",
    "cutshort.io",
    "freshersworld.com",
    "glassdoor.",
    "indeed.com",
    "atlassian.com",
    "stripe.com",
    "databricks.com",
    "robinhood.com",
    "coinbase.com",
    "figma.com",
    "netflix.",
    "adobe.",
    "nvidia.",
    "amd.com",
    "qualcomm.",
    "arm.com",
    "sap.com",
    "servicenow.",
    "paypal.",
    "visa.com",
    "mastercard.",
    "jpmorgan",
    "goldmansachs.",
    "bloomberg.",
    "uber.com",
    "airbnb.",
    "spotify.",
    "dell.com",
    "jobs.hp.com",
    "samsung.",
    "siemens.",
    "bosch.",
    "accenture.",
    "deloitte.",
    "ey.com",
    "pwc.",
    "kpmg.",
    "tcs.com",
    "infosys.",
    "wipro.",
    "hcltech.",
    "capgemini.",
    "cognizant.",
    "zoho.",
    "freshworks.",
    "razorpay.",
    "phonepe.",
    "flipkart",
    "meesho.",
    "swiggy.",
    "zomato.",
    "groww.",
    "cred.club",
    "browserstack.",
    "postman.",
    "mongodb.",
    "snowflake.",
    "openai.",
    "gitlab.",
    "github.careers",
    "cloudflare.",
    "canonical.com",
    "careerhound.io",
  ];

  function querySelectorAllDeep(root, selector, maxDepth = 6) {
    const results = [];
    const seen = new Set();

    function walk(node, depth) {
      if (!node || depth > maxDepth) return;
      try {
        for (const el of node.querySelectorAll(selector)) {
          if (!seen.has(el)) {
            seen.add(el);
            results.push(el);
          }
        }
      } catch (_) {}

      let allChildren = [];
      try {
        allChildren = node.querySelectorAll("*");
      } catch (_) {
        return;
      }
      for (const child of allChildren) {
        if (child.id === EXTENSION_HOST_ROOT_ID) continue;
        if (child.shadowRoot) {
          walk(child.shadowRoot, depth + 1);
        }
        if (child.tagName === "IFRAME") {
          try {
            if (child.contentDocument && child.contentDocument !== document) {
              walk(child.contentDocument, depth + 1);
            }
          } catch (_) {
            // Cross-origin iframe blocked cleanly by browser security boundary
          }
        }
      }
    }

    walk(root || document, 0);
    return results;
  }

  function isInExtensionHost(el) {
    let cur = el;
    while (cur) {
      if (cur.id === EXTENSION_HOST_ROOT_ID) return true;
      cur = cur.parentNode || cur.host || null;
    }
    return false;
  }

  function isVisible(el) {
    if (!el || isInExtensionHost(el)) return false;
    try {
      const style = window.getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden" || parseFloat(style.opacity || "1") === 0) {
        return false;
      }
      return Boolean(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
    } catch (_) {
      return false;
    }
  }

  function cleanText(s) {
    return String(s || "").replace(/\s+/g, " ").trim();
  }

  function detectPlatform(doc = document, loc = window.location) {
    const host = (loc.hostname || "").toLowerCase();
    const href = (loc.href || "").toLowerCase();

    if (host.includes("myworkdayjobs.com") || host.includes("myworkdaysite.com") || doc.querySelector("[data-automation-id='applyManually'], [data-automation-id*='workday' i]")) {
      return "Workday";
    }
    if (host.includes("paypal") || href.includes("paypal") || host.includes("eightfold.ai")) {
      return host.includes("paypal") || href.includes("paypal") ? "PayPal / Eightfold" : "Eightfold AI";
    }
    if (host.includes("greenhouse.io") || href.includes("gh_jid=") || doc.querySelector("#application_form")) {
      return "Greenhouse";
    }
    if (host.includes("lever.co")) return "Lever";
    if (host.includes("ashbyhq.com") || doc.querySelector(".ashby-application-form-question-container")) return "Ashby";
    if (host.includes("smartrecruiters.com")) return "SmartRecruiters";
    if (host.includes("oraclecloud.com") || host.includes("careers.oracle.com")) return "Oracle Recruiting";
    if (host.includes("successfactors")) return "SAP SuccessFactors";
    if (host.includes("icims.com")) return "iCIMS";
    if (host.includes("taleo.net")) return "Taleo";
    if (host.includes("amazon.jobs")) return "Amazon Jobs";
    if (host.includes("careers.microsoft.com")) return "Microsoft Careers";
    if (host.includes("google.com") && href.includes("career")) return "Google Careers";
    if (host.includes("salesforce.com") || href.includes("salesforce")) return "Salesforce Careers";
    if (host.includes("linkedin.com")) return "LinkedIn";

    const rootHtml = (doc.documentElement?.innerHTML || "").slice(0, 6000);
    if (doc.querySelector("[data-reactroot], #__next") || Object.keys(doc.body || {}).some((k) => k.startsWith("__react"))) {
      return "React Application Form";
    }
    if (doc.querySelector("[ng-version]")) return "Angular Application Form";
    if (/data-v-[a-f0-9]+/i.test(rootHtml)) return "Vue Application Form";
    return "Standard HTML Form";
  }

  function detectCompanyAndTitle(matchedJob = null, doc = document, loc = window.location) {
    if (matchedJob) {
      return {
        company: matchedJob.company || "Detected Employer",
        jobTitle: matchedJob.title || "Open Position",
      };
    }
    const metaSite = doc.querySelector("meta[property='og:site_name']")?.getAttribute("content");
    const h1 = doc.querySelector("h1")?.innerText;
    let company = cleanText(metaSite) || "";
    if (!company) {
      const host = (loc.hostname || "").replace(/^www\./, "").replace(/^careers\.|^jobs\./, "");
      const seg = host.split(".")[0];
      if (seg && !["greenhouse", "lever", "ashbyhq", "myworkdayjobs", "eightfold", "smartrecruiters", "icims", "taleo"].includes(seg)) {
        company = seg.charAt(0).toUpperCase() + seg.slice(1);
      } else {
        const pathPart = (loc.pathname || "").split("/").filter(Boolean)[0] || "";
        company = pathPart ? pathPart.replace(/[-_]/g, " ") : "Careers Portal";
      }
    }
    let jobTitle = cleanText(h1) || cleanText(doc.title).split("|")[0].split("-")[0].trim() || "Job Application";
    return {
      company: company.slice(0, 80),
      jobTitle: jobTitle.slice(0, 120),
    };
  }

  function isJobOrFormPage(data, matchedJob = null) {
    const host = (window.location.hostname || "").toLowerCase();
    const href = (window.location.href || "").toLowerCase();
    if (host.includes("streamlit.app")) return false;
    if (matchedJob) return true;
    if (KNOWN_APPLICATION_HOSTS.some((h) => host.includes(h) || href.includes(h))) return true;
    if (/(\/jobs?\/|\/careers?\/|\/apply|\/internships?\/|gh_jid=|application)/i.test(href)) return true;
    const hasFile = querySelectorAllDeep(document, "input[type='file']").length > 0;
    const hasEmail = querySelectorAllDeep(document, "input[type='email'], input[name*='email' i]").length > 0;
    return hasFile && hasEmail;
  }

  function getNearestSectionHeading(el) {
    let cur = el;
    for (let step = 0; step < 6 && cur; step++) {
      const sec = cur.closest?.("section, fieldset, [class*='section' i], [data-automation-id*='section' i], form > div");
      if (sec) {
        const hdr = sec.querySelector("h1, h2, h3, legend, [class*='section-title' i], [class*='heading' i]");
        if (hdr && hdr.innerText && hdr !== el && !sec.contains(el) === false) {
          const t = cleanText(hdr.innerText);
          if (t && t.length < 120) return t;
        }
      }
      cur = cur.parentElement;
    }
    return "";
  }

  function readContainerQuestionText(el) {
    const parts = [];
    const ariaBy = el.getAttribute?.("aria-labelledby");
    if (ariaBy) {
      for (const id of ariaBy.split(/\s+/)) {
        const node = el.getRootNode?.().getElementById?.(id) || document.getElementById(id);
        if (node?.innerText) parts.push(node.innerText);
      }
    }
    const ariaDesc = el.getAttribute?.("aria-describedby");
    if (ariaDesc) {
      for (const id of ariaDesc.split(/\s+/)) {
        const node = el.getRootNode?.().getElementById?.(id) || document.getElementById(id);
        if (node?.innerText && node.innerText.length < 220) parts.push(node.innerText);
      }
    }
    if (el.id) {
      try {
        const root = el.getRootNode?.() || document;
        const forLbl = root.querySelector?.(`label[for="${CSS.escape(el.id)}"]`) || document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
        if (forLbl?.innerText) parts.push(forLbl.innerText);
      } catch (_) {}
    }
    const wrapLbl = el.closest?.("label");
    if (wrapLbl?.innerText) parts.push(wrapLbl.innerText);

    const fieldset = el.closest?.("fieldset");
    if (fieldset) {
      const leg = fieldset.querySelector("legend");
      if (leg?.innerText) parts.push(leg.innerText);
    }

    const container =
      el.closest?.(
        "[data-automation-id='formField'], [class*='field' i], [class*='question' i], .select-shell, fieldset, .form-group, [role='group']"
      ) ||
      el.closest?.("div[class*='container']")?.parentElement ||
      el.parentElement;

    if (container) {
      const qNode = container.querySelector(
        "label, legend, [data-automation-id='fieldLabel'], [class*='label' i], [class*='questionTitle' i], [class*='question_heading' i], [class*='title' i], p, h3, h4, h5"
      );
      if (qNode && qNode.innerText && qNode !== el && !qNode.contains(el)) {
        parts.push(qNode.innerText);
      } else if (container.previousElementSibling?.innerText && container.previousElementSibling.innerText.length < 240) {
        parts.push(container.previousElementSibling.innerText);
      }
    }
    return cleanText(parts.join(" "));
  }

  function extractOptionsText(el) {
    if (!el) return [];
    if (el.tagName === "SELECT") {
      return Array.from(el.options || [])
        .filter((o) => !o.disabled && String(o.value || "").trim() !== "")
        .map((o) => cleanText(o.textContent || o.innerText || ""))
        .filter(Boolean);
    }
    if (el.type === "radio" || el.type === "checkbox") {
      const container = el.closest("fieldset, [role='radiogroup'], [class*='field' i], [class*='question' i]") || el.parentElement;
      if (container) {
        return Array.from(container.querySelectorAll("label"))
          .map((l) => cleanText(l.innerText))
          .filter(Boolean);
      }
    }
    return [];
  }

  function collectFormControls(root = document) {
    const raw = querySelectorAllDeep(
      root,
      "input, textarea, select, button[aria-haspopup='listbox'], [role='combobox'], [role='listbox']"
    );
    const controls = [];
    const seen = new Set();

    for (const el of raw) {
      if (seen.has(el) || isInExtensionHost(el)) continue;
      if (el.tagName === "INPUT" && ["hidden", "submit", "button", "reset", "image"].includes((el.type || "").toLowerCase())) {
        continue;
      }
      // File inputs may be visually wrapped in a visible dropzone
      const dropzone = el.type === "file" ? el.closest("[class*='dropzone' i], [class*='upload' i], [data-automation-id*='upload' i]") : null;
      if (!isVisible(el) && !(el.type === "file" && dropzone && isVisible(dropzone))) continue;
      seen.add(el);
      controls.push(el);
    }
    return controls;
  }

  function extractFieldContext(el, controls = [], index = 0) {
    const labelText = readContainerQuestionText(el);
    const ariaLabel = cleanText(el.getAttribute?.("aria-label") || "");
    const placeholder = cleanText(el.getAttribute?.("placeholder") || "");
    const nameAttr = cleanText(el.getAttribute?.("name") || "");
    const idAttr = cleanText(el.id || "");
    const autoId = cleanText(el.getAttribute?.("data-automation-id") || "");
    const autocomplete = cleanText(el.getAttribute?.("autocomplete") || "");
    const sectionHeading = getNearestSectionHeading(el);
    const options = extractOptionsText(el);

    const prevText = index > 0 ? readContainerQuestionText(controls[index - 1]) : "";
    const nextText = index + 1 < controls.length ? readContainerQuestionText(controls[index + 1]) : "";

    const primaryQuestion =
      labelText || ariaLabel || placeholder || (nameAttr || idAttr || autoId).replace(/[_-]+/g, " ");
    const combinedText = cleanText(
      [labelText, ariaLabel, placeholder, nameAttr, idAttr, autoId, autocomplete, options.join(" ")].join(" ")
    );

    const required = Boolean(
      el.required ||
        el.getAttribute?.("aria-required") === "true" ||
        /\*/.test(labelText || ariaLabel)
    );

    let controlType = (el.tagName || "").toLowerCase();
    if (controlType === "input") controlType = (el.type || "text").toLowerCase();
    if (controlType === "select") controlType = "select-one";
    if (el.getAttribute?.("role") === "combobox" || el.getAttribute?.("aria-haspopup") === "listbox") {
      controlType = "custom_select";
    }

    return {
      element: el,
      controlType,
      required,
      questionLabel: cleanText(primaryQuestion),
      combinedText,
      labelText,
      ariaLabel,
      placeholder,
      nameAttr,
      idAttr,
      autoId,
      autocomplete,
      sectionHeading,
      options,
      prevQuestion: prevText,
      nextQuestion: nextText,
    };
  }

  function analysePage(matchedJob = null) {
    const platform = detectPlatform();
    const { company, jobTitle } = detectCompanyAndTitle(matchedJob);
    const controls = collectFormControls(document);
    const contexts = controls.map((el, idx) => extractFieldContext(el, controls, idx));
    return { platform, company, jobTitle, controls, contexts };
  }

  function detectJobLocation(doc = document) {
    const el = doc.querySelector?.("[class*='location' i], [data-automation-id='locations'], [data-testid*='location' i]");
    return cleanText(el?.innerText || "");
  }

  function observeDynamicFormChanges(onChanged, doc = document) {
    if (typeof MutationObserver === "undefined" || !doc?.body) return null;
    let timer = null;
    let lastCount = collectFormControls(doc).length;
    const obs = new MutationObserver((mutations) => {
      const relevant = mutations.some(
        (m) => m.type === "childList" && (m.addedNodes?.length > 0 || m.removedNodes?.length > 0)
      );
      if (!relevant) return;
      clearTimeout(timer);
      timer = setTimeout(() => {
        const curCount = collectFormControls(doc).length;
        if (curCount !== lastCount) {
          const prev = lastCount;
          lastCount = curCount;
          if (typeof onChanged === "function") onChanged({ prevCount: prev, currentCount: curCount });
        }
      }, 650);
    });
    try {
      obs.observe(doc.body, { childList: true, subtree: true });
      return obs;
    } catch (_) {
      return null;
    }
  }

  NS.FormDetector = {
    querySelectorAllDeep,
    isInExtensionHost,
    isVisible,
    detectPlatform,
    detectCompanyAndTitle,
    detectJobLocation,
    observeDynamicFormChanges,
    isJobOrFormPage,
    collectFormControls,
    extractFieldContext,
    analysePage,
    readContainerQuestionText,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = NS.FormDetector;
  }
})();

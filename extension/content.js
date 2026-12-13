(() => {
  "use strict";

  let PROFILE = {
    fullName: "Ayush Saraswat",
    firstName: "Ayush",
    lastName: "Saraswat",
    email: "ayushsaraswat861@gmail.com",
    phone: "+919555171241",
    phoneLocal: "9555171241",
    city: "Kanpur",
    location: "Kanpur, India",
    country: "India",
    school: "Pranveer Singh Institute of Technology (PSIT), AKTU",
    degree: "Bachelor of Technology (B.Tech)",
    discipline: "Computer Science & Engineering (AI)",
    startYear: "2024",
    gradYear: "2028",
    gradMonth: "May",
    github: "https://github.com/ayush5002466",
    portfolio: "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/",
    linkedin: "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/",
    employer: "PSIT, AKTU (Student)",
    jobTitle: "B.Tech CSE Student / Backend Developer",
    defaultCoverLetter:
      "I am Ayush Saraswat, a third-year B.Tech Computer Science (AI) student at PSIT, AKTU (graduating 2028) from Kanpur, India. " +
      "I build backend systems using Java 21, Spring Boot, PostgreSQL 17, Docker, Python, and Playwright — including a Task Manager REST API " +
      "(with Spring Data JPA, OpenAPI docs, Docker Compose, and 6 JUnit tests) and an Autonomous AI Job Application Agent (Python, SQLite, Groq/Llama 3, GitHub Actions). " +
      "I am excited to contribute strong engineering fundamentals, clean backend code, and fast learning to your team."
  };

  const JOB_HOST_HINTS = [
    "ashbyhq.com",
    "greenhouse.io",
    "lever.co",
    "internshala.com",
    "unstop.com",
    "wellfound.com",
    "foundit.in",
    "monsterindia.com",
    "cutshort.io",
    "freshersworld.com",
    "glassdoor.",
    "linkedin.com",
    "indeed.com",
    "smartrecruiters.com",
    "myworkdayjobs.com",
    "icims.com",
    "bamboohr.com",
    "jobvite.com",
    "stripe.com",
    "databricks.com",
    "brex.com",
    "coinbase.com",
    "robinhood.com",
    "figma.com",
    "dropbox.jobs",
    "canonical.com"
  ];

  let cachedJobsData = null;
  let hostEl = null;
  let shadow = null;
  let lastMatchedJob = null;
  let totalFilledThisRun = 0;
  let totalResumesThisRun = 0;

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
      const juNoQuery = ju.split("?")[0];
      if (juNoQuery.length > 18 && curNoQuery === juNoQuery) return j;
      const ghCur = cur.match(/gh_jid=(\d+)/);
      if (ghCur && ju.includes(ghCur[1])) return j;
    }
    return null;
  }

  function isJobOrFormPage(data) {
    const host = window.location.hostname.toLowerCase();
    const href = window.location.href.toLowerCase();
    if (host.includes("streamlit.app")) return false;
    if (findMatchedJob(data)) return true;
    if (JOB_HOST_HINTS.some((h) => host.includes(h) || href.includes(h))) return true;
    if (/(\/jobs?\/|\/careers?\/|\/apply|\/internships?\/|gh_jid=|application)/i.test(href)) return true;
    const hasFile = Boolean(document.querySelector("input[type='file']"));
    const hasEmail = Boolean(document.querySelector("input[type='email'], input[name*='email' i]"));
    return hasFile && hasEmail;
  }

  function isVisible(el) {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || parseFloat(style.opacity || "1") === 0) {
      return false;
    }
    return Boolean(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  }

  function getFieldLabel(el) {
    if (!el) return "";
    const parts = [];
    const ariaBy = el.getAttribute("aria-labelledby");
    if (ariaBy) {
      for (const id of ariaBy.split(/\s+/)) {
        const node = document.getElementById(id);
        if (node && node.innerText) parts.push(node.innerText);
      }
    }
    if (el.id) {
      try {
        const forLbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
        if (forLbl && forLbl.innerText) parts.push(forLbl.innerText);
      } catch (_) {}
    }
    const wrapLbl = el.closest("label");
    if (wrapLbl && wrapLbl.innerText) parts.push(wrapLbl.innerText);

    const container =
      el.closest(
        "[class*='field' i], [class*='question' i], .select-shell, fieldset, .form-group, [class*='inputWrapper' i], [class*='FormField' i]"
      ) ||
      el.closest("div[class*='container']")?.parentElement ||
      el.parentElement;

    if (container) {
      const qLbl = container.querySelector(
        "label, legend, [class*='label' i], [class*='questionTitle' i], [class*='question_heading' i], h3, h4, h5"
      );
      if (qLbl && qLbl.innerText && qLbl !== el) {
        parts.push(qLbl.innerText);
      } else {
        // Check preceding sibling heading/text (common on Stripe, Unstop, and custom forms)
        let prev = container.previousElementSibling;
        if (!prev && el.parentElement?.previousElementSibling) prev = el.parentElement.previousElementSibling;
        if (prev && prev.innerText && prev.innerText.length < 220) {
          parts.push(prev.innerText);
        } else if (container.innerText && container.innerText.length < 260) {
          parts.push(container.innerText.split("\n")[0]);
        }
      }
    }
    if (el.getAttribute("aria-label")) parts.push(el.getAttribute("aria-label"));
    if (el.getAttribute("placeholder")) parts.push(el.getAttribute("placeholder"));
    if (el.name) parts.push(el.name);
    if (el.id) parts.push(el.id);

    return parts.join(" ").replace(/\s+/g, " ").trim();
  }

  function clickLikeHuman(el) {
    if (!el) return;
    el.scrollIntoView({ block: "nearest", inline: "nearest" });
    const opts = { bubbles: true, cancelable: true, view: window, button: 0 };
    try {
      el.dispatchEvent(new PointerEvent("pointerdown", opts));
    } catch (_) {}
    el.dispatchEvent(new MouseEvent("mousedown", opts));
    try {
      el.dispatchEvent(new PointerEvent("pointerup", opts));
    } catch (_) {}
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
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.dispatchEvent(new Event("blur", { bubbles: true }));
    return true;
  }

  function isSensitiveDemographic(qLower) {
    return (
      qLower.includes("gender") ||
      qLower.includes("pronoun") ||
      qLower.includes("race") ||
      qLower.includes("ethnic") ||
      qLower.includes("veteran") ||
      qLower.includes("disability") ||
      qLower.includes("transgender") ||
      qLower.includes("sexual orientation") ||
      qLower.includes("hispanic") ||
      qLower.includes("latino") ||
      qLower.includes("captcha")
    );
  }

  function chooseOptionText(question, options, allowEeoDecline = false) {
    const q = (question || "").toLowerCase();
    const pick = (...patterns) => {
      for (const pat of patterns) {
        for (const opt of options) {
          if (opt.toLowerCase().includes(pat)) return opt;
        }
      }
      return null;
    };

    if (isSensitiveDemographic(q)) {
      if (!allowEeoDecline || q.includes("captcha")) return null;
      return pick("decline to self", "prefer not to say", "do not wish", "not to disclose", "choose not");
    }

    if (q.includes("school") || q.includes("university") || q.includes("college")) {
      return pick("pranveer singh", "psit", "aktu", "other");
    }
    if (q.includes("degree")) return pick("bachelor", "b.tech", "btech", "b.e", "undergraduate");
    if (q.includes("discipline") || q.includes("major") || q.includes("branch") || q.includes("field of study")) {
      return pick("computer science", "software engineering", "information technology");
    }
    if (q.includes("phone country")) return pick("india (+91)", "india");
    if (
      q.includes("country") &&
      (q.includes("reside") || q.includes("located") || q.includes("live") || q.includes("residence") || q.includes("working in") || q.includes("anticipate"))
    ) {
      return pick("india", "other", "remote");
    }
    if (q.includes("location preference")) {
      return pick("bengaluru", "bangalore", "india", "remote", "hyderabad", "pune");
    }
    if (q.includes("eligible to work") || q.includes("authorized to work") || q.includes("right to work") || q.includes("permission to work") || q.includes("legally authorized")) {
      return q.includes("india") ? pick("yes") : pick("no");
    }
    if (q.includes("sponsor")) return q.includes("india") ? pick("no") : pick("yes");
    if (q.includes("worked for") || q.includes("worked at") || q.includes("previously employed") || q.includes("ever worked") || q.includes("have you ever been employed")) {
      return pick("no");
    }
    if (q.includes("whatsapp") || q.includes("text message") || q.includes("sms")) {
      return pick("no", "yes");
    }
    if (q.includes("willing to relocate") || q.includes("relocate")) return pick("yes");
    if (q.includes("currently enrolled") || q.includes("degree programme") || q.includes("return to") || q.includes("available") || q.includes("confirm")) {
      return pick("yes");
    }
    if (q.includes("graduat") && q.includes("month")) return pick("may", "june");
    if (q.includes("graduat") || q.includes("passing year")) return pick(PROFILE.gradYear, "2028");
    if (q.includes("hear about") || q.includes("source")) {
      return pick("job board", "company website", "website", "linkedin", "other");
    }
    if (q.includes("area of interest") || q.includes("type of engineering")) {
      return pick("backend", "infrastructure", "platform", "distributed", "full stack", "open");
    }
    return null;
  }

  function answerForTextInput(el, labelLower) {
    if (isSensitiveDemographic(labelLower)) return null;
    if (labelLower.includes("search") && !labelLower.includes("location")) return null;
    const type = (el.type || "text").toLowerCase();

    if (type === "email" || labelLower.includes("email")) return PROFILE.email;
    if (type === "tel" || labelLower.includes("phone") || labelLower.includes("mobile")) {
      return el.maxLength === 10 ? PROFILE.phoneLocal : PROFILE.phone;
    }
    if (labelLower.includes("if located in the us") || labelLower.includes("if you are in the us")) {
      return "N/A (Based in India)";
    }
    if (labelLower.includes("first name") || labelLower.includes("given name") || labelLower.includes("fname")) {
      return PROFILE.firstName;
    }
    if (labelLower.includes("last name") || labelLower.includes("family name") || labelLower.includes("surname") || labelLower.includes("lname")) {
      return PROFILE.lastName;
    }
    if (labelLower.includes("full name") || labelLower === "name" || labelLower.startsWith("name ") || labelLower.includes("your name")) {
      return PROFILE.fullName;
    }
    if (labelLower.includes("preferred name")) return PROFILE.firstName;
    if (labelLower.includes("github")) return PROFILE.github;
    if (labelLower.includes("linkedin")) return PROFILE.linkedin || PROFILE.portfolio;
    if (labelLower.includes("portfolio") || labelLower.includes("personal website") || labelLower.includes("website")) {
      return PROFILE.portfolio;
    }
    if (labelLower.includes("school") || labelLower.includes("university") || labelLower.includes("college") || labelLower.includes("institution")) {
      return PROFILE.school;
    }
    if (labelLower.includes("degree")) return PROFILE.degree;
    if (labelLower.includes("discipline") || labelLower.includes("major") || labelLower.includes("branch") || labelLower.includes("specialization")) {
      return PROFILE.discipline;
    }
    if (labelLower.includes("start") && labelLower.includes("year")) return PROFILE.startYear;
    if ((labelLower.includes("end") || labelLower.includes("graduat") || labelLower.includes("passing")) && labelLower.includes("year")) {
      return PROFILE.gradYear;
    }
    if (labelLower.includes("graduat")) return `${PROFILE.gradMonth} ${PROFILE.gradYear}`;
    if (labelLower.includes("city")) return PROFILE.city;
    if (labelLower.includes("country")) return PROFILE.country;
    if (labelLower.includes("location") || labelLower.includes("current address") || labelLower.includes("reside")) {
      return PROFILE.location;
    }
    if (labelLower.includes("current company") || labelLower.includes("employer") || labelLower.includes("organization")) {
      return PROFILE.employer || "PSIT, AKTU (Student)";
    }
    if (labelLower.includes("job title") || labelLower.includes("current title")) {
      return PROFILE.jobTitle || "B.Tech CSE Student / Backend Developer";
    }
    if (labelLower.includes("years of") && labelLower.includes("experience")) return "0";
    if (labelLower.includes("salary") || labelLower.includes("compensation") || labelLower.includes("expected ctc")) {
      return "Negotiable";
    }
    if (labelLower.includes("notice") || labelLower.includes("when can you start") || labelLower.includes("earliest start")) {
      return "Immediate";
    }
    if (labelLower.includes("hear about")) return "Company Careers Website";
    if (type === "date" && labelLower.includes("start")) return "2027-05-15";
    return null;
  }

  async function attachResumeFiles() {
    const fileInputs = Array.from(document.querySelectorAll("input[type='file']"));
    if (!fileInputs.length) return 0;

    let resumeBlob = null;
    try {
      const resp = await fetch(chrome.runtime.getURL("Ayush_Saraswat_resume.pdf"));
      if (resp.ok) resumeBlob = await resp.blob();
    } catch (_) {}
    if (!resumeBlob) return 0;

    let attached = 0;
    for (const inp of fileInputs) {
      if (inp.files && inp.files.length > 0) continue;
      const lbl = getFieldLabel(inp).toLowerCase();
      // Skip Ashby/Greenhouse top "Autofill from resume" parser inputs and non-resume uploads
      if (/autofill|parse|import|photo|image|avatar|transcript|marksheet|cover/.test(lbl)) {
        continue;
      }
      if (attached > 0 && !lbl.includes("resume") && !lbl.includes("cv")) continue;
      try {
        const dt = new DataTransfer();
        dt.items.add(new File([resumeBlob], "Ayush_Saraswat_resume.pdf", { type: "application/pdf" }));
        inp.files = dt.files;
        inp.dispatchEvent(new Event("input", { bubbles: true }));
        inp.dispatchEvent(new Event("change", { bubbles: true }));
        attached++;
      } catch (_) {}
    }
    return attached;
  }

  function fillNativeSelects() {
    let count = 0;
    for (const sel of document.querySelectorAll("select")) {
      if (!isVisible(sel)) continue;
      const curText = (sel.options[sel.selectedIndex]?.text || "").trim();
      if (sel.value && !/^(select|choose|--)/i.test(curText)) continue;
      const label = getFieldLabel(sel);
      const opts = Array.from(sel.options)
        .filter((o) => !o.disabled && o.value)
        .map((o) => o.text.trim());
      if (!opts.length) continue;
      const choice = chooseOptionText(label, opts, sel.required);
      if (!choice) continue;
      const match = Array.from(sel.options).find((o) => o.text.trim() === choice);
      if (match && setNativeValue(sel, match.value)) count++;
    }
    return count;
  }

  async function openAndPickCustomSelect(trigger, label) {
    const optSelector =
      "div[role='option'], li[role='option'], [role='listbox'] [role='option'], [role='listbox'] li, [id*='react-select'][id*='option'], [class*='select__option' i]";
    const beforeSet = new Set(Array.from(document.querySelectorAll(optSelector)).filter(isVisible));

    trigger.focus?.();
    if (trigger.tagName === "INPUT") {
      trigger.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", keyCode: 40, which: 40, bubbles: true }));
    } else {
      clickLikeHuman(trigger);
    }
    await new Promise((r) => setTimeout(r, 320));

    let candidates = Array.from(document.querySelectorAll(optSelector)).filter(
      (el) => isVisible(el) && !beforeSet.has(el)
    );
    if (!candidates.length) {
      candidates = Array.from(document.querySelectorAll(optSelector)).filter(isVisible);
    }

    if (!candidates.length) {
      const control = trigger.closest("[class*='control' i]") || trigger.closest(".select-shell") || trigger;
      clickLikeHuman(control);
      await new Promise((r) => setTimeout(r, 320));
      candidates = Array.from(document.querySelectorAll(optSelector)).filter(isVisible);
    }

    if (!candidates.length && trigger.tagName === "INPUT") {
      const q = label.toLowerCase();
      const query = q.includes("location") ? "Kanpur, India" : q.includes("country") ? "India" : q.includes("school") ? "Pranveer" : "";
      if (query) {
        setNativeValue(trigger, query);
        await new Promise((r) => setTimeout(r, 650));
        candidates = Array.from(document.querySelectorAll(optSelector)).filter(isVisible);
      }
    }

    if (!candidates.length) return false;

    const texts = candidates.map((o) => (o.innerText || "").trim()).filter(Boolean);
    let choice = chooseOptionText(label, texts, true);
    if (!choice && label.toLowerCase().includes("location") && candidates.length > 0) {
      choice = texts.find((t) => t.toLowerCase().includes("india") || t.toLowerCase().includes("kanpur")) || texts[0];
    }

    const target = choice ? candidates.find((o) => (o.innerText || "").trim() === choice) : null;
    if (target) {
      clickLikeHuman(target);
      await new Promise((r) => setTimeout(r, 160));
      return true;
    }

    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", keyCode: 27, bubbles: true }));
    return false;
  }

  async function fillDropdownWidgets() {
    let count = 0;
    const seen = new Set();
    const triggers = [];

    for (const el of document.querySelectorAll(
      "input[role='combobox'], button[aria-haspopup='listbox'], [role='combobox']:not(input), div[aria-haspopup='listbox']"
    )) {
      if (isVisible(el)) {
        seen.add(el);
        triggers.push(el);
      }
    }

    // Fallback for custom React dropdown buttons/divs displaying "Select..." without ARIA attributes
    for (const el of document.querySelectorAll("button, div[role='button'], div[tabindex='0']")) {
      if (seen.has(el) || !isVisible(el)) continue;
      if (hostEl && hostEl.contains(el)) continue;
      const txt = (el.innerText || "").trim();
      if (/^(select\.\.\.|select an option|choose\.\.\.|-- select --)$/i.test(txt)) {
        seen.add(el);
        triggers.push(el);
      }
    }

    for (const trigger of triggers) {
      const control = trigger.closest("[class*='control' i]") || trigger.closest(".select-shell") || trigger;
      const ctrlText = (control.innerText || "").trim();
      if (ctrlText && !/^(select\b|choose\b|--)/i.test(ctrlText) && !ctrlText.includes("Select...")) {
        continue;
      }
      const label = getFieldLabel(trigger);
      if (!label) continue;
      try {
        if (await openAndPickCustomSelect(trigger, label)) count++;
      } catch (_) {}
    }
    return count;
  }

  function fillRadiosAndButtons() {
    let count = 0;
    const groups = Array.from(
      document.querySelectorAll("fieldset, [role='radiogroup'], [class*='field' i], [class*='question' i], .ashby-application-form-question-container")
    );
    for (const grp of groups) {
      if (!isVisible(grp)) continue;
      const radios = Array.from(grp.querySelectorAll("input[type='radio']"));
      if (radios.length >= 2 && !radios.some((r) => r.checked)) {
        const gLabel = getFieldLabel(grp) || grp.innerText || "";
        const optLabels = radios.map((r) => getFieldLabel(r) || r.value || "").filter(Boolean);
        const choice = chooseOptionText(gLabel, optLabels, false);
        if (choice) {
          const idx = optLabels.findIndex((t) => t === choice);
          if (idx >= 0) {
            clickLikeHuman(radios[idx]);
            count++;
          }
        }
      }

      // Ashby / Unstop Yes/No toggle button pairs
      const ynBtns = Array.from(grp.querySelectorAll("button")).filter((b) =>
        ["yes", "no"].includes((b.innerText || "").trim().toLowerCase())
      );
      if (ynBtns.length === 2) {
        const alreadyActive = ynBtns.some((b) => b.getAttribute("aria-pressed") === "true" || /selected|active/i.test(b.className || ""));
        if (!alreadyActive) {
          const gLabel = getFieldLabel(grp) || grp.innerText || "";
          const optLabels = ynBtns.map((b) => (b.innerText || "").trim());
          const choice = chooseOptionText(gLabel, optLabels, false);
          if (choice) {
            const btn = ynBtns.find((b) => (b.innerText || "").trim() === choice);
            if (btn) {
              clickLikeHuman(btn);
              count++;
            }
          }
        }
      }
    }
    return count;
  }

  function fillCheckboxes() {
    let count = 0;
    const groups = Array.from(document.querySelectorAll("fieldset, [class*='field' i], [class*='question' i]"));
    for (const grp of groups) {
      if (!isVisible(grp)) continue;
      const boxes = Array.from(grp.querySelectorAll("input[type='checkbox']"));
      if (!boxes.length || boxes.some((b) => b.checked)) continue;
      const gText = (grp.innerText || "").toLowerCase();
      const isReq = gText.includes("*") || /acknowledge|confirm|privacy|consent|agree|terms/.test(gText);
      if (!isReq) continue;
      if (boxes.length === 1) {
        clickLikeHuman(boxes[0]);
        if (!boxes[0].checked) {
          boxes[0].checked = true;
          boxes[0].dispatchEvent(new Event("change", { bubbles: true }));
        }
        count++;
        continue;
      }
      if (gText.includes("country")) {
        const indiaBox = boxes.find((b) => {
          const l = getFieldLabel(b).toLowerCase();
          return l.includes("india") || l.includes("remote");
        });
        if (indiaBox) {
          clickLikeHuman(indiaBox);
          count++;
        }
      } else if (/cohort|term|available|start/.test(gText)) {
        const match = boxes.find((b) => /2028|summer|may|june/i.test(getFieldLabel(b)));
        if (match) {
          clickLikeHuman(match);
          count++;
        }
      }
    }
    return count;
  }

  function buildTextareaAnswer(qLabel, coverLetter) {
    const q = (qLabel || "").toLowerCase();
    if (q.includes("salary") || q.includes("compensation")) return "Open / Negotiable";
    if (q.includes("deadline") || q.includes("offer")) return "No active offer deadline.";
    if (coverLetter && (q.includes("cover") || q.includes("why") || q.includes("about") || q.includes("hire") || q.includes("project") || q.includes("additional") || !q)) {
      return coverLetter;
    }
    return PROFILE.defaultCoverLetter;
  }

  function highlightMissingRequired() {
    let missing = 0;
    // Clear previous highlights
    for (const old of document.querySelectorAll("[data-ja-missing='1']")) {
      old.style.outline = "";
      old.removeAttribute("data-ja-missing");
    }

    for (const el of document.querySelectorAll("input, select, textarea")) {
      if (!isVisible(el)) continue;
      if (hostEl && hostEl.contains(el)) continue;
      const t = (el.type || "").toLowerCase();
      if (["hidden", "submit", "button", "checkbox", "radio"].includes(t)) continue;
      const container = el.closest("[class*='field' i], [class*='question' i], fieldset");
      const req =
        el.required ||
        el.getAttribute("aria-required") === "true" ||
        (container && (container.innerText || "").includes("*"));
      if (!req) continue;

      const isEmpty =
        t === "file"
          ? !(el.files && el.files.length > 0)
          : el.getAttribute("role") === "combobox"
          ? /^(select\b|choose\b|$)/i.test((el.closest("[class*='control' i]")?.innerText || el.value || "").trim())
          : !(el.value || "").trim();

      if (isEmpty) {
        const box = el.closest("[class*='control' i]") || el;
        box.style.outline = "2px solid #f59e0b";
        box.setAttribute("data-ja-missing", "1");
        missing++;
      }
    }
    return missing;
  }

  async function autofillCurrentDocument(coverLetterOverride = null) {
    const coverLetter = coverLetterOverride || lastMatchedJob?.cover_letter || PROFILE.defaultCoverLetter;
    let filled = 0;

    for (const inp of document.querySelectorAll("input")) {
      if (!isVisible(inp)) continue;
      if (hostEl && hostEl.contains(inp)) continue;
      const t = (inp.type || "text").toLowerCase();
      if (["hidden", "file", "checkbox", "radio", "submit", "button"].includes(t)) continue;
      if (inp.getAttribute("role") === "combobox") continue;
      if ((inp.value || "").trim()) continue;
      const lbl = getFieldLabel(inp).toLowerCase();
      const val = answerForTextInput(inp, lbl);
      if (val && setNativeValue(inp, val)) filled++;
    }

    filled += fillNativeSelects();
    filled += await fillDropdownWidgets();
    filled += fillRadiosAndButtons();
    filled += fillCheckboxes();

    for (const ta of document.querySelectorAll("textarea")) {
      if (!isVisible(ta)) continue;
      if ((ta.value || "").trim()) continue;
      const qLabel = getFieldLabel(ta);
      if (isSensitiveDemographic(qLabel.toLowerCase())) continue;
      const ans = buildTextareaAnswer(qLabel, coverLetter);
      if (ans && setNativeValue(ta, ans)) filled++;
    }

    const resumes = await attachResumeFiles();
    const missing = highlightMissingRequired();
    return { filled, resumes, missing };
  }

  function renderStatusMessage(filled, resumes, missing) {
    const parts = [];
    if (filled > 0) parts.push(`Filled ${filled} fields`);
    if (resumes > 0) parts.push("Resume PDF attached");
    if (missing > 0) parts.push(`${missing} required field${missing === 1 ? "" : "s"} highlighted in amber`);
    if (!parts.length) return "All detectable fields are already filled.";
    return parts.join(" · ");
  }

  let totalMissingThisRun = 0;

  async function runAutofillEverywhere() {
    totalFilledThisRun = 0;
    totalResumesThisRun = 0;
    totalMissingThisRun = 0;
    updateDrawerStatus("Filling application fields & dropdowns...");
    const res = await autofillCurrentDocument();
    totalFilledThisRun += res.filled;
    totalResumesThisRun += res.resumes;
    totalMissingThisRun += res.missing;

    for (const frame of document.querySelectorAll("iframe")) {
      try {
        frame.contentWindow?.postMessage(
          { type: "JOB_AGENT_FILL", coverLetter: lastMatchedJob?.cover_letter || PROFILE.defaultCoverLetter, profile: PROFILE },
          "*"
        );
      } catch (_) {}
    }

    setTimeout(() => {
      updateDrawerStatus(renderStatusMessage(totalFilledThisRun, totalResumesThisRun, totalMissingThisRun));
    }, 550);
  }

  function updateDrawerStatus(msg) {
    if (!shadow) return;
    const statusEl = shadow.getElementById("ja-status");
    if (statusEl) statusEl.textContent = msg;
  }

  function copyValue(text, btn) {
    navigator.clipboard.writeText(text).then(() => {
      const old = btn.textContent;
      btn.textContent = "Copied!";
      setTimeout(() => {
        btn.textContent = old;
      }, 1200);
    });
  }

  function makeDraggable(rootEl, handleEl, onShortClick = null) {
    let startX = 0;
    let startY = 0;
    let origRight = 24;
    let origBottom = 24;
    let moved = false;

    handleEl.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      moved = false;
      startX = e.clientX;
      startY = e.clientY;
      origRight = parseFloat(rootEl.style.right || "24");
      origBottom = parseFloat(rootEl.style.bottom || "24");

      const onMove = (ev) => {
        const dx = ev.clientX - startX;
        const dy = ev.clientY - startY;
        if (Math.abs(dx) > 5 || Math.abs(dy) > 5) moved = true;
        if (!moved) return;
        rootEl.style.right = `${Math.max(8, Math.min(window.innerWidth - 64, origRight - dx))}px`;
        rootEl.style.bottom = `${Math.max(8, Math.min(window.innerHeight - 64, origBottom - dy))}px`;
      };
      const onUp = () => {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        if (!moved && onShortClick) onShortClick();
      };
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
    });
  }

  function refreshDrawerCounts() {
    if (!shadow || !cachedJobsData?.counts) return;
    const c = cachedJobsData.counts;
    const el = shadow.getElementById("ja-counts");
    if (el) {
      el.innerHTML = `<span>Apply: ${c.apply_yourself ?? "-"}</span><span>Queue: ${c.auto_queue ?? "-"}</span><span>CAPTCHA: ${c.needs_captcha ?? "-"}</span><span>Sent: ${c.submitted ?? "-"}</span>`;
    }
  }

  function renderWidget(forceShow = false) {
    if (window !== window.top) return;
    if (hostEl) return;
    if (!forceShow && !isJobOrFormPage(cachedJobsData)) return;

    lastMatchedJob = findMatchedJob(cachedJobsData);
    hostEl = document.createElement("div");
    hostEl.id = "job-agent-floating-root";
    hostEl.style.cssText = "position:fixed;bottom:24px;right:24px;z-index:2147483647;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;";
    shadow = hostEl.attachShadow({ mode: "open" });

    const iconUrl = chrome.runtime.getURL("icons/icon48.png");
    const counts = cachedJobsData?.counts || {};
    const jobBadge = lastMatchedJob
      ? `${lastMatchedJob.company} · ${lastMatchedJob.title.slice(0, 34)}`
      : "AI Job Agent Ready (Drag logo to move)";
    const coverText = lastMatchedJob?.cover_letter || PROFILE.defaultCoverLetter;

    shadow.innerHTML = `
      <style>
        .ja-wrap { display:flex; flex-direction:column; align-items:flex-end; gap:10px; }
        .ja-card {
          display:none; width:308px; background:#0f172a; color:#f8fafc;
          border:1px solid rgba(56,189,248,0.4); border-radius:14px;
          box-shadow:0 16px 40px rgba(0,0,0,0.5); padding:13px; font-size:12.5px;
        }
        .ja-card.open { display:block; }
        .ja-head { display:flex; align-items:center; justify-content:space-between; margin-bottom:6px; cursor:grab; }
        .ja-title { font-weight:700; font-size:13.5px; color:#38bdf8; }
        .ja-close { background:none; border:none; color:#94a3b8; cursor:pointer; font-size:17px; line-height:1; padding:0 4px; }
        .ja-job { font-size:11.5px; color:#cbd5e1; margin-bottom:8px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
        .ja-status {
          background:rgba(30,41,59,0.95); border-left:3px solid #22c55e; padding:7px 9px;
          border-radius:6px; font-size:11.5px; color:#e2e8f0; margin-bottom:8px; line-height:1.35;
        }
        .ja-note { font-size:11px; color:#fbbf24; margin-bottom:9px; line-height:1.35; }
        .ja-primary {
          width:100%; background:linear-gradient(135deg,#4f46e5,#06b6d4); color:#fff; border:none;
          border-radius:9px; padding:9px 12px; font-weight:700; font-size:12.5px; cursor:pointer; margin-bottom:8px;
        }
        .ja-primary:hover { filter:brightness(1.08); }
        .ja-grid { display:grid; grid-template-columns:1fr 1fr 1fr; gap:5px; }
        .ja-copy {
          background:#1e293b; color:#e2e8f0; border:1px solid #334155; border-radius:7px;
          padding:5px 4px; font-size:10.5px; cursor:pointer; text-align:center;
        }
        .ja-copy:hover { border-color:#38bdf8; color:#fff; }
        .ja-counts { margin-top:8px; padding-top:7px; border-top:1px solid #1e293b; font-size:10.5px; color:#94a3b8; display:flex; justify-content:space-between; }
        .ja-fab {
          width:52px; height:52px; border-radius:9999px; border:2px solid rgba(255,255,255,0.85);
          background:linear-gradient(135deg,#4f46e5,#06b6d4); box-shadow:0 8px 24px rgba(15,23,42,0.5);
          cursor:pointer; display:flex; align-items:center; justify-content:center; padding:0;
          transition:transform 0.15s ease; user-select:none;
        }
        .ja-fab:hover { transform:scale(1.07); }
        .ja-fab img { width:34px; height:34px; border-radius:50%; pointer-events:none; }
      </style>
      <div class="ja-wrap">
        <div class="ja-card" id="ja-card">
          <div class="ja-head" id="ja-drag-head">
            <span class="ja-title">Job Agent Assistant</span>
            <button class="ja-close" id="ja-close" title="Minimize">×</button>
          </div>
          <div class="ja-job" id="ja-job-title"></div>
          <div class="ja-status" id="ja-status">Click Fill below to populate fields & attach resume.</div>
          <div class="ja-note">Any remaining required fields turn amber. Verify, solve CAPTCHA/OTP yourself, and Submit.</div>
          <button class="ja-primary" id="ja-fill-btn">Fill / Re-Fill Form & Attach PDF</button>
          <div class="ja-grid">
            <button class="ja-copy" id="cp-email">Email</button>
            <button class="ja-copy" id="cp-phone">Phone</button>
            <button class="ja-copy" id="cp-loc">Location</button>
            <button class="ja-copy" id="cp-github">GitHub</button>
            <button class="ja-copy" id="cp-portfolio">Portfolio</button>
            <button class="ja-copy" id="cp-linkedin">LinkedIn</button>
            <button class="ja-copy" id="cp-cover" style="grid-column:span 3;">Copy Tailored Cover Letter</button>
          </div>
          <div class="ja-counts" id="ja-counts">
            <span>Apply: ${counts.apply_yourself ?? "-"}</span>
            <span>Queue: ${counts.auto_queue ?? "-"}</span>
            <span>CAPTCHA: ${counts.needs_captcha ?? "-"}</span>
            <span>Sent: ${counts.submitted ?? "-"}</span>
          </div>
        </div>
        <button class="ja-fab" id="ja-fab" title="Click to Auto-Fill (or drag to move)">
          <img src="${iconUrl}" alt="Job Agent" />
        </button>
      </div>
    `;

    const jobTitleEl = shadow.getElementById("ja-job-title");
    if (jobTitleEl) {
      jobTitleEl.textContent = jobBadge;
      jobTitleEl.title = jobBadge;
    }

    document.documentElement.appendChild(hostEl);

    const card = shadow.getElementById("ja-card");
    const fab = shadow.getElementById("ja-fab");
    makeDraggable(hostEl, fab, async () => {
      card.classList.add("open");
      await runAutofillEverywhere();
    });
    makeDraggable(hostEl, shadow.getElementById("ja-drag-head"));

    shadow.getElementById("ja-close").addEventListener("click", () => card.classList.remove("open"));
    shadow.getElementById("ja-fill-btn").addEventListener("click", runAutofillEverywhere);
    shadow.getElementById("cp-email").addEventListener("click", (e) => copyValue(PROFILE.email, e.target));
    shadow.getElementById("cp-phone").addEventListener("click", (e) => copyValue(PROFILE.phone, e.target));
    shadow.getElementById("cp-loc").addEventListener("click", (e) => copyValue(PROFILE.location, e.target));
    shadow.getElementById("cp-github").addEventListener("click", (e) => copyValue(PROFILE.github, e.target));
    shadow.getElementById("cp-portfolio").addEventListener("click", (e) => copyValue(PROFILE.portfolio, e.target));
    shadow.getElementById("cp-linkedin").addEventListener("click", (e) => copyValue(PROFILE.linkedin || PROFILE.portfolio, e.target));
    shadow.getElementById("cp-cover").addEventListener("click", (e) => copyValue(coverText, e.target));
  }

  window.addEventListener("message", async (event) => {
    if (event.data?.type === "JOB_AGENT_FILL") {
      if (event.data.profile) PROFILE = { ...PROFILE, ...event.data.profile };
      const res = await autofillCurrentDocument(event.data.coverLetter || null);
      try {
        window.top.postMessage(
          { type: "JOB_AGENT_FILL_RESULT", filled: res.filled, resumes: res.resumes, missing: res.missing },
          "*"
        );
      } catch (_) {}
    } else if (window === window.top && event.data?.type === "JOB_AGENT_FILL_RESULT") {
      totalFilledThisRun += Number(event.data.filled || 0);
      totalResumesThisRun += Number(event.data.resumes || 0);
      totalMissingThisRun += Number(event.data.missing || 0);
      updateDrawerStatus(renderStatusMessage(totalFilledThisRun, totalResumesThisRun, totalMissingThisRun));
    }
  });

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg?.type === "TRIGGER_FILL_FROM_POPUP") {
      chrome.runtime.sendMessage({ type: "GET_PROFILE" }, (pResp) => {
        if (pResp?.ok && pResp.profile) PROFILE = pResp.profile;
        renderWidget(true);
        if (window === window.top && shadow) {
          shadow.getElementById("ja-card")?.classList.add("open");
          runAutofillEverywhere().then(() => sendResponse({ ok: true }));
        } else {
          autofillCurrentDocument().then(() => sendResponse({ ok: true }));
        }
      });
      return true;
    }
  });

  function init() {
    chrome.runtime.sendMessage({ type: "GET_PROFILE" }, (pResp) => {
      if (pResp?.ok && pResp.profile) PROFILE = pResp.profile;
    });
    chrome.runtime.sendMessage({ type: "GET_JOB_DATA" }, (resp) => {
      if (resp?.ok) cachedJobsData = resp.data;
      renderWidget(false);
      refreshDrawerCounts();
    });
    setTimeout(() => renderWidget(false), 1200);
  }

  init();
})();

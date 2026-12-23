(() => {
  "use strict";

  const PROFILE = {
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
    employer: "PSIT, AKTU (Student)",
    jobTitle: "B.Tech CSE Student / Backend Developer",
    defaultCoverLetter:
      "I am Ayush Saraswat, a third-year B.Tech Computer Science (AI) student at PSIT, AKTU (graduating May 2028) in Kanpur, India. " +
      "I build backend services using Java 21, Spring Boot, PostgreSQL 17, Docker Compose, Python, and Playwright — including a Task Manager REST API " +
      "(Spring Data JPA, OpenAPI, Docker Compose, 6 JUnit tests) and an Autonomous AI Job Application Agent (Python, SQLite, Groq/Llama 3, GitHub Actions). " +
      "I am excited to bring strong backend fundamentals and fast execution to your engineering team."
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
    "jobs.smartrecruiters.com",
    "myworkdayjobs.com",
    "amazon.jobs",
    "careers.oracle.com",
    "oraclecloud.com",
    "icims.com",
    "atlassian.com",
    "stripe.com",
    "databricks.com",
    "brex.com",
    "coinbase.com",
    "robinhood.com",
    "figma.com",
    "canonical.com",
    "careerhound.io"
  ];

  let cachedJobsData = null;
  let cachedSyncState = null;
  let hostEl = null;
  let shadow = null;
  let lastMatchedJob = null;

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

  function isJobOrFormPage(data) {
    const host = window.location.hostname.toLowerCase();
    const href = window.location.href.toLowerCase();
    if (host.includes("streamlit.app")) return false;
    if (findMatchedJob(data)) return true;
    if (JOB_HOST_HINTS.some((h) => host.includes(h) || href.includes(h))) return true;
    if (/(\/jobs?\/|\/careers?\/|\/apply|\/internships?\/|gh_jid=|application)/i.test(href)) return true;
    return Boolean(document.querySelector("input[type='file']")) &&
      Boolean(document.querySelector("input[type='email'], input[name*='email' i]"));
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
      el.closest("[class*='field' i], [class*='question' i], .select-shell, fieldset, .form-group") ||
      el.closest("div[class*='container']")?.parentElement ||
      el.parentElement;

    if (container) {
      const qLbl = container.querySelector(
        "label, legend, [class*='label' i], [class*='questionTitle' i], [class*='question_heading' i], [class*='title' i], p, h3, h4, h5"
      );
      if (qLbl && qLbl.innerText && qLbl !== el) {
        parts.push(qLbl.innerText);
      } else if (container.previousElementSibling?.innerText && container.previousElementSibling.innerText.length < 220) {
        parts.push(container.previousElementSibling.innerText);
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
    try {
      el.dispatchEvent(new InputEvent("input", { bubbles: true, cancelable: true, inputType: "insertText", data: String(value) }));
    } catch (_) {
      el.dispatchEvent(new Event("input", { bubbles: true }));
    }
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.dispatchEvent(new Event("blur", { bubbles: true }));
    return true;
  }

  function isGradeOrRankQuestion(qLower) {
    return (
      qLower.includes("high school") ||
      qLower.includes("native language") ||
      qLower.includes("mathematics") ||
      qLower.includes("degree result") ||
      qLower.includes("expected result") ||
      qLower.includes("classification") ||
      qLower.includes("percentage") ||
      qLower.includes("marks") ||
      qLower.includes("gpa") ||
      qLower.includes("cgpa") ||
      qLower.includes("sat ") ||
      qLower.includes("act ")
    );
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

    // Never guess high-school exam rankings or personal academic scores
    if (isGradeOrRankQuestion(q)) return null;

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
    if (q.includes("nationality")) return pick("india", "indian", "other");
    if (
      q.includes("country") &&
      (q.includes("reside") || q.includes("located") || q.includes("live") || q.includes("residence") || q.includes("work") || q.includes("anticipate"))
    ) {
      return pick("india", "other", "remote");
    }
    if (q.includes("how many companies")) return pick("0", "none");
    if (q.includes("plagiarism") || q.includes("own words") || q.includes("only my own")) {
      return pick("yes", "i agree", "agree", "accept", "confirm");
    }
    if (q.includes("privacy") || q.includes("recruitment privacy") || q.includes("terms")) {
      return pick("yes", "i agree", "agree", "accept", "acknowledge", "confirm");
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
    if (q.includes("willing") || q.includes("relocate") || q.includes("commit to this")) return pick("yes");
    if (q.includes("currently enrolled") || q.includes("degree programme") || q.includes("return to") || q.includes("available") || q.includes("confirm")) {
      return pick("yes");
    }
    if (q.includes("graduat") && q.includes("month")) return pick("may", "june");
    if (q.includes("graduat") || q.includes("passing year")) return pick("2028");
    if (q.includes("hear about") || q.includes("source")) {
      return pick("job board", "company website", "website", "linkedin", "other");
    }
    if (q.includes("area of interest") || q.includes("type of engineering")) {
      return pick("backend", "infrastructure", "platform", "distributed", "full stack", "open");
    }
    return null;
  }

  function answerForTextInput(el, labelLower) {
    if (isSensitiveDemographic(labelLower) || isGradeOrRankQuestion(labelLower)) return null;
    if (labelLower.includes("search") && !labelLower.includes("location")) return null;
    if (labelLower.includes("if located in the us") || labelLower.includes("if you are in the us")) {
      return "N/A (Based in India)";
    }
    if (labelLower.length > 90 || /\b(explain|describe|justify|favorite|why did you)\b/.test(labelLower)) {
      return null;
    }
    const type = (el.type || "text").toLowerCase();

    if (type === "email" || labelLower.includes("email")) return PROFILE.email;
    if (type === "tel" || labelLower.includes("phone") || labelLower.includes("mobile")) {
      return el.maxLength === 10 ? PROFILE.phoneLocal : PROFILE.phone;
    }
    if (labelLower.includes("current or previous employer") || labelLower.includes("current company") || labelLower.includes("employer") || labelLower.includes("company name")) {
      return PROFILE.employer;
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
    // LinkedIn and Portfolio both use Portfolio URL as requested
    if (labelLower.includes("linkedin") || labelLower.includes("portfolio") || labelLower.includes("website")) {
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
    if (labelLower.includes("current or previous employer") || labelLower.includes("current company") || labelLower.includes("employer")) {
      return PROFILE.employer;
    }
    if (labelLower.includes("job title") || labelLower.includes("current title")) return PROFILE.jobTitle;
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

  function buildTextareaAnswer(qLabel, coverLetter, state) {
    const q = (qLabel || "").toLowerCase();
    // Never invent fake high-school performance justifications
    if (isGradeOrRankQuestion(q) || q.includes("high school performance") || q.includes("rationale or evidence")) {
      return null;
    }
    if (q.includes("programming languages") || q.includes("kinds of projects")) {
      return (
        "My primary languages are Java 21, Python, and SQL (PostgreSQL 17, SQLite). " +
        "My key projects are a Task Manager REST API (Java 21, Spring Boot, Spring Data JPA, PostgreSQL 17, Docker Compose, Swagger/OpenAPI, 6 JUnit tests) " +
        "and an Autonomous AI Job Application Agent (Python, SQLite, Groq/Llama 3, Playwright, GitHub Actions)."
      );
    }
    if (q.includes("linux") || q.includes("open source")) {
      return (
        "I use Linux (Ubuntu on WSL2) daily for Java 21, Python, Docker Compose, Git, and shell automation, " +
        "and publish my projects publicly on GitHub (https://github.com/ayush5002466)."
      );
    }
    if (q.includes("degree result") || q.includes("expected result") || q.includes("not yet graduated")) {
      return "Currently pursuing B.Tech CSE (AI) at PSIT, AKTU (expected graduation: May 2028); final degree result pending graduation.";
    }
    if (q.includes("salary") || q.includes("compensation")) return "Open / Negotiable";
    if (q.includes("deadline") || q.includes("offer")) return "No active offer deadline.";

    // Only place cover letter into an actual cover-letter / motivation / additional-info field, and only once
    const isCoverField = !q || /cover|why|about yourself|why should you be hired|additional/.test(q);
    if (isCoverField && !state.usedCover) {
      state.usedCover = true;
      return coverLetter;
    }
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
      if (/autofill|parse|import|photo|image|avatar|transcript|marksheet|cover/.test(lbl)) continue;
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
      const opts = Array.from(sel.options).filter((o) => !o.disabled && o.value).map((o) => o.text.trim());
      if (!opts.length) continue;
      const choice = chooseOptionText(label, opts, sel.required);
      if (!choice) continue;
      const match = Array.from(sel.options).find((o) => o.text.trim() === choice);
      if (match && setNativeValue(sel, match.value)) count++;
    }
    return count;
  }

  function realOptionsFrom(selector, beforeSet) {
    const all = Array.from(document.querySelectorAll(selector)).filter((el) => {
      if (!isVisible(el)) return false;
      const txt = (el.innerText || "").trim().toLowerCase();
      return txt && !/^(no options|loading|type to search)/.test(txt);
    });
    const fresh = all.filter((el) => !beforeSet.has(el));
    return fresh.length ? fresh : all;
  }

  async function openAndPickCustomSelect(trigger, label) {
    const q = label.toLowerCase();
    if (isGradeOrRankQuestion(q)) return false;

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

    let candidates = realOptionsFrom(optSelector, beforeSet);
    if (!candidates.length) {
      const control = trigger.closest("[class*='control' i]") || trigger.closest(".select-shell") || trigger;
      clickLikeHuman(control);
      await new Promise((r) => setTimeout(r, 320));
      candidates = realOptionsFrom(optSelector, beforeSet);
    }

    // For searchable inputs (School, Discipline, Country, Nationality, Location), type query to load async options
    if (!candidates.length && trigger.tagName === "INPUT") {
      const queries = q.includes("school")
        ? ["Pranveer", "Other"]
        : q.includes("discipline")
        ? ["Computer Science"]
        : q.includes("country") || q.includes("nationality")
        ? ["India", "Other"]
        : q.includes("location")
        ? ["Kanpur, India"]
        : [];
      for (const query of queries) {
        setNativeValue(trigger, query);
        await new Promise((r) => setTimeout(r, 550));
        candidates = realOptionsFrom(optSelector, beforeSet);
        if (candidates.length) break;
      }
    }

    if (!candidates.length) return false;

    const texts = candidates.map((o) => (o.innerText || "").trim()).filter(Boolean);
    let choice = chooseOptionText(label, texts, true);
    if (!choice && q.includes("location") && candidates.length > 0) {
      choice = texts.find((t) => /india|kanpur/i.test(t)) || texts[0];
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
    for (const el of document.querySelectorAll("button, div[role='button'], div[tabindex='0']")) {
      if (seen.has(el) || !isVisible(el) || (hostEl && hostEl.contains(el))) continue;
      if (/^(select\.\.\.|select an option|choose\.\.\.|-- select --)$/i.test((el.innerText || "").trim())) {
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

      const ynBtns = Array.from(grp.querySelectorAll("button")).filter((b) =>
        ["yes", "no"].includes((b.innerText || "").trim().toLowerCase())
      );
      if (ynBtns.length === 2) {
        const active = ynBtns.some((b) => b.getAttribute("aria-pressed") === "true" || /selected|active/i.test(b.className || ""));
        if (!active) {
          const gLabel = getFieldLabel(grp) || grp.innerText || "";
          const choice = chooseOptionText(gLabel, ynBtns.map((b) => (b.innerText || "").trim()), false);
          const btn = choice && ynBtns.find((b) => (b.innerText || "").trim() === choice);
          if (btn) {
            clickLikeHuman(btn);
            count++;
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
      if (!gText.includes("*") && !/acknowledge|confirm|privacy|consent|agree|terms|most excited|kinds of projects/.test(gText)) {
        continue;
      }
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
        const match = boxes.find((b) => /india|remote/i.test(getFieldLabel(b)));
        if (match) {
          clickLikeHuman(match);
          count++;
        }
      } else if (/kinds of projects|most excited|profile type/.test(gText)) {
        let checked = 0;
        for (const b of boxes) {
          if (/server|cloud|performance|backend|api/i.test(getFieldLabel(b))) {
            clickLikeHuman(b);
            checked++;
            if (checked >= 3) break;
          }
        }
        count += checked;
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

  async function autofillCurrentDocument(coverLetterOverride = null) {
    const coverLetter = coverLetterOverride || lastMatchedJob?.cover_letter || PROFILE.defaultCoverLetter;
    let filled = 0;

    for (const inp of document.querySelectorAll("input")) {
      if (!isVisible(inp) || (hostEl && hostEl.contains(inp))) continue;
      const t = (inp.type || "text").toLowerCase();
      if (["hidden", "file", "checkbox", "radio", "submit", "button"].includes(t)) continue;
      if (inp.getAttribute("role") === "combobox" || (inp.value || "").trim()) continue;
      const val = answerForTextInput(inp, getFieldLabel(inp).toLowerCase());
      if (val && setNativeValue(inp, val)) filled++;
    }

    filled += fillNativeSelects();
    filled += await fillDropdownWidgets();
    filled += fillRadiosAndButtons();
    filled += fillCheckboxes();

    const taState = { usedCover: false };
    for (const ta of document.querySelectorAll("textarea")) {
      if (!isVisible(ta) || (ta.value || "").trim()) continue;
      const qLabel = getFieldLabel(ta);
      if (isSensitiveDemographic(qLabel.toLowerCase())) continue;
      const ans = buildTextareaAnswer(qLabel, coverLetter, taState);
      if (ans && setNativeValue(ta, ans)) filled++;
    }

    const resumes = await attachResumeFiles();
    return { filled, resumes };
  }

  let totalFilledThisRun = 0;
  let totalResumesThisRun = 0;

  function formatDeliveryBadge(deliveryStatus, retryCount = 0) {
    const map = {
      QUEUED: "✉️ Queued for Gmail",
      SENT_TO_GMAIL: "✉️ Accepted by Gmail (delivery unconfirmed)",
      DELIVERY_PENDING: "⏳ Gmail Delivery Pending",
      TEMPORARY_DELIVERY_FAILURE: `⚠️ Temp Delivery Failure (retry #${retryCount || 1})`,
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

  function detectCaptchaChallenge() {
    for (const f of document.querySelectorAll("iframe")) {
      const src = (f.src || "").toLowerCase();
      const title = (f.title || "").toLowerCase();
      if (/recaptcha|hcaptcha|turnstile|challenges\.cloudflare|captcha/.test(src + " " + title) && isVisible(f)) {
        return true;
      }
    }
    const widget = document.querySelector("[class*='captcha' i], #cf-turnstile, .g-recaptcha, .h-captcha");
    return Boolean(widget && isVisible(widget));
  }

  function collectMissingRequiredFields() {
    const missingReq = [];
    for (const el of document.querySelectorAll("input[required], textarea[required], select[required], input[aria-required='true']")) {
      if (!isVisible(el) || (hostEl && hostEl.contains(el))) continue;
      const tp = (el.type || "").toLowerCase();
      if (["hidden", "submit", "button"].includes(tp)) continue;
      if (tp === "file" ? !el.files?.length : !(el.value || "").trim()) {
        const lbl = getFieldLabel(el).replace(/\*/g, "").trim();
        if (lbl && missingReq.length < 5) missingReq.push(lbl.slice(0, 32));
      }
    }
    return missingReq;
  }

  function detectVerifiedConfirmation() {
    const txt = (document.body?.innerText || "").slice(0, 5000).toLowerCase();
    const hasConfirmPhrase =
      /\b(thank you for applying|thanks for applying|application (?:has been )?submitted|application received|we have received your application|successfully submitted your application)\b/i.test(
        txt
      );
    if (!hasConfirmPhrase) return false;
    return collectMissingRequiredFields().length === 0;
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
      },
      (resp) => {
        if (resp?.data) cachedJobsData = resp.data;
        if (resp?.syncState) cachedSyncState = resp.syncState;
        if (typeof onDone === "function") onDone(resp);
      }
    );
  }

  async function runAutofillEverywhere() {
    totalFilledThisRun = 0;
    totalResumesThisRun = 0;
    if (lastMatchedJob?.job_id) {
      try {
        sessionStorage.setItem(`careeros_interacted_${lastMatchedJob.job_id}`, "1");
      } catch (_) {}
    }
    updateDrawerStatus("Filling application fields...");
    const res = await autofillCurrentDocument();
    totalFilledThisRun += res.filled;
    totalResumesThisRun += res.resumes;

    for (const frame of document.querySelectorAll("iframe")) {
      try {
        frame.contentWindow?.postMessage(
          { type: "JOB_AGENT_FILL", coverLetter: lastMatchedJob?.cover_letter || PROFILE.defaultCoverLetter },
          "*"
        );
      } catch (_) {}
    }

    setTimeout(() => {
      const hasCaptcha = detectCaptchaChallenge();
      const missingReq = collectMissingRequiredFields();
      const msg = [];
      if (totalFilledThisRun > 0) msg.push(`Filled ${totalFilledThisRun} fields`);
      if (totalResumesThisRun > 0) msg.push("Resume PDF attached");
      if (hasCaptcha) msg.push("🛑 CAPTCHA detected (complete manually)");
      if (missingReq.length) msg.push(`Unsupported/required left: ${missingReq.join(", ")}`);

      if (hasCaptcha && lastMatchedJob?.job_id && lastMatchedJob.status !== "SUBMITTED" && lastMatchedJob.status !== "NEEDS_MANUAL_CAPTCHA") {
        syncJobStatusMessage(lastMatchedJob.job_id, "NEEDS_MANUAL_CAPTCHA", {
          note: "CAPTCHA detected by extension",
        });
      } else if (missingReq.length && lastMatchedJob?.job_id && lastMatchedJob.status === "APPLY_ON_SITE") {
        syncJobStatusMessage(lastMatchedJob.job_id, "UNSUPPORTED_FORM", {
          note: `Missing required fields: ${missingReq.join(", ")}`,
          unsupported_fields: missingReq,
        });
      }
      updateDrawerStatus(msg.length ? `${msg.join(" · ")}. Review before submitting.` : "Ready — review fields and fill any personal scores yourself.");
    }, 550);
  }

  function updateDrawerStatus(msg) {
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

  function renderWidget(forceShow = false) {
    if (window !== window.top || hostEl) return;
    if (!forceShow && !isJobOrFormPage(cachedJobsData)) return;

    lastMatchedJob = findMatchedJob(cachedJobsData);
    hostEl = document.createElement("div");
    hostEl.id = "job-agent-floating-root";
    hostEl.style.cssText = "position:fixed;bottom:24px;right:24px;z-index:2147483647;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;";
    shadow = hostEl.attachShadow({ mode: "open" });

    const iconUrl = chrome.runtime.getURL("icons/icon48.png");
    const jobBadge = lastMatchedJob
      ? `${lastMatchedJob.company} · ${lastMatchedJob.title.slice(0, 34)}`
      : "CareerOS Extension";
    const metaTags = [];
    if (lastMatchedJob?.priority_tier) metaTags.push(lastMatchedJob.priority_tier);
    if (lastMatchedJob?.freshness === "First 24h") metaTags.push("🔥 <24h");
    if (lastMatchedJob?.is_mnc) metaTags.push("🏢 MNC");
    if (lastMatchedJob?.strategy && lastMatchedJob.strategy !== "EXPLORE") metaTags.push(lastMatchedJob.strategy);
    const delivBadge = formatDeliveryBadge(lastMatchedJob?.delivery_status, lastMatchedJob?.retry_count);
    if (delivBadge) metaTags.push(delivBadge);
    else if (lastMatchedJob?.outreach_status && lastMatchedJob.outreach_status !== "NONE") {
      metaTags.push(`✉️ ${lastMatchedJob.outreach_status}`);
    }
    if (lastMatchedJob?.recruiter_category) {
      metaTags.push(
        lastMatchedJob.recruiter_is_human
          ? `💬 Human: ${lastMatchedJob.recruiter_category}`
          : `🤖 Auto: ${lastMatchedJob.recruiter_category}`
      );
    }
    const metaLine = metaTags.join(" · ");
    const skillsLine = Array.isArray(lastMatchedJob?.matched_skills) && lastMatchedJob.matched_skills.length
      ? `Skills: ${lastMatchedJob.matched_skills.join(", ")}`
      : "";
    const coverText = lastMatchedJob?.cover_letter || PROFILE.defaultCoverLetter;

    const alreadyDone = isAlreadySubmittedUrl(cachedJobsData);
    const confirmedNow = detectVerifiedConfirmation();
    const captchaNow = detectCaptchaChallenge();
    const syncHealthTxt = cachedSyncState
      ? `${cachedSyncState.connected ? "Backend Online" : "Offline Mode"}${cachedSyncState.pendingCount ? ` · ${cachedSyncState.pendingCount} pending` : ""}`
      : "Synced";

    let defaultStatusMsg = "Click Fill to complete form & attach PDF.";
    if (alreadyDone) {
      defaultStatusMsg = "⚠️ Already marked SUBMITTED / IN-PROCESS in DB — avoid duplicate apply.";
    } else if (confirmedNow) {
      defaultStatusMsg = "✅ Submission confirmation detected on page — click Mark Submitted to verify & sync.";
    } else if (captchaNow) {
      defaultStatusMsg = "🛑 CAPTCHA challenge detected — solve CAPTCHA after filling.";
    }

    const canQueueOutreach = Boolean(lastMatchedJob && (!lastMatchedJob.delivery_status || lastMatchedJob.delivery_status === "NONE"));

    shadow.innerHTML = `
      <style>
        .ja-wrap { display:flex; flex-direction:column; align-items:flex-end; gap:10px; }
        .ja-card {
          display:none; width:min(295px, calc(100vw - 32px)); background:linear-gradient(160deg, #0b1120 0%, #111827 100%); color:#f8fafc;
          border:1px solid rgba(56,189,248,0.35); border-radius:16px;
          box-shadow:0 18px 44px rgba(0,0,0,0.55); padding:13px; font-size:12px;
        }
        .ja-card.open { display:block; }
        .ja-head { display:flex; align-items:center; justify-content:space-between; margin-bottom:4px; }
        .ja-title { font-weight:800; font-size:13px; background:linear-gradient(90deg, #38bdf8, #818cf8); -webkit-background-clip:text; -webkit-text-fill-color:transparent; }
        .ja-close { background:none; border:none; color:#94a3b8; cursor:pointer; font-size:17px; line-height:1; }
        .ja-health { font-size:9.5px; color:#94a3b8; margin-bottom:5px; }
        .ja-job { font-size:11.5px; font-weight:600; color:#e2e8f0; margin-bottom:4px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
        .ja-tags { font-size:10px; color:#38bdf8; margin-bottom:6px; line-height:1.35; }
        .ja-status {
          background:rgba(15,23,42,0.9); border-left:3px solid #10b981; padding:7px 9px;
          border-radius:8px; font-size:11px; color:#cbd5e1; margin-bottom:9px; line-height:1.35;
        }
        .ja-primary {
          width:100%; background:linear-gradient(135deg,#6366f1,#06b6d4); color:#fff; border:none;
          border-radius:9px; padding:9px; font-weight:700; font-size:12px; cursor:pointer; margin-bottom:8px;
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
            <span class="ja-title">CareerOS Extension</span>
            <button class="ja-close" id="ja-close" title="Close">×</button>
          </div>
          <div class="ja-health" id="ja-sync-health">${syncHealthTxt}</div>
          <div class="ja-job" id="ja-job-title"></div>
          ${metaLine || skillsLine ? `<div class="ja-tags">${metaLine}${metaLine && skillsLine ? "<br/>" : ""}${skillsLine}</div>` : ""}
          <div class="ja-status" id="ja-status">${defaultStatusMsg}</div>
          <button class="ja-primary" id="ja-fill-btn">Fill Form & Attach Resume</button>
          <div class="ja-grid">
            <button class="ja-copy" id="cp-email">Copy Email</button>
            <button class="ja-copy" id="cp-phone">Copy Phone</button>
            <button class="ja-copy" id="cp-portfolio">Portfolio / LinkedIn</button>
            <button class="ja-copy" id="cp-github">Copy GitHub</button>
            <button class="ja-copy" id="cp-cover" style="grid-column:span 2;">Copy Cover Letter</button>
          </div>
          <div class="ja-grid" id="ja-sync-row" style="margin-top:6px;${lastMatchedJob ? "" : "display:none;"}">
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
        <button class="ja-fab" id="ja-fab" title="Click to Auto-Fill Form">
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
    shadow.getElementById("ja-fab").addEventListener("click", async () => {
      card.classList.add("open");
      await runAutofillEverywhere();
    });
    shadow.getElementById("ja-close").addEventListener("click", () => card.classList.remove("open"));
    shadow.getElementById("ja-fill-btn").addEventListener("click", runAutofillEverywhere);
    shadow.getElementById("cp-email").addEventListener("click", (e) => copyValue(PROFILE.email, e.target));
    shadow.getElementById("cp-phone").addEventListener("click", (e) => copyValue(PROFILE.phone, e.target));
    shadow.getElementById("cp-portfolio").addEventListener("click", (e) => copyValue(PROFILE.portfolio, e.target));
    shadow.getElementById("cp-github").addEventListener("click", (e) => copyValue(PROFILE.github, e.target));
    shadow.getElementById("cp-cover").addEventListener("click", (e) => copyValue(coverText, e.target));

    const markJob = (newStatus, btn) => {
      if (!lastMatchedJob?.job_id) return;
      btn.disabled = true;
      const missingReq = newStatus === "UNSUPPORTED_FORM" ? collectMissingRequiredFields() : [];
      const extra = {
        note:
          newStatus === "SUBMITTED"
            ? detectVerifiedConfirmation()
              ? "Verified submission confirmation page"
              : "Confirmed submitted by user in extension"
            : newStatus === "UNSUPPORTED_FORM"
            ? `Unsupported/manual required fields: ${missingReq.join(", ") || "portal custom fields"}`
            : "Marked closed in extension",
        unsupported_fields: missingReq,
      };
      syncJobStatusMessage(lastMatchedJob.job_id, newStatus, extra, (resp) => {
        btn.disabled = false;
        if (resp?.ok) {
          updateDrawerStatus(
            resp.synced
              ? `Synced ${newStatus} to CareerOS across devices!`
              : `Saved ${newStatus} locally (${resp.error || "will sync when token/network ready"}).`
          );
        } else {
          updateDrawerStatus("Could not update status.");
        }
      });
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
          contact: {
            email,
            company: lastMatchedJob?.company || "",
            role_focus: lastMatchedJob?.title || "Hiring Manager / Warm Referral",
            source_url: window.location.href,
          },
        },
        (resp) => {
          btn.disabled = false;
          if (resp?.data) cachedJobsData = resp.data;
          if (resp?.syncState) cachedSyncState = resp.syncState;
          if (resp?.ok) {
            updateDrawerStatus(resp.message || `Queued ${email} for outreach!`);
          } else {
            updateDrawerStatus(resp?.error || "Duplicate or invalid outreach email blocked.");
          }
        }
      );
    });

    if (confirmedNow && lastMatchedJob?.job_id && lastMatchedJob.status !== "SUBMITTED") {
      let interacted = false;
      try {
        interacted = sessionStorage.getItem(`careeros_interacted_${lastMatchedJob.job_id}`) === "1";
      } catch (_) {}
      if (interacted) {
        syncJobStatusMessage(
          lastMatchedJob.job_id,
          "SUBMITTED",
          { note: "Verified ATS submission confirmation page after autofill" },
          (resp) => {
            if (resp?.ok) {
              updateDrawerStatus(
                resp.synced
                  ? "✅ Verified submission confirmation & synced to CareerOS!"
                  : "✅ Verified submission confirmation (queued locally for sync)."
              );
            }
          }
        );
      }
    }
  }

  window.addEventListener("message", async (event) => {
    if (event.data?.type === "JOB_AGENT_FILL") {
      const res = await autofillCurrentDocument(event.data.coverLetter || null);
      try {
        window.top.postMessage({ type: "JOB_AGENT_FILL_RESULT", filled: res.filled, resumes: res.resumes }, "*");
      } catch (_) {}
    } else if (window === window.top && event.data?.type === "JOB_AGENT_FILL_RESULT") {
      totalFilledThisRun += Number(event.data.filled || 0);
      totalResumesThisRun += Number(event.data.resumes || 0);
      const msg = [];
      if (totalFilledThisRun > 0) msg.push(`Filled ${totalFilledThisRun} fields`);
      if (totalResumesThisRun > 0) msg.push("Resume PDF attached");
      if (msg.length) updateDrawerStatus(`${msg.join(" · ")}. Review & complete remaining fields.`);
    }
  });

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg?.type === "TRIGGER_FILL_FROM_POPUP") {
      renderWidget(true);
      if (window === window.top && shadow) {
        shadow.getElementById("ja-card")?.classList.add("open");
        runAutofillEverywhere().then(() => sendResponse({ ok: true }));
      } else {
        autofillCurrentDocument().then(() => sendResponse({ ok: true }));
      }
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
  }

  init();
})();

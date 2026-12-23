(() => {
  "use strict";
  const NS = (globalThis.CareerOS = globalThis.CareerOS || {});

  const CATEGORY = {
    KNOWN_FACTUAL: "A_KNOWN_FACTUAL",
    RESUME_DERIVED: "B_RESUME_DERIVED",
    CONTEXTUAL: "C_CONTEXTUAL",
    PREFERENCES: "D_PREFERENCES",
    LEGAL_DECLARATIONS: "E_LEGAL_DECLARATIONS",
    SENSITIVE_DISCLOSURES: "F_SENSITIVE_DISCLOSURES",
    UNKNOWN: "G_UNKNOWN",
  };

  const LEGAL_FIELDS = new Set([
    "competing_interests",
    "non_compete_agreement",
    "employee_relationship",
    "government_official",
    "family_government_official",
    "merchant_supplier_referral_conflict",
    "declaration_acknowledgement",
    "acknowledgement_date",
    "privacy_consent",
    "plagiarism_declaration",
    "captcha",
  ]);

  const SENSITIVE_FIELDS = new Set(["gender", "disability", "race_ethnicity", "veteran", "accommodation_request"]);

  const PREFERENCE_FIELDS = new Set([
    "relocation",
    "remote_preference",
    "location_preference",
    "preferred_employment_type",
    "notice_period",
    "salary_expectations",
    "start_date",
    "availability",
    "how_did_you_hear",
    "referral_source",
    "work_authorisation",
    "sponsorship",
    "currently_enrolled",
    "previous_employee",
    "location_city_check",
  ]);

  const RESUME_DERIVED_FIELDS = new Set([
    "technical_skills",
    "programming_languages",
    "projects",
    "certifications",
    "work_experience",
    "internship_experience",
    "employment_history",
    "cover_letter",
  ]);

  const FACTUAL_FIELDS = new Set([
    "first_name", "last_name", "full_name", "preferred_name",
    "email", "phone", "phone_local", "country_code",
    "address", "city", "state", "postal_code", "country", "nationality",
    "linkedin", "github", "portfolio", "resume",
    "university", "college", "degree", "major", "specialisation",
    "graduation_date", "graduation_month", "graduation_year", "start_year",
    "current_status", "experience_level", "years_of_experience",
    "current_employer", "current_title",
  ]);

  function classifyQuestionCategory(canonicalField, fieldCtx) {
    if (LEGAL_FIELDS.has(canonicalField)) return CATEGORY.LEGAL_DECLARATIONS;
    if (SENSITIVE_FIELDS.has(canonicalField)) return CATEGORY.SENSITIVE_DISCLOSURES;
    if (canonicalField === "gpa_or_grades" || canonicalField === "postal_code" || canonicalField === "unknown") {
      // Contextual open-ended textarea question check
      if (
        fieldCtx?.controlType === "textarea" &&
        /\b(why|interest|describe|tell us|project|experience|motivation|skills|fit)\b/i.test(fieldCtx.questionLabel || "")
      ) {
        return CATEGORY.CONTEXTUAL;
      }
      return CATEGORY.UNKNOWN;
    }
    if (PREFERENCE_FIELDS.has(canonicalField)) return CATEGORY.PREFERENCES;
    if (RESUME_DERIVED_FIELDS.has(canonicalField)) return CATEGORY.RESUME_DERIVED;
    if (FACTUAL_FIELDS.has(canonicalField)) return CATEGORY.KNOWN_FACTUAL;
    return CATEGORY.UNKNOWN;
  }

  function buildTruthfulContextualFallback(question, profile, jobMeta = {}) {
    const q = String(question || "").toLowerCase();
    const pm = NS.ProfileManager;
    const comp = jobMeta.company || "your engineering team";
    const title = jobMeta.jobTitle || "this engineering role";
    const per = profile?.personal || {};
    const edu = profile?.education || {};
    const langStr = (profile?.skills?.programming_languages || ["Java", "Python", "SQL", "JavaScript", "HTML", "CSS"]).join(", ");
    const skillStr = pm ? pm.formatSkillsSummary(profile) : langStr;
    const projStr = pm ? pm.formatProjectsSummary(profile) : "";
    const certStr = pm ? pm.formatCertificationsSummary(profile) : "";

    if (/programming languages|tech stack|skills|frameworks|tools/.test(q)) {
      return `My core programming languages are ${langStr}, alongside ${skillStr}. Recent projects: ${projStr}`;
    }
    if (/certific/.test(q) && certStr) {
      return `Verified certifications: ${certStr}.`;
    }
    if (/relevant experience|work experience|internship|projects|describe.*experience|tell us about/.test(q)) {
      return (
        `I am an undergraduate fresher (B.Tech ${edu.specialisation || "CSE (AI)"} at ${edu.college || "PSIT"}, ${edu.university || "AKTU"}, expecting graduation ${edu.expected_graduation || "2028"}). ` +
        `Through hands-on engineering projects rather than prior full-time employment, I have built: ${projStr}`
      );
    }
    if (/linux|open source|github/.test(q)) {
      return (
        `I use Linux daily for Java, Spring Boot, PostgreSQL, Docker, Python, and Git workflows, and publish my repositories at ${profile?.links?.github || "https://github.com/ayush5002466"}.`
      );
    }
    if (/why.*(role|company|paypal|interested|want to work|join|good fit|hire)|why should we hire|motivation|cover letter|about yourself|additional information/.test(q)) {
      if (jobMeta.cover_letter && !/why/i.test(q.slice(0, 12))) return jobMeta.cover_letter;
      return (
        `I am ${per.full_name || "Ayush Saraswat"}, a B.Tech CSE (AI) undergraduate at ${edu.college || "PSIT"}, ${edu.university || "AKTU"} (graduating ${edu.expected_graduation || "2028"}) in ${per.city || "Kanpur"}, ${per.country || "India"}. ` +
        `I am applying for ${title} at ${comp} because my hands-on work in Java, Spring Boot, Spring Data JPA, PostgreSQL, REST APIs, Python, and Docker (` +
        `including a Dockerized Task Manager REST API with JUnit tests and an Autonomous AI Job Agent) aligns closely with building reliable backend systems.`
      );
    }
    return "";
  }

  async function requestAiContextualAnswer({ question, profile, jobMeta = {}, options = [] }) {
    if (typeof chrome !== "undefined" && chrome.runtime?.sendMessage) {
      try {
        const resp = await new Promise((resolve) => {
          chrome.runtime.sendMessage(
            {
              type: "GENERATE_AI_ANSWER",
              payload: {
                question: String(question || "").slice(0, 500),
                company: jobMeta.company || "",
                jobTitle: jobMeta.jobTitle || "",
                jobDescription: String(jobMeta.description || "").slice(0, 1400),
                options: Array.isArray(options) ? options.slice(0, 30) : [],
                profileSummary: {
                  education: `${profile?.education?.degree || "B.Tech"} in ${profile?.education?.specialisation || "CSE (AI)"} at ${profile?.education?.college || "PSIT"}, ${profile?.education?.university || "AKTU"} (Expected ${profile?.education?.expected_graduation || "2028"})`,
                  experience_level: profile?.education?.experience_level || "Fresher",
                  location: `${profile?.personal?.city || "Kanpur"}, ${profile?.personal?.state || "Uttar Pradesh"}, ${profile?.personal?.country || "India"}`,
                  skills: profile?.skills?.all || [],
                  projects: profile?.projects || [],
                  certifications: profile?.certifications || [],
                },
              },
            },
            (r) => resolve(r)
          );
        });
        if (resp?.ok && resp.answer) return { answer: resp.answer, source: resp.source || "ai_groq" };
      } catch (err) {
        console.warn("[CareerOS:QuestionIntel] AI bridge fallback:", err);
      }
    }
    const fallback = buildTruthfulContextualFallback(question, profile, jobMeta);
    return { answer: fallback, source: fallback ? "grounded_template" : "none" };
  }

  async function resolveQuestionPlan(fieldCtx, mappedField, profile, jobMeta = {}, allowAi = false) {
    const canonical = mappedField?.canonicalField || "unknown";
    const category = classifyQuestionCategory(canonical, fieldCtx);
    const pm = NS.ProfileManager;
    const am = NS.AnswerMemory;

    // 1. Check legal declarations first (NEVER auto-submit without explicit user confirmation)
    if (category === CATEGORY.LEGAL_DECLARATIONS) {
      if (canonical === "captcha") {
        return { category, canonicalField: canonical, autoFillAllowed: false, requiresConfirmation: true, answer: null, reason: "CAPTCHA requires human completion" };
      }
      // Check company-scoped explicit saved legal answer if user already confirmed for this exact company
      const saved = am ? await am.findStoredAnswer(fieldCtx.questionLabel, canonical, jobMeta.company) : null;
      if (saved && saved.scope === "company_specific" && saved.company.toLowerCase() === String(jobMeta.company || "").toLowerCase()) {
        return { category, canonicalField: canonical, autoFillAllowed: true, requiresConfirmation: true, answer: saved.answer_value, source: "confirmed_company_declaration" };
      }
      return {
        category,
        canonicalField: canonical,
        autoFillAllowed: false,
        requiresConfirmation: true,
        answer: null,
        reason: `Legal / compliance declaration (${canonical.replace(/_/g, " ")}) requires explicit user confirmation`,
      };
    }

    // 2. Check sensitive voluntary disclosures & accommodations (NEVER infer; only use explicit user-consented choice)
    if (category === CATEGORY.SENSITIVE_DISCLOSURES) {
      const lookupKey = canonical === "accommodation_request" ? "accommodation" : canonical;
      const consented = profile?.voluntary_disclosures?.[lookupKey] || profile?.voluntary_disclosures?.[canonical];
      if (consented) {
        return {
          category,
          canonicalField: canonical,
          autoFillAllowed: true,
          requiresConfirmation: true,
          allowLeaveBlank: true,
          answer: consented,
          source: "consented_disclosure",
        };
      }
      return {
        category,
        canonicalField: canonical,
        autoFillAllowed: false,
        requiresConfirmation: true,
        allowLeaveBlank: true,
        answer: null,
        reason: `Optional voluntary disclosure (${canonical.replace(/_/g, " ")}) — left blank unless configured`,
      };
    }

    // 3. Check user-confirmed Answer Memory (from manual corrections / dashboard)
    if (am && canonical !== "resume" && canonical !== "non_resume_file") {
      const remembered = await am.findStoredAnswer(fieldCtx.questionLabel, canonical, jobMeta.company);
      if (remembered && remembered.answer_value) {
        return {
          category,
          canonicalField: canonical,
          autoFillAllowed: true,
          requiresConfirmation: false,
          answer: remembered.answer_value,
          source: "answer_memory",
        };
      }
    }

    // 4. Deterministic verified profile values (A, B, D)
    if (canonical === "non_resume_file") {
      return { category: CATEGORY.UNKNOWN, canonicalField: canonical, autoFillAllowed: false, requiresConfirmation: false, answer: null, reason: "Non-resume file upload skipped" };
    }
    if (canonical === "resume") {
      return { category, canonicalField: "resume", autoFillAllowed: true, requiresConfirmation: false, answer: profile?.resume?.filename || "Ayush_Saraswat_resume.pdf", source: "resume_uploader" };
    }
    if (canonical === "postal_code" || canonical === "gpa_or_grades") {
      const val = canonical === "postal_code" ? (profile?.personal?.postal_code || "") : "";
      if (!val) {
        return {
          category: CATEGORY.UNKNOWN,
          canonicalField: canonical,
          autoFillAllowed: false,
          requiresConfirmation: true,
          answer: null,
          reason: `${canonical === "postal_code" ? "Postal/PIN code" : "Academic grade/GPA"} is not in verified profile — review/enter manually`,
        };
      }
      return { category: CATEGORY.KNOWN_FACTUAL, canonicalField: canonical, autoFillAllowed: true, requiresConfirmation: false, answer: val, source: "profile" };
    }

    // Logical mapping for "Are you currently based in <City>?" (GitLab, etc.)
    if (canonical === "location_city_check") {
      const q = (fieldCtx.questionLabel || "").toLowerCase();
      const myCity = (profile?.personal?.city || "Kanpur").toLowerCase();
      const myCountry = (profile?.personal?.country || "India").toLowerCase();
      const m = q.match(/(?:based|located|living|residing)\s+in\s+([a-z][a-z\s.-]{1,28})/i);
      if (m) {
        const targetLoc = m[1].replace(/[?.,!*]+$/, "").trim();
        const isMatch = targetLoc.includes(myCity) || targetLoc === myCountry;
        return {
          category: CATEGORY.PREFERENCES,
          canonicalField: canonical,
          autoFillAllowed: true,
          requiresConfirmation: false,
          answer: isMatch ? "Yes" : "No",
          source: "verified_city_comparison",
        };
      }
    }

    // Work authorisation & sponsorship derived truthfully from Indian citizenship + question/job location
    if (canonical === "work_authorisation") {
      const q = (fieldCtx.questionLabel || "").toLowerCase();
      const jLoc = String(jobMeta.location || "").toLowerCase();
      const mentionsIndia = /\bindia\b/.test(q) || (!/\b(united states|\bus\b|\bu\.s\b|united kingdom|\buk\b|europe|\beu\b|canada|australia|singapore)\b/.test(q) && /\bindia\b/.test(jLoc));
      const mentionsForeign = /\b(united states|\bus\b|\bu\.s\b|united kingdom|\buk\b|europe|\beu\b|canada|australia|singapore)\b/.test(q);
      if (mentionsIndia) {
        return { category: CATEGORY.PREFERENCES, canonicalField: canonical, autoFillAllowed: true, requiresConfirmation: false, answer: "Yes", source: "verified_citizenship_india" };
      }
      if (mentionsForeign) {
        return { category: CATEGORY.PREFERENCES, canonicalField: canonical, autoFillAllowed: true, requiresConfirmation: false, answer: "No", source: "verified_citizenship_india" };
      }
      return {
        category: CATEGORY.PREFERENCES,
        canonicalField: canonical,
        autoFillAllowed: false,
        requiresConfirmation: true,
        answer: null,
        reason: "Work authorisation country ambiguous — confirm jurisdiction manually",
      };
    }
    if (canonical === "sponsorship") {
      const q = (fieldCtx.questionLabel || "").toLowerCase();
      const jLoc = String(jobMeta.location || "").toLowerCase();
      const foreignCountry = /\b(united states|\bus\b|\bu\.s\b|united kingdom|\buk\b|europe|\beu\b|canada|australia|singapore|international|abroad)\b/.test(q);
      if (/\bindia\b/.test(q) || (!foreignCountry && /\bindia\b/.test(jLoc))) {
        return { category: CATEGORY.PREFERENCES, canonicalField: canonical, autoFillAllowed: true, requiresConfirmation: false, answer: "No", source: "verified_citizenship_india" };
      }
      if (foreignCountry) {
        return { category: CATEGORY.PREFERENCES, canonicalField: canonical, autoFillAllowed: true, requiresConfirmation: false, answer: "Yes", source: "verified_citizenship_india" };
      }
      return {
        category: CATEGORY.PREFERENCES,
        canonicalField: canonical,
        autoFillAllowed: false,
        requiresConfirmation: true,
        answer: null,
        reason: "Visa sponsorship question requires confirmation based on target country",
      };
    }
    if (canonical === "relocation") {
      return { category: CATEGORY.PREFERENCES, canonicalField: canonical, autoFillAllowed: true, requiresConfirmation: false, answer: profile?.preferences?.willing_to_relocate === false ? "No" : "Yes", source: "preferences" };
    }
    if (canonical === "currently_enrolled") {
      return { category: CATEGORY.PREFERENCES, canonicalField: canonical, autoFillAllowed: true, requiresConfirmation: false, answer: profile?.education?.currently_enrolled ? "Yes" : "No", source: "education" };
    }
    if (canonical === "previous_employee") {
      return { category: CATEGORY.PREFERENCES, canonicalField: canonical, autoFillAllowed: true, requiresConfirmation: false, answer: "No", source: "verified_fresher" };
    }

    if (canonical !== "unknown" && pm) {
      if (
        canonical === "cover_letter" &&
        !jobMeta.cover_letter &&
        /why|interest|join|motivation/i.test(fieldCtx.questionLabel || "")
      ) {
        const companyAware = buildTruthfulContextualFallback(fieldCtx.questionLabel, profile, jobMeta);
        if (companyAware) {
          return { category: CATEGORY.CONTEXTUAL, canonicalField: canonical, autoFillAllowed: true, requiresConfirmation: false, answer: companyAware, source: "grounded_company_template" };
        }
      }
      let val = pm.getValueForCanonicalField(profile, canonical, jobMeta);
      if (canonical === "phone" && fieldCtx?.element?.maxLength === 10) {
        val = pm.getValueForCanonicalField(profile, "phone_local", jobMeta);
      }
      if (val) {
        return { category, canonicalField: canonical, autoFillAllowed: true, requiresConfirmation: false, answer: val, source: "profile" };
      }
    }

    // 5. Contextual open-ended question (AI or grounded template)
    if (category === CATEGORY.CONTEXTUAL) {
      if (allowAi) {
        const aiRes = await requestAiContextualAnswer({
          question: fieldCtx.questionLabel,
          profile,
          jobMeta,
          options: fieldCtx.options,
        });
        if (aiRes.answer) {
          return { category, canonicalField: canonical, autoFillAllowed: true, requiresConfirmation: false, answer: aiRes.answer, source: aiRes.source };
        }
      } else {
        const tpl = buildTruthfulContextualFallback(fieldCtx.questionLabel, profile, jobMeta);
        if (tpl) {
          return { category, canonicalField: canonical, autoFillAllowed: true, requiresConfirmation: false, answer: tpl, source: "grounded_template" };
        }
      }
    }

    return {
      category: CATEGORY.UNKNOWN,
      canonicalField: canonical,
      autoFillAllowed: false,
      requiresConfirmation: true,
      answer: null,
      reason: "Unknown or custom question — review and save answer for reuse",
    };
  }

  NS.QuestionIntelligence = {
    CATEGORY,
    classifyQuestionCategory,
    buildTruthfulContextualFallback,
    requestAiContextualAnswer,
    resolveQuestionPlan,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = NS.QuestionIntelligence;
  }
})();

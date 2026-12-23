(() => {
  "use strict";
  const NS = (globalThis.CareerOS = globalThis.CareerOS || {});

  const EMBEDDED_FALLBACK_PROFILE = {
    schema_version: 2,
    personal: {
      first_name: "Ayush",
      last_name: "Saraswat",
      full_name: "Ayush Saraswat",
      preferred_name: "Ayush",
      email: "ayushsaraswat861@gmail.com",
      phone: "+919555171241",
      phone_local: "9555171241",
      country_code: "+91",
      country: "India",
      nationality: "Indian",
      city: "Kanpur",
      state: "Uttar Pradesh",
      location: "Kanpur, Uttar Pradesh, India",
      address: "Kanpur, Uttar Pradesh, India",
      postal_code: "",
    },
    education: {
      degree: "Bachelor of Technology (B.Tech)",
      degree_short: "B.Tech",
      specialisation: "Computer Science Engineering with Artificial Intelligence",
      major: "Computer Science & Engineering (AI)",
      branch: "Computer Science and Engineering",
      college: "PSIT",
      school_full: "Pranveer Singh Institute of Technology (PSIT), AKTU",
      university: "AKTU",
      start_year: "2024",
      current_academic_year: "3rd Year",
      expected_graduation: "2028",
      expected_graduation_month: "May",
      expected_graduation_date: "2028-05",
      cgpa_or_percentage: "",
      current_status: "Undergraduate student",
      experience_level: "Fresher",
      years_of_experience: "0",
      currently_enrolled: true,
      current_employer: "PSIT, AKTU (Undergraduate Student)",
      current_title: "B.Tech CSE (AI) Student / Backend Developer",
      previous_employment_history:
        "Fresher — currently a 3rd-year B.Tech CSE (AI) student with no prior full-time employment (academic & personal engineering projects only).",
    },
    skills: {
      all: [
        "Java", "Spring Boot", "Python", "JavaScript", "HTML", "CSS", "React",
        "PostgreSQL", "REST APIs", "Git", "Docker", "Machine Learning", "Artificial Intelligence",
        "Spring Data JPA", "JUnit", "Swagger / OpenAPI",
      ],
      programming_languages: ["Java", "Python", "JavaScript", "SQL", "HTML", "CSS"],
    },
    projects: [
      {
        name: "Task Manager REST API",
        url: "https://github.com/ayush5002466/task-manager",
        stack: "Java 21, Spring Boot, Spring Data JPA, PostgreSQL 17, Docker Compose, Swagger/OpenAPI, JUnit",
        summary:
          "Built a Spring Boot CRUD REST API with five endpoints persisted to PostgreSQL via Spring Data JPA, centralized exception handling, Docker Compose setup, OpenAPI docs, and 6 JUnit tests.",
      },
      {
        name: "Autonomous AI Job Application Agent",
        url: "https://github.com/ayush5002466/job-agent",
        stack: "Python, SQLite, Groq (LLM), GitHub Actions, BeautifulSoup, Playwright",
        summary:
          "Architected a 24/7 serverless job discovery, LLM scoring, form automation, IMAP OTP extraction, and outreach pipeline deployed on GitHub Actions.",
      },
    ],
    certifications: [
      "Blockchain Basics – Cyfrin Updraft (2026)",
      "Database Structures and Management with MySQL – Meta (Coursera, Sep 2026, Grade 85%)",
      "MySQL for Data Analytics and Business Intelligence – Meta",
    ],
    links: {
      linkedin: "https://www.linkedin.com/in/ayush-saraswat/",
      github: "https://github.com/ayush5002466",
      portfolio: "https://my-portfolio-six-theta-yil8fepa0s.vercel.app/",
    },
    preferences: {
      preferred_employment_type: "Internship / Graduate Entry-Level",
      authorized_to_work_india: true,
      requires_sponsorship_outside_india: true,
      willing_to_relocate: true,
      remote_work_preference: "Open to Onsite, Hybrid, and Remote",
      preferred_locations: ["Kanpur", "Bengaluru", "Noida", "Gurugram", "Hyderabad", "Pune", "Remote"],
      notice_period: "Immediate",
      availability: "Immediate",
      start_date: "Immediate / Summer Internship",
      salary_expectations: "Negotiable / Standard Intern Stipend",
      how_did_you_hear: "Company Careers Website",
    },
    resume: {
      filename: "Ayush_Saraswat_resume.pdf",
      mime_type: "application/pdf",
      approved: true,
      default_cover_letter:
        "I am Ayush Saraswat, a third-year B.Tech Computer Science Engineering (AI) student at PSIT, AKTU (graduating May 2028) in Kanpur, Uttar Pradesh, India. " +
        "I build backend services using Java, Spring Boot, Python, JavaScript, HTML, CSS, PostgreSQL, REST APIs, Git, and Docker alongside Machine Learning / AI coursework. " +
        "I would welcome the opportunity to contribute to your engineering team.",
    },
    voluntary_disclosures: { gender: null, disability: null, race_ethnicity: null, veteran: null, accommodation: null },
    legal_declarations: {},
  };

  function deepMerge(base, patch) {
    const out = { ...(base || {}) };
    if (!patch || typeof patch !== "object") return out;
    for (const [k, v] of Object.entries(patch)) {
      if (v && typeof v === "object" && !Array.isArray(v) && out[k] && typeof out[k] === "object" && !Array.isArray(out[k])) {
        out[k] = deepMerge(out[k], v);
      } else if (v !== undefined) {
        out[k] = v;
      }
    }
    return out;
  }

  let cachedProfile = null;

  async function loadProfile(force = false) {
    if (cachedProfile && !force) return cachedProfile;
    let base = JSON.parse(JSON.stringify(EMBEDDED_FALLBACK_PROFILE));

    if (typeof chrome !== "undefined" && chrome.runtime?.getURL) {
      try {
        const resp = await fetch(chrome.runtime.getURL("candidate_profile.json"));
        if (resp.ok) {
          const parsed = await resp.json();
          base = deepMerge(base, parsed);
        }
      } catch (err) {
        console.warn("[CareerOS:Profile] Failed to load bundled candidate_profile.json:", err);
      }
    }

    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      try {
        const st = await chrome.storage.local.get(["jobAgentData", "candidateProfilePatch", "consentedDisclosures"]);
        if (st.jobAgentData?.candidate_profile) {
          base = deepMerge(base, st.jobAgentData.candidate_profile);
        }
        if (st.candidateProfilePatch) {
          base = deepMerge(base, st.candidateProfilePatch);
        }
        if (st.consentedDisclosures) {
          base.voluntary_disclosures = deepMerge(base.voluntary_disclosures, st.consentedDisclosures);
        }
      } catch (err) {
        console.warn("[CareerOS:Profile] Storage merge skipped:", err);
      }
    }

    cachedProfile = base;
    return cachedProfile;
  }

  async function saveProfilePatch(patch) {
    cachedProfile = deepMerge(await loadProfile(), patch);
    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      const st = await chrome.storage.local.get(["candidateProfilePatch"]);
      const nextPatch = deepMerge(st.candidateProfilePatch || {}, patch);
      await chrome.storage.local.set({ candidateProfilePatch: nextPatch });
    }
    return cachedProfile;
  }

  async function saveConsentDisclosure(key, value) {
    if (!key) return null;
    const p = await loadProfile();
    p.voluntary_disclosures = p.voluntary_disclosures || {};
    p.voluntary_disclosures[key] = value;
    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      const st = await chrome.storage.local.get(["consentedDisclosures"]);
      const next = { ...(st.consentedDisclosures || {}), [key]: value };
      await chrome.storage.local.set({ consentedDisclosures: next });
    }
    return p;
  }

  function formatSkillsSummary(p) {
    return (p?.skills?.all || []).join(", ");
  }

  function formatProjectsSummary(p) {
    const projs = p?.projects || [];
    if (!projs.length) return "";
    return projs.map((pr) => `${pr.name} (${pr.stack}): ${pr.summary}`).join(" | ");
  }

  function formatCertificationsSummary(p) {
    return (p?.certifications || []).join("; ");
  }

  function getValueForCanonicalField(profile, key, jobMeta = {}) {
    const p = profile || EMBEDDED_FALLBACK_PROFILE;
    const per = p.personal || {};
    const edu = p.education || {};
    const lnk = p.links || {};
    const pref = p.preferences || {};

    switch (key) {
      case "first_name": return per.first_name || "";
      case "last_name": return per.last_name || "";
      case "full_name": return per.full_name || "";
      case "preferred_name": return per.preferred_name || per.first_name || "";
      case "email": return per.email || "";
      case "phone": return per.phone || "";
      case "phone_local": return per.phone_local || "";
      case "country_code": return per.country_code || "+91";
      case "address": return per.address || per.location || "";
      case "city": return per.city || "";
      case "state": return per.state || "";
      case "postal_code": return per.postal_code || ""; // Never fabricate if empty
      case "country": return per.country || "India";
      case "nationality": return per.nationality || "Indian";
      case "linkedin": return lnk.linkedin || "";
      case "github": return lnk.github || "";
      case "portfolio": return lnk.portfolio || "";
      case "cover_letter": return jobMeta.cover_letter || p.resume?.default_cover_letter || "";
      case "university": return edu.school_full || edu.university || "";
      case "college": return edu.college || edu.school_full || "";
      case "degree": return edu.degree || "";
      case "branch": return edu.branch || edu.major || "";
      case "major": return edu.major || edu.branch || edu.specialisation || "";
      case "specialisation": return edu.specialisation || "";
      case "current_academic_year": return edu.current_academic_year || "3rd Year";
      case "gpa_or_grades": return edu.cgpa_or_percentage || "";
      case "start_year": return edu.start_year || "";
      case "graduation_date":
      case "graduation_month":
        return `${edu.expected_graduation_month || "May"} ${edu.expected_graduation || "2028"}`;
      case "graduation_year": return edu.expected_graduation || "2028";
      case "notice_period": return pref.notice_period || pref.availability || "Immediate";
      case "preferred_employment_type": return pref.preferred_employment_type || "Internship";
      case "start_date":
      case "availability": return pref.availability || "Immediate";
      case "current_status": return edu.current_status || "Undergraduate student";
      case "experience_level": return edu.experience_level || "Fresher";
      case "years_of_experience": return edu.years_of_experience || "0";
      case "current_employer": return edu.current_employer || "";
      case "current_title": return edu.current_title || "";
      case "technical_skills": return formatSkillsSummary(p);
      case "programming_languages": return (p.skills?.programming_languages || ["Java", "Python", "JavaScript", "SQL", "HTML", "CSS"]).join(", ");
      case "projects": return formatProjectsSummary(p);
      case "certifications": return formatCertificationsSummary(p);
      case "internship_experience":
      case "work_experience":
      case "employment_history":
        return (
          (edu.previous_employment_history || "Currently a third-year B.Tech CSE (AI) undergraduate fresher seeking my first industry internship.") +
          " Verified projects: " + formatProjectsSummary(p)
        );
      case "salary_expectations": return pref.salary_expectations || "Negotiable / Standard Intern Stipend";
      case "remote_preference": return pref.remote_work_preference || "Open to Onsite, Hybrid, and Remote";
      case "location_preference": return (pref.preferred_locations || ["Bengaluru", "Kanpur", "Remote"]).join(", ");
      case "how_did_you_hear":
      case "referral_source": return pref.how_did_you_hear || "Company Careers Website";
      case "previous_employee": return "No";
      default: return "";
    }
  }

  NS.ProfileManager = {
    EMBEDDED_FALLBACK_PROFILE,
    loadProfile,
    saveProfilePatch,
    saveConsentDisclosure,
    getValueForCanonicalField,
    formatSkillsSummary,
    formatProjectsSummary,
    formatCertificationsSummary,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = NS.ProfileManager;
  }
})();

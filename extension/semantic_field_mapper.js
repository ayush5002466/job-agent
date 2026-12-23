(() => {
  "use strict";
  const NS = (globalThis.CareerOS = globalThis.CareerOS || {});

  // Ordered intentionally so specific legal/sensitive/education patterns win before broad keywords
  const FIELD_RULES = [
    { key: "captcha", re: /\b(captcha|recaptcha|hcaptcha|turnstile|human verification)\b/i },

    // PayPal, GitLab & compliance legal / conflict declarations
    { key: "declaration_acknowledgement", re: /\b(declaration acknowledg|certify that the information|acknowledge and agree|i affirm|i certify|truthful and accurate|false statement|under penalty)\b/i },
    { key: "acknowledgement_date", re: /\b(date of acknowledg|acknowledg\w*\s+date|signature date|date signed)\b/i },
    { key: "non_compete_agreement", re: /\b(employment agreements?|post-?employment restrictions?|non-?compete|restraint of trade|restrictive covenant|post employment obligation)\b/i },
    { key: "competing_interests", re: /\b(competing business|conflict of interest|outside business|competing interest|board member|advisor to a competitor)\b/i },
    { key: "family_government_official", re: /\b((family|relative|spouse|parent|sibling).{0,50}(government official|public official|state-owned)|(government official|public official).{0,50}(family|relative|spouse))\b/i },
    { key: "government_official", re: /\b(current government official|government official|public official|political candidate|regulatory agency|state-owned enterprise)\b/i },
    { key: "merchant_supplier_referral_conflict", re: /\b(merchant|supplier|vendor|business partner).{0,60}(refer|relationship|benefit|influence|government)\b/i },
    { key: "employee_relationship", re: /\b((family|personal|relative|close friend).{0,50}(employee|staff|worker|at paypal|worked here)|relatives? employed|related to a current employee|refer\w*\s+employee)\b/i },

    // Voluntary EEO / sensitive demographics & accommodations
    { key: "accommodation_request", re: /\b(adjustments? (?:we can make )?to assist|reasonable accommodation|accommodation request|accessibility support|require.*adjustment)\b/i },
    { key: "disability", re: /\b(disability|disabled|impairment|section 503|handicap|health condition)\b/i },
    { key: "gender", re: /\b(gender|sex\b|pronoun|male\/female|man\/woman|non-binary|transgender)\b/i },
    { key: "race_ethnicity", re: /\b(race|ethnic|hispanic|latino|minority|indigenous|caste|equal opportunity demographic)\b/i },
    { key: "veteran", re: /\b(veteran|military service|protected veteran|armed forces)\b/i },

    // Resume / Cover letter / Links
    { key: "resume", re: /\b(resume|cv|curriculum vitae|upload.*document)\b/i },
    { key: "cover_letter", re: /\b(cover letter|letter of interest|why (?:are you|do you want|this role)|motivation|about yourself|why should we hire|anything else you would like|additional information)\b/i },
    { key: "linkedin", re: /\blinked\s*in|linkedin profile\b/i },
    { key: "github", re: /\bgit\s*hub|github url|git repository\b/i },
    { key: "portfolio", re: /\b(portfolio|personal website|website|homepage|blog|demo link)\b/i },

    // PayPal / GitLab / ATS application metadata & city proximity checks
    { key: "location_city_check", re: /\b(are you (?:currently )?(?:based|located|living|residing) in\s+[a-z][a-z\s.-]{1,30}|currently based in\s+[a-z])/i },
    { key: "how_did_you_hear", re: /\b(how did you hear|where did you learn|referral source|source of application|how did you find)\b/i },
    { key: "previous_employee", re: /\b(previous employee|previously employed|previously worked|ever worked for|former employee|worked at or consulted|consulted for|worked for (?:this|the) company|worked at (?:paypal|google|microsoft|gitlab|amazon)|interned with)\b/i },
    { key: "privacy_consent", re: /\b(privacy notice|privacy policy|gdpr|data processing|recruitment privacy|terms and conditions|consent to store)\b/i },
    { key: "plagiarism_declaration", re: /\b(plagiarism|own words|generated content)\b/i },

    // Work Auth / Sponsorship / Relocation / Remote / Salary / Start
    { key: "sponsorship", re: /\b(sponsor|visa sponsorship|h-?1b|immigration|require.*visa)\b/i },
    { key: "work_authorisation", re: /\b(authori[sz]ed to work|eligible to work|right to work|legal right to work|work permit|work authori[sz]ation)\b/i },
    { key: "relocation", re: /\b(relocat|willing to move|open to relocate|commute)\b/i },
    { key: "remote_preference", re: /\b(remote work|work mode|hybrid|on-?site|in-office preference)\b/i },
    { key: "location_preference", re: /\b(location preference|preferred work location|office location|preferred city)\b/i },
    { key: "preferred_employment_type", re: /\b(employment type|job type|full-?time or (?:part-?time|internship)|role type)\b/i },
    { key: "salary_expectations", re: /\b(salary|compensation|expected ctc|current ctc|stipend|pay expectation|desired pay)\b/i },
    { key: "notice_period", re: /\b(notice period|how much notice)\b/i },
    { key: "availability", re: /\b(availability|earliest start|when can you join|when are you available|how soon can you start|available for internships?)\b/i },
    { key: "start_date", re: /\b(start date|available from|joining date|cohort start)\b/i },

    // Personal identity & contact (multi-language + synonym support)
    { key: "email", re: /\b(e-?mail|correo|courriel|e-mail-adresse)\b/i },
    { key: "country_code", re: /\b(country code|phone code|dial code|calling code|phone country|telephone prefix|isd)\b/i },
    { key: "phone", re: /\b(phone|mobile|telephone|cell|contact number|whatsapp|t[eé]l[eé]phone|tel[eé]fono|telefonnummer)\b/i },
    { key: "preferred_name", re: /\b(preferred\s*name|name you(?:'d| would)? prefer to use|name to use|nickname|chosen\s*name)\b/i },
    { key: "first_name", re: /\b(first\s*name|given\s*name|forename|fname|pr[eé]nom|vorname|nombre)\b/i },
    { key: "last_name", re: /\b(last\s*name|family\s*name|surname|lname|nom de famille|nachname|apellido)\b/i },
    { key: "full_name", re: /\b(full\s*name|legal\s*name|candidate\s*name|your\s*name|^name$|complete name)\b/i },
    { key: "nationality", re: /\b(nationality|citizenship|citizen)\b/i },
    { key: "postal_code", re: /\b(postal\s*code|zip\s*code|pin\s*code|pincode|postcode|zip)\b/i },
    { key: "city", re: /\b(city|town|current city|hometown|municipality|ciudad|ville|stadt)\b/i },
    { key: "state", re: /\b(state|province|region|territory|prefecture)\b/i },
    { key: "country", re: /\b(country|country of residence|country you reside|location country|pa[ií]s|pays|land)\b/i },
    { key: "address", re: /\b(street\s*address|home\s*address|mailing\s*address|address\s*line|current\s*address|current\s*location)\b/i },

    // Education & Experience & Skills
    { key: "gpa_or_grades", re: /\b(gpa|cgpa|grade|percentage|marks|class rank|high school|sat\b|act\b|degree result|expected result|classification)\b/i },
    { key: "graduation_month", re: /\b(graduation\s*month|month of graduation|expected month)\b/i },
    { key: "graduation_date", re: /\b(expected\s*date\s*of\s*graduat|graduation\s*date|completion\s*date|end\s*date.*(degree|study|school|university)|passing\s*year|graduat\w*\s*year|class\s*of)\b/i },
    { key: "start_year", re: /\b(start\s*year|enrollment\s*year|date started.*(school|degree))\b/i },
    { key: "current_academic_year", re: /\b(current academic year|year of study|which year are you in|current semester)\b/i },
    { key: "specialisation", re: /\b(speciali[sz]ation|concentration|track|focus area)\b/i },
    { key: "branch", re: /\b(branch|department of study)\b/i },
    { key: "major", re: /\b(major|discipline|field of study|course|stream)\b/i },
    { key: "degree", re: /\b(degree|qualification|education level|highest level of education|diploma)\b/i },
    { key: "university", re: /\b(university\/institution|university|school|college|institution|institute|alma mater)\b/i },
    { key: "currently_enrolled", re: /\b(currently enrolled|pursuing a bachelor|studying full|returning to school)\b/i },
    { key: "programming_languages", re: /\b(programming languages?|languages you know|coding languages)\b/i },
    { key: "technical_skills", re: /\b(technical skills|tech stack|skills summary|technologies|tools and frameworks)\b/i },
    { key: "projects", re: /\b(relevant projects|key projects|academic projects|projects you have built|describe a project)\b/i },
    { key: "certifications", re: /\b(certifications?|licenses?|certificates?)\b/i },
    { key: "internship_experience", re: /\b(internship experience|previous internships?|relevant internships?)\b/i },
    { key: "years_of_experience", re: /\b(years of .*experience|how many years|total experience)\b/i },
    { key: "work_experience", re: /\b(work experience|relevant experience|professional experience)\b/i },
    { key: "employment_history", re: /\b(employment history|work history|past employment|current or previous employer|employer name|current company)\b/i },
  ];

  function classifyField(fieldCtx) {
    if (!fieldCtx) return { canonicalField: "unknown", confidence: 0 };

    const controlType = (fieldCtx.controlType || "").toLowerCase();
    if (controlType === "file") {
      const txt = (fieldCtx.combinedText || "").toLowerCase();
      if (/photo|avatar|image|transcript|marksheet|cover/.test(txt) && !/resume|cv/.test(txt)) {
        return { canonicalField: "non_resume_file", confidence: 0.7 };
      }
      return { canonicalField: "resume", confidence: 0.96 };
    }
    if (controlType === "email" || (fieldCtx.autocomplete || "").toLowerCase() === "email") {
      return { canonicalField: "email", confidence: 0.98 };
    }
    if (controlType === "tel") {
      if (/\b(code|prefix|country)\b/i.test(fieldCtx.questionLabel || "")) {
        return { canonicalField: "country_code", confidence: 0.9 };
      }
      return { canonicalField: "phone", confidence: 0.95 };
    }
    if (controlType === "search") {
      return { canonicalField: "search_ignore", confidence: 0.95 };
    }

    // HTML autocomplete attributes give exact semantic guarantees
    const ac = (fieldCtx.autocomplete || "").toLowerCase();
    if (ac === "given-name") return { canonicalField: "first_name", confidence: 0.98 };
    if (ac === "family-name") return { canonicalField: "last_name", confidence: 0.98 };
    if (ac === "name") return { canonicalField: "full_name", confidence: 0.95 };
    if (ac === "tel") return { canonicalField: "phone", confidence: 0.95 };
    if (ac === "country" || ac === "country-name") return { canonicalField: "country", confidence: 0.95 };
    if (ac === "address-level2") return { canonicalField: "city", confidence: 0.94 };
    if (ac === "address-level1") return { canonicalField: "state", confidence: 0.94 };
    if (ac === "postal-code") return { canonicalField: "postal_code", confidence: 0.94 };

    const primary = `${fieldCtx.labelText || ""} ${fieldCtx.ariaLabel || ""} ${fieldCtx.placeholder || ""}`.trim();
    const fallback = fieldCtx.combinedText || primary;

    for (const rule of FIELD_RULES) {
      if (rule.re.test(primary)) {
        return { canonicalField: rule.key, confidence: 0.92 };
      }
    }
    for (const rule of FIELD_RULES) {
      if (rule.re.test(fallback)) {
        return { canonicalField: rule.key, confidence: 0.8 };
      }
    }
    return { canonicalField: "unknown", confidence: 0 };
  }

  NS.SemanticFieldMapper = {
    FIELD_RULES,
    classifyField,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = NS.SemanticFieldMapper;
  }
})();

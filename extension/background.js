const EXTENSION_JOBS_URL =
  "https://raw.githubusercontent.com/ayush5002466/job-agent/main/data/extension_jobs.json";
const CACHE_TTL_MS = 5 * 60 * 1000;

const DEFAULT_PROFILE = {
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

async function fetchExtensionJobs(force = false) {
  const cached = await chrome.storage.local.get(["jobAgentData", "jobAgentFetchedAt"]);
  const now = Date.now();
  if (!force && cached.jobAgentData && cached.jobAgentFetchedAt && now - cached.jobAgentFetchedAt < CACHE_TTL_MS) {
    return cached.jobAgentData;
  }
  try {
    const resp = await fetch(`${EXTENSION_JOBS_URL}?t=${now}`, { cache: "no-store" });
    if (resp.ok) {
      const data = await resp.json();
      await chrome.storage.local.set({ jobAgentData: data, jobAgentFetchedAt: now });
      return data;
    }
  } catch (_) {
    // Fall back to cached copy if offline or file not yet generated
  }
  return cached.jobAgentData || { counts: {}, jobs: [] };
}

async function getMergedProfile() {
  const stored = await chrome.storage.local.get(["userProfile"]);
  return { ...DEFAULT_PROFILE, ...(stored.userProfile || {}) };
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type === "GET_JOB_DATA") {
    fetchExtensionJobs(Boolean(msg.force))
      .then((data) => sendResponse({ ok: true, data }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg?.type === "GET_PROFILE") {
    getMergedProfile()
      .then((profile) => sendResponse({ ok: true, profile }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg?.type === "SAVE_PROFILE") {
    chrome.storage.local
      .set({ userProfile: msg.profile || {} })
      .then(() => getMergedProfile())
      .then((profile) => sendResponse({ ok: true, profile }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
});

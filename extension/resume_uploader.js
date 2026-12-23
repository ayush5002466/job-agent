(() => {
  "use strict";
  const NS = (globalThis.CareerOS = globalThis.CareerOS || {});

  function sleep(ms) {
    return new Promise((r) => setTimeout(r, ms));
  }

  function parseAcceptedFormats(acceptAttr = "") {
    const raw = String(acceptAttr || "").trim().toLowerCase();
    if (!raw) return ["pdf", "doc", "docx", "txt"];
    const out = [];
    if (raw.includes("pdf")) out.push("pdf");
    if (raw.includes(".docx") || raw.includes("wordprocessingml")) out.push("docx");
    if (/\.doc\b|msword/.test(raw)) out.push("doc");
    if (raw.includes("txt") || raw.includes("text/plain")) out.push("txt");
    return out.length ? out : [raw];
  }

  function buildPlainTextResume(profile) {
    const p = profile || NS.ProfileManager?.EMBEDDED_FALLBACK_PROFILE || {};
    const per = p.personal || {};
    const edu = p.education || {};
    const lnk = p.links || {};
    const skills = (p.skills?.all || []).join(", ");
    const projects = (p.projects || []).map((pr) => `- ${pr.name} (${pr.stack}): ${pr.summary}`).join("\n");
    const certs = (p.certifications || []).map((c) => `- ${c}`).join("\n");
    return [
      `${per.full_name || "Ayush Saraswat"}`,
      `Email: ${per.email || "ayushsaraswat861@gmail.com"} | Phone: ${per.phone || "+919555171241"}`,
      `Location: ${per.city || "Kanpur"}, ${per.state || "Uttar Pradesh"}, ${per.country || "India"}`,
      `LinkedIn: ${lnk.linkedin || "https://www.linkedin.com/in/ayush-saraswat/"}`,
      `GitHub: ${lnk.github || "https://github.com/ayush5002466"} | Portfolio: ${lnk.portfolio || ""}`,
      "",
      "EDUCATION",
      `${edu.degree || "B.Tech"} in ${edu.specialisation || "CSE (AI)"} — ${edu.school_full || "PSIT, AKTU"} (${edu.start_year || "2024"}–${edu.expected_graduation || "2028"})`,
      "",
      "TECHNICAL SKILLS",
      skills,
      "",
      "PROJECTS",
      projects,
      "",
      "CERTIFICATIONS",
      certs,
    ].join("\n");
  }

  async function loadApprovedResumeFile(acceptedFormats, profile) {
    const supportsPdf = acceptedFormats.includes("pdf");
    const supportsTxt = acceptedFormats.includes("txt");

    if (typeof chrome !== "undefined" && chrome.storage?.local) {
      try {
        const st = await chrome.storage.local.get(["customApprovedResumeBase64", "customApprovedResumeName", "customApprovedResumeMime"]);
        if (st.customApprovedResumeBase64 && st.customApprovedResumeName) {
          const ext = st.customApprovedResumeName.split(".").pop().toLowerCase();
          if (acceptedFormats.includes(ext)) {
            const bin = atob(st.customApprovedResumeBase64);
            const bytes = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
            const mime = st.customApprovedResumeMime || (ext === "pdf" ? "application/pdf" : ext === "docx" ? "application/vnd.openxmlformats-officedocument.wordprocessingml.document" : "application/msword");
            const blob = new Blob([bytes], { type: mime });
            return {
              file: new File([blob], st.customApprovedResumeName, { type: mime }),
              format: ext,
            };
          }
        }
      } catch (_) {}
    }

    if (supportsPdf) {
      let blob = null;
      if (typeof chrome !== "undefined" && chrome.runtime?.getURL) {
        try {
          const resp = await fetch(chrome.runtime.getURL("Ayush_Saraswat_resume.pdf"));
          if (resp.ok) blob = await resp.blob();
        } catch (err) {
          console.warn("[CareerOS:Resume] Fetch bundled PDF failed:", err);
        }
      }
      if (blob) {
        return {
          file: new File([blob], profile?.resume?.filename || "Ayush_Saraswat_resume.pdf", { type: "application/pdf" }),
          format: "pdf",
        };
      }
      return { error: "Could not load approved resume PDF binary." };
    }

    if (supportsTxt) {
      const txt = buildPlainTextResume(profile);
      const blob = new Blob([txt], { type: "text/plain" });
      return {
        file: new File([blob], "Ayush_Saraswat_resume.txt", { type: "text/plain" }),
        format: "txt",
      };
    }

    return {
      error: `Employer only accepts ${acceptedFormats.join(", ").toUpperCase()} — approved PDF cannot be uploaded safely.`,
    };
  }

  function inspectUploadContainerOutcome(inputEl, fileName) {
    const container =
      inputEl.closest("[data-automation-id*='upload' i], [class*='upload' i], [class*='dropzone' i], [class*='field' i], fieldset") ||
      inputEl.parentElement;
    const text = (container?.innerText || "").toLowerCase();
    if (/(invalid file|unsupported format|file type not allowed|upload failed|too large|error uploading)/i.test(text)) {
      return { ok: false, reason: "Portal displayed file format/upload validation error." };
    }
    const baseName = fileName.replace(/\.[^.]+$/, "").toLowerCase();
    const hasFileInInput = Boolean(inputEl.files && inputEl.files.length > 0 && inputEl.files[0].name.toLowerCase().includes(baseName));
    const hasNameRendered = text.includes(baseName) || text.includes(".pdf") || text.includes(".txt");
    if (hasFileInInput || hasNameRendered) {
      return { ok: true, hasNameRendered };
    }
    return { ok: false, reason: "File input appears empty after upload attempt." };
  }

  async function uploadResumeToField(inputEl, profile, dropzoneEl = null) {
    if (!inputEl) return { status: "UPLOAD_FAILED", detail: "No file input found." };
    if (inputEl.files && inputEl.files.length > 0) {
      return {
        status: "ALREADY_FILLED",
        fileName: inputEl.files[0].name,
        acceptedFormats: parseAcceptedFormats(inputEl.accept),
        detail: `Already attached: ${inputEl.files[0].name}`,
      };
    }

    const acceptedFormats = parseAcceptedFormats(inputEl.accept);
    const loaded = await loadApprovedResumeFile(acceptedFormats, profile);
    if (loaded.error || !loaded.file) {
      return {
        status: "UPLOAD_FAILED",
        acceptedFormats,
        detail: loaded.error || "Unable to prepare resume file.",
      };
    }

    try {
      const dt = new DataTransfer();
      dt.items.add(loaded.file);
      inputEl.files = dt.files;
      inputEl.dispatchEvent(new Event("input", { bubbles: true }));
      inputEl.dispatchEvent(new Event("change", { bubbles: true }));
      inputEl.dispatchEvent(new Event("blur", { bubbles: true }));

      // Also dispatch DragEvent on dropzone if present (e.g. Workday/Eightfold dropzones)
      const dz =
        dropzoneEl ||
        inputEl.closest("[data-automation-id='file-upload-drop-zone'], [class*='dropzone' i], [class*='drop-zone' i]");
      if (dz && typeof DragEvent !== "undefined") {
        try {
          for (const evName of ["dragenter", "dragover", "drop"]) {
            const ev = new DragEvent(evName, { bubbles: true, cancelable: true, dataTransfer: dt });
            dz.dispatchEvent(ev);
          }
        } catch (_) {}
      }

      await sleep(450);
      const verified = inspectUploadContainerOutcome(inputEl, loaded.file.name);
      if (verified.ok) {
        return {
          status: "FILLED_SUCCESSFULLY",
          fileName: loaded.file.name,
          format: loaded.format,
          acceptedFormats,
          detail: `Verified uploaded: ${loaded.file.name}`,
        };
      }
      return {
        status: "UPLOAD_FAILED",
        fileName: loaded.file.name,
        acceptedFormats,
        detail: verified.reason || "Upload verification failed.",
      };
    } catch (err) {
      return {
        status: "UPLOAD_FAILED",
        acceptedFormats,
        detail: `File attach blocked by page: ${String(err).slice(0, 100)}`,
      };
    }
  }

  NS.ResumeUploader = {
    parseAcceptedFormats,
    buildPlainTextResume,
    uploadResumeToField,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = NS.ResumeUploader;
  }
})();

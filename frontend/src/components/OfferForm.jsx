import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { ease } from "../lib/motion.js";
import { Icon } from "./Icons.jsx";

function validateWebsiteUrl(value) {
  const raw = value.trim();
  if (!raw) return "";
  if (raw.length > 2048) return "Keep the website URL under 2,048 characters.";
  let url;
  try {
    url = new URL(raw);
  } catch {
    return "Enter a valid public HTTP or HTTPS website URL.";
  }
  if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) {
    return "Use a public HTTP or HTTPS URL without embedded login credentials.";
  }
  const hostname = url.hostname.toLowerCase().replace(/^\[|\]$/g, "").replace(/\.$/, "");
  if (
    ["localhost", "local", "internal", "test", "example", "invalid", "onion", "lan", "home"]
      .some((suffix) => hostname === suffix || hostname.endsWith(`.${suffix}`))
  ) {
    return "Enter a public website, not a local or private-network address.";
  }
  const octets = hostname.split(".");
  if (octets.length === 4 && octets.every((part) => /^\d+$/.test(part))) {
    const [a, b, c] = octets.map(Number);
    if (
      octets.some((part) => Number(part) > 255)
      || a === 0 || a === 10 || a === 127 || a >= 224
      || (a === 169 && b === 254)
      || (a === 172 && b >= 16 && b <= 31)
      || (a === 192 && b === 168)
      || (a === 100 && b >= 64 && b <= 127)
      || (a === 192 && b === 0 && c === 2)
      || (a === 198 && (b === 18 || b === 19 || (b === 51 && c === 100)))
      || (a === 203 && b === 0 && c === 113)
    ) {
      return "Enter a public website, not a local or private-network address.";
    }
  }
  return "";
}

function useElapsed(active) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (!active) return undefined;
    setSeconds(0);
    const t0 = Date.now();
    const id = setInterval(() => setSeconds(Math.floor((Date.now() - t0) / 1000)), 500);
    return () => clearInterval(id);
  }, [active]);
  return seconds;
}

export function OfferForm({
  offer, setOffer, sender, setSender, websiteUrl, setWebsiteUrl, budget, setBudget, maxBudget,
  maxUploadBytes = 10 * 1024 * 1024, maxPdfPages = 20, maxExtractedChars = 250_000,
  apiBase = "", onSubmit, onSample, busy, note, noteTone,
}) {
  const [showBudget, setShowBudget] = useState(false);
  const [inputMode, setInputMode] = useState("text");
  const [textDraft, setTextDraft] = useState(offer);
  const [selectedFile, setSelectedFile] = useState(null);
  const [extractionStatus, setExtractionStatus] = useState("idle");
  const [fileError, setFileError] = useState("");
  const [pageCount, setPageCount] = useState(null);
  const [extractionMethod, setExtractionMethod] = useState("");
  const [warnings, setWarnings] = useState([]);
  const [imagePreview, setImagePreview] = useState("");
  const fileInputRef = useRef(null);
  const extractingRef = useRef(false);
  const elapsed = useElapsed(busy);
  const length = offer.trim().length;
  const tooShort = length < 20;
  const tooLong = offer.length > 8000;
  const websiteUrlError = validateWebsiteUrl(websiteUrl);
  const extractionReady = inputMode === "text" || extractionStatus === "success";
  const verifyDisabled = busy || extractionStatus === "loading" || !extractionReady || tooShort || tooLong || Boolean(websiteUrlError);
  const accept = inputMode === "image" ? ".jpg,.jpeg,.png,image/jpeg,image/png" : ".pdf,application/pdf";

  useEffect(() => {
    if (inputMode === "text") setTextDraft(offer);
  }, [inputMode, offer]);

  useEffect(() => {
    if (!selectedFile || inputMode !== "image") {
      setImagePreview("");
      return undefined;
    }
    const url = URL.createObjectURL(selectedFile);
    setImagePreview(url);
    return () => URL.revokeObjectURL(url);
  }, [selectedFile, inputMode]);

  const clearFile = () => {
    setSelectedFile(null);
    setExtractionStatus("idle");
    setFileError("");
    setPageCount(null);
    setExtractionMethod("");
    setWarnings([]);
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  const changeMode = (mode) => {
    if (mode === inputMode || busy || extractionStatus === "loading") return;
    clearFile();
    setInputMode(mode);
    setOffer(mode === "text" ? textDraft : "");
  };

  const handleSample = async (name) => {
    if (busy || extractionStatus === "loading") return;
    clearFile();
    setInputMode("text");
    const sample = await onSample(name);
    if (typeof sample === "string") {
      setOffer(sample);
      setTextDraft(sample);
    }
  };

  const formatBytes = (bytes) => {
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };

  const processFile = async (file) => {
    if (!file || extractingRef.current || busy) return;
    setOffer("");
    setSelectedFile(null);
    setPageCount(null);
    setExtractionMethod("");
    setWarnings([]);
    setFileError("");
    setExtractionStatus("idle");

    const extension = file.name.split(".").pop()?.toLowerCase();
    const supported = inputMode === "image"
      ? ["jpg", "jpeg", "png"].includes(extension)
      : extension === "pdf";
    if (!supported) {
      setFileError(inputMode === "image"
        ? "Choose a JPG, JPEG or PNG image."
        : "Choose a PDF document.");
      return;
    }
    if (file.size > maxUploadBytes) {
      setFileError(`The file is larger than the ${formatBytes(maxUploadBytes)} upload limit.`);
      return;
    }

    setSelectedFile(file);
    setExtractionStatus("loading");
    extractingRef.current = true;
    try {
      const formData = new FormData();
      formData.append("file", file);
      const response = await fetch(`${apiBase}/api/extract`, { method: "POST", body: formData });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok || !payload.success) {
        throw new Error(payload.error || payload.detail || `Extraction failed (${response.status}).`);
      }
      if (typeof payload.text !== "string" || !payload.text.trim()) {
        throw new Error("No readable text was extracted. Try a clearer image or another document.");
      }
      setOffer(payload.text);
      setPageCount(payload.page_count);
      setExtractionMethod(payload.method || "");
      setWarnings(Array.isArray(payload.warnings) ? payload.warnings : []);
      setExtractionStatus("success");
    } catch (error) {
      setExtractionStatus("error");
      setFileError(error instanceof Error ? error.message : "The file could not be processed.");
    } finally {
      extractingRef.current = false;
    }
  };

  const onFileChange = (event) => {
    const file = event.target.files?.[0];
    if (file) processFile(file);
  };

  const onDrop = (event) => {
    event.preventDefault();
    if (busy || extractionStatus === "loading") return;
    if (event.dataTransfer.files.length !== 1) {
      setFileError("Choose exactly one file per verification.");
      return;
    }
    processFile(event.dataTransfer.files[0]);
  };

  return (
    <motion.form
      className="card form-card"
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.6, ease, delay: 0.3 }}
      onSubmit={(e) => {
        e.preventDefault();
        if (!verifyDisabled) onSubmit(inputMode, websiteUrl.trim());
      }}
    >
      <div className="card-head">
        <div>
          <p className="eyebrow">Step 1</p>
          <h2>Verify Job / Internship</h2>
        </div>
        <div className="samples" role="group" aria-label="Load a sample offer">
          <button type="button" className="pill pill-scam" data-sample="scam" onClick={() => handleSample("scam")}>Scam sample</button>
          <button type="button" className="pill pill-legit" data-sample="genuine" onClick={() => handleSample("genuine")}>Genuine sample</button>
        </div>
      </div>

      <div className="input-tabs" role="tablist" aria-label="Opportunity input type">
        {[
          ["text", "Text Input"],
          ["image", "Image Upload"],
          ["pdf", "PDF Upload"],
        ].map(([mode, label]) => (
          <button
            key={mode}
            id={`input-tab-${mode}`}
            type="button"
            role="tab"
            aria-selected={inputMode === mode}
            aria-controls="input-panel"
            className={`input-tab${inputMode === mode ? " is-active" : ""}`}
            disabled={busy || extractionStatus === "loading"}
            onClick={() => changeMode(mode)}
          >
            {label}
          </button>
        ))}
      </div>

      <div id="input-panel" role="tabpanel" aria-labelledby={`input-tab-${inputMode}`}>
        {inputMode === "text" ? (
          <>
            <label className="field">
              <span className="label">Job / Internship Details</span>
              <span className="textarea-wrap">
                <textarea
                  value={offer}
                  onChange={(e) => { setOffer(e.target.value); setTextDraft(e.target.value); }}
                  rows={10}
                  maxLength={8000}
                  placeholder="Paste your job or internship offer here..."
                  disabled={busy}
                />
                <span className="counter">{offer.length.toLocaleString()} / 8,000</span>
              </span>
            </label>
            {length > 0 && tooShort && <p className="hint">Paste the full message, at least a couple of lines.</p>}
          </>
        ) : (
          <section className="upload-section" aria-label={inputMode === "image" ? "Image upload" : "PDF upload"}>
            <input
              ref={fileInputRef}
              className="upload-input"
              type="file"
              accept={accept}
              onChange={onFileChange}
              aria-label={inputMode === "image" ? "Choose a JPG, JPEG or PNG image" : "Choose a PDF document"}
              disabled={busy || extractionStatus === "loading"}
            />
            {!selectedFile ? (
              <div
                className="upload-dropzone"
                onDragOver={(event) => event.preventDefault()}
                onDrop={onDrop}
              >
                <p className="upload-title">{inputMode === "image" ? "Drop an offer image here" : "Drop a PDF offer here"}</p>
                <p className="muted small">
                  {inputMode === "image" ? "JPG, JPEG or PNG" : `PDF · Up to ${maxPdfPages} pages`}
                  {" · "}Maximum {formatBytes(maxUploadBytes)}
                </p>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => { if (fileInputRef.current) fileInputRef.current.value = ""; fileInputRef.current?.click(); }}
                  disabled={busy || extractionStatus === "loading"}
                >
                  Browse file
                </button>
              </div>
            ) : (
              <div className="upload-file">
                {inputMode === "image" && (
                  <img className="upload-preview" src={imagePreview} alt="Selected job or internship offer preview" />
                )}
                <div className="upload-file-info">
                  <b className="upload-filename">{selectedFile.name}</b>
                  <span className="muted small">
                    {formatBytes(selectedFile.size)}
                    {pageCount != null ? ` · ${pageCount} page${pageCount === 1 ? "" : "s"}` : ""}
                    {extractionMethod ? ` · ${extractionMethod} extraction` : ""}
                  </span>
                </div>
                <div className="upload-file-actions">
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => { if (fileInputRef.current) fileInputRef.current.value = ""; fileInputRef.current?.click(); }}
                    disabled={busy || extractionStatus === "loading"}
                  >
                    Replace
                  </button>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={clearFile} disabled={busy || extractionStatus === "loading"}>
                    Remove
                  </button>
                </div>
              </div>
            )}

            {extractionStatus === "loading" && (
              <p className="extract-progress" role="status">
                <span className="spinner" aria-hidden="true" />
                Extracting text from {inputMode === "image" ? "image" : "PDF"}…
              </p>
            )}
            {fileError && <p className="upload-error" role="alert">{fileError}</p>}
            {extractionStatus === "success" && (
              <>
                {warnings.map((warning) => <p className="upload-warning" key={warning}>{warning}</p>)}
                {tooShort && <p className="hint">Review at least 20 characters of offer text before verifying.</p>}
                {offer.length > 8000 && (
                  <p className="hint" role="status">
                    Extracted text is over the 8,000-character verification limit. Review and shorten it before verifying.
                  </p>
                )}
                <label className="field extracted-field">
                  <span className="label">Extracted text (editable)</span>
                  <span className="textarea-wrap">
                    <textarea
                      value={offer}
                      onChange={(e) => setOffer(e.target.value)}
                      rows={10}
                      maxLength={maxExtractedChars}
                      aria-label="Review and edit extracted offer text"
                      disabled={busy}
                    />
                    <span className="counter">{offer.length.toLocaleString()} / 8,000</span>
                  </span>
                </label>
              </>
            )}
          </section>
        )}
      </div>

      <label className="field">
        <span className="label">Recruiter Email (Optional)</span>
        <input type="email" value={sender} onChange={(e) => setSender(e.target.value)} placeholder="hr@company.com" />
        <span className="field-help">Provide the recruiter's email address if available.</span>
      </label>

      <label className="field">
        <span className="label">Job Posting / Application URL (Optional)</span>
        <span className="input-with-icon">
          <Icon name="globe" size={17} />
          <input
            type="url"
            value={websiteUrl}
            onChange={(e) => setWebsiteUrl(e.target.value)}
            placeholder="https://company.com/careers/job-id"
            maxLength={2048}
            aria-invalid={Boolean(websiteUrlError)}
            aria-describedby={websiteUrlError ? "website-url-error" : "website-url-help"}
            disabled={busy}
          />
        </span>
        <span className="field-help" id="website-url-help">
          Enter the official careers page or job listing where you found this opportunity.
        </span>
        {websiteUrlError && <span className="upload-error" id="website-url-error" role="alert">{websiteUrlError}</span>}
      </label>
      <div className="website-notice">
        <p>Provide a recruiter email, website URL or both for stronger verification. If neither is available, the system can still investigate the submitted job details.</p>
        <p className="privacy"><Icon name="rule" size={14} /> Public job URLs may be submitted to Google Safe Browsing for a security check. A clean result cannot guarantee website safety.</p>
        <p className="privacy"><Icon name="alert" size={14} /> Do not submit private application links containing passwords, authentication tokens or personal information.</p>
      </div>

      <button type="button" className="adv-toggle" aria-expanded={showBudget} onClick={() => setShowBudget((v) => !v)}>
        Search budget: <b>{budget}</b> live searches <Icon name="chev" size={14} />
      </button>
      <AnimatePresence initial={false}>
        {showBudget && (
          <motion.div
            className="adv"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.3, ease }}
          >
            <input
              type="range" min={4} max={maxBudget} value={budget}
              onChange={(e) => setBudget(+e.target.value)}
              aria-label="Live searches per investigation"
            />
            <p className="muted small">Each live search uses one SerpApi credit. Repeat checks reuse cached results for free.</p>
          </motion.div>
        )}
      </AnimatePresence>

      <button id="go" className={`btn btn-dark btn-xl${busy || extractionStatus === "loading" ? " is-busy" : ""}`} type="submit" disabled={verifyDisabled}>
        {busy ? (
          <><span className="spinner" aria-hidden="true" /> Investigating… <span className="mono elapsed">{elapsed}s</span></>
        ) : (
          <>Verify Opportunity <Icon name="arrow" /></>
        )}
      </button>

      <AnimatePresence mode="wait">
        {note && (
          <motion.p
            key={note}
            className={`form-note ${noteTone}`}
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            role={noteTone === "error" ? "alert" : undefined}
          >
            {note}
          </motion.p>
        )}
      </AnimatePresence>
      <p className="privacy"><Icon name="rule" size={14} /> Remove phone numbers and ID numbers before you paste.</p>
    </motion.form>
  );
}

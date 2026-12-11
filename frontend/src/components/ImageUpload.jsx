import { useEffect, useRef, useState } from "react";

const IMAGE_ACCEPT = ".jpg,.jpeg,.png,image/jpeg,image/png";
const imageKey = (file) => JSON.stringify([file.name, file.size]);

export function formatBytes(bytes) {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

function ImagePreview({ file }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    const objectUrl = URL.createObjectURL(file);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [file]);
  return url && <img className="upload-preview" src={url} alt="" />;
}

export function ImageUpload({ limits, apiBase, busy, status, setStatus, offer, setOffer }) {
  const [images, setImages] = useState([]);
  const [error, setError] = useState("");
  const addRef = useRef(null);
  const replaceRef = useRef(null);
  const replaceIndex = useRef(null);
  const requestRef = useRef(null);
  const loading = status === "loading";
  const locked = busy || loading || !limits;
  const failed = images.some(({ result }) => result && !result.success);
  const readable = images.some(({ result }) => result?.success);

  useEffect(() => () => requestRef.current?.abort(), []);

  const resetReview = (files) => {
    setImages(files.map((file) => ({ file })));
    setOffer("");
    setStatus("idle");
    setError("");
  };

  const select = (incoming, index = null) => {
    if (locked || requestRef.current || incoming.length === 0) return;
    const files = images.map(({ file }) => file);
    if (index === null) files.push(...incoming);
    else files[index] = incoming[0];

    if (files.some((file) => !/\.(jpe?g|png)$/i.test(file.name))) {
      setError("Choose only JPG, JPEG or PNG images.");
    } else if (files.some((file) => file.size === 0 || file.size > limits.max_file_bytes)) {
      setError(`Choose nonempty images of ${formatBytes(limits.max_file_bytes)} or smaller.`);
    } else if (new Set(files.map(imageKey)).size !== files.length) {
      setError("This selection contains a duplicate image.");
    } else if (files.length > limits.max_files) {
      setError(`Choose up to ${limits.max_files} images.`);
    } else if (files.reduce((total, file) => total + file.size, 0) > limits.max_total_bytes) {
      setError(`Keep the total upload at or below ${formatBytes(limits.max_total_bytes)}.`);
    } else {
      resetReview(files);
    }
  };

  const extract = async (retryFailed = false) => {
    if (locked || requestRef.current) return;
    const pending = images.filter(({ result }) => !retryFailed || (result && !result.success));
    if (!pending.length) return;
    const controller = new AbortController();
    requestRef.current = controller;
    setStatus("loading");
    setError("");
    const form = new FormData();
    pending.forEach(({ file }) => form.append("files", file));
    try {
      const response = await fetch(`${apiBase}/api/extract/images`, {
        method: "POST", body: form, signal: controller.signal,
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok || payload.results?.length !== pending.length) {
        throw new Error(payload.error || "The images could not be processed. Try again shortly.");
      }

      const results = new Map(pending.map(({ file }, index) => [file, payload.results[index]]));
      const updated = images.map((image) => ({
        ...image, result: results.get(image.file) ?? image.result,
      }));
      const combined = updated.flatMap(({ result }, index) => (
        result?.success ? [`Image ${index + 1}:\n${result.text}`] : []
      )).join("\n\n");
      setImages(updated);
      setOffer(combined);
      setStatus(combined && updated.every(({ result }) => result?.success) ? "success" : "partial");
    } catch (err) {
      if (controller.signal.aborted) return;
      setStatus(readable ? "partial" : "error");
      setError(err.message || "The images could not be processed. Try again shortly.");
    } finally {
      if (requestRef.current === controller) requestRef.current = null;
    }
  };

  return (
    <section className="upload-section" aria-label="Image upload">
      <input ref={addRef} className="upload-input" type="file" multiple accept={IMAGE_ACCEPT}
        aria-label="Choose JPG, JPEG or PNG images" disabled={locked}
        onChange={(event) => {
          select(Array.from(event.target.files));
          event.target.value = "";
        }} />
      <input ref={replaceRef} className="upload-input" type="file" accept={IMAGE_ACCEPT}
        aria-label="Replace selected image" disabled={locked}
        onChange={(event) => {
          select(Array.from(event.target.files), replaceIndex.current);
          event.target.value = "";
        }} />
      <div className="upload-dropzone"
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          event.preventDefault();
          select(Array.from(event.dataTransfer.files));
        }}>
        <p className="upload-title">Add screenshots from the same job opportunity</p>
        {limits && (
          <p className="muted small">
            JPG, JPEG or PNG · Up to {limits.max_files} images · {formatBytes(limits.max_file_bytes)} each
            {" · "}{formatBytes(limits.max_total_bytes)} total
          </p>
        )}
        {!limits && <p className="muted small">Image uploads need the server’s upload settings. Reload if they don’t appear.</p>}
        <button type="button" className="btn btn-ghost btn-sm" disabled={locked}
          onClick={() => addRef.current?.click()}>
          {images.length ? "Add More Images" : "Choose Images"}
        </button>
      </div>
      {!!images.length && (
        <>
          <div className="image-upload-actions">
            <b>{images.length} of {limits.max_files} images selected</b>
            <button type="button" className="btn btn-ghost btn-sm" disabled={locked}
              onClick={() => resetReview([])}>Remove All</button>
          </div>
          <ul className="image-upload-list">
            {images.map(({ file, result }, index) => (
              <li className="upload-file" key={imageKey(file)}>
                <ImagePreview file={file} />
                <div className="upload-file-info">
                  <b className="upload-filename">{file.name}</b>
                  <span className="muted small">Image {index + 1} · {formatBytes(file.size)}</span>
                  <span className={result && !result.success ? "image-extraction-error" : "muted small"}>
                    {result ? (result.success ? "Text extracted" : result.error) : "Ready for extraction"}
                  </span>
                </div>
                <div className="upload-file-actions">
                  <button type="button" className="btn btn-ghost btn-sm" disabled={locked}
                    aria-label={`Replace ${file.name}`}
                    onClick={() => { replaceIndex.current = index; replaceRef.current?.click(); }}>Replace</button>
                  <button type="button" className="btn btn-ghost btn-sm" disabled={locked}
                    aria-label={`Remove ${file.name}`}
                    onClick={() => resetReview(images.filter((_, other) => other !== index).map(({ file }) => file))}>
                    Remove
                  </button>
                </div>
              </li>
            ))}
          </ul>
          <div className="image-upload-actions">
            <button type="button" className="btn btn-ghost btn-sm" disabled={locked}
              onClick={() => extract()}>Extract Text from All Images</button>
            {failed && (
              <button type="button" className="btn btn-ghost btn-sm" disabled={locked}
                onClick={() => extract(true)}>Retry Failed Images</button>
            )}
          </div>
        </>
      )}
      {loading && <p className="extract-progress" role="status"><span className="spinner" aria-hidden="true" />
        Extracting text from images…
      </p>}
      {!loading && readable && (
        <p className="hint" role="status">
          Text extracted from {images.filter(({ result }) => result?.success).length} of {images.length} images.
          Review the combined text before verifying. Extracting again rebuilds this text.
        </p>
      )}
      {error && <p className="upload-error" role="alert">{error}</p>}
      {!loading && failed && !readable && (
        <p className="upload-error" role="alert">No readable text was extracted. Retry or replace the images.</p>
      )}
      {!loading && readable && (
        <>
          <label className="field extracted-field">
            <span className="label">Combined extracted text (editable)</span>
            <span className="textarea-wrap">
              <textarea value={offer} onChange={(event) => setOffer(event.target.value)} rows={10} disabled={busy} />
              <span className="counter">{offer.length.toLocaleString()} / 8,000</span>
            </span>
          </label>
          {offer.length > 8000 && (
            <p className="hint" role="status">
              Combined text exceeds 8,000 characters. Review and shorten it before verifying.
            </p>
          )}
          {failed && (
            <label className="image-acknowledgement">
              <input type="checkbox" checked={status === "success"} disabled={busy}
                onChange={(event) => setStatus(event.target.checked ? "success" : "partial")} />
              I reviewed the text and want to verify with incomplete evidence.
            </label>
          )}
        </>
      )}
    </section>
  );
}

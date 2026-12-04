// Streams POST /api/investigate (Server-Sent Events) into one reducer-managed state.
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { STAGE_AGENT, TOOL_ENGINE, callDetail, cleanPreview } from "./format.js";

const initial = {
  runId: 0, status: "idle", stage: 0, rows: [], searches: 0,
  verdict: null, claims: null, verificationId: null, verificationExpiresAt: null,
  stats: null, domain: null, websiteVerification: null, error: null,
  historyId: null, historySaveError: null,
};

const PERSISTED_STATE_KEY = "hireguard.eligible-verification.v1";

function clearPersistedVerification() {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(PERSISTED_STATE_KEY);
  } catch {
    console.warn("Unable to clear the saved verification state.");
  }
}

function restorePersistedVerification() {
  if (typeof window === "undefined") return initial;
  try {
    const raw = window.sessionStorage.getItem(PERSISTED_STATE_KEY);
    if (!raw) return initial;
    const saved = JSON.parse(raw);
    const company = saved.claims?.company_name;
    const role = saved.claims?.claimed_role;
    if (
      saved.verdict?.verdict !== "LIKELY_LEGIT"
      || typeof saved.verificationId !== "string"
      || !saved.verificationId
      || typeof company !== "string"
      || !company.trim()
      || typeof role !== "string"
      || !role.trim()
      || !Number.isFinite(saved.verificationExpiresAt)
      || saved.verificationExpiresAt * 1000 <= Date.now()
    ) {
      clearPersistedVerification();
      return initial;
    }
    return {
      ...initial,
      status: "done",
      stage: 5,
      verdict: saved.verdict,
      claims: saved.claims,
      verificationId: saved.verificationId,
      verificationExpiresAt: saved.verificationExpiresAt,
      stats: saved.stats || null,
      domain: saved.domain || null,
      websiteVerification: saved.websiteVerification || null,
    };
  } catch {
    console.warn("Unable to restore the saved verification state.");
    clearPersistedVerification();
    return initial;
  }
}

let nextRowId = 0;
const addRow = (state, r) => [...state.rows, { id: ++nextRowId, ...r }];

function applyEvent(state, ev) {
  switch (ev.type) {
    case "phase": {
      const m = /^(\d)\/4/.exec(ev.name || "");
      const stage = m ? +m[1] : state.stage;
      return { ...state, stage, rows: addRow(state, { kind: "phase", agent: STAGE_AGENT[stage] || "judge", text: ev.name }) };
    }
    case "tool_call": {
      const engine = TOOL_ENGINE[ev.tool];
      return {
        ...state,
        searches: state.searches + (engine ? 1 : 0),
        rows: addRow(state, { kind: "call", agent: ev.agent, tool: ev.tool, engine, text: callDetail(ev.args || {}) }),
      };
    }
    case "tool_result":
      return { ...state, rows: addRow(state, { kind: "result", text: cleanPreview(ev.preview) }) };
    case "warning":
      return { ...state, rows: addRow(state, { kind: "warn", agent: ev.agent, text: ev.message }) };
    case "website_activity":
      return { ...state, rows: addRow(state, { kind: "website", text: ev.message }) };
    case "website_verification":
      return {
        ...state,
        websiteVerification: ev.data,
        rows: addRow(state, {
          kind: "rule",
          text: `Website check: ${ev.data?.security_status || "unknown"}; listing: ${ev.data?.listing_verification_status || "not checked"}.`,
        }),
      };
    case "error":
      return { ...state, error: ev.message, rows: addRow(state, { kind: "error", agent: "system", text: ev.message }) };
    case "domain":
      return {
        ...state, domain: ev.data,
        rows: addRow(state, { kind: "rule", text: `Email domain: ${ev.data.status} (${ev.data.detail})` }),
      };
    case "verdict":
      return { ...state, verdict: ev.data, rows: addRow(state, { kind: "phase", agent: "judge", text: "Verdict ready" }) };
    case "claims":
      return { ...state, claims: ev.data };
    case "verification_context":
      return {
        ...state,
        verificationId: ev.data?.verification_id || null,
        verificationExpiresAt: ev.data?.expires_at || null,
        claims: {
          ...(state.claims || {}),
          company_name: ev.data?.company_name || state.claims?.company_name || null,
          claimed_role: ev.data?.claimed_role || state.claims?.claimed_role || null,
        },
      };
    case "history_saved":
      return { ...state, historyId: ev.data?.verification_id || null, historySaveError: null };
    case "history_save_failed":
      return { ...state, historySaveError: ev.message || "The completed verification could not be saved to history." };
    case "stats":
      return { ...state, stats: ev.data };
    default:
      return state;
  }
}

function reducer(state, action) {
  switch (action.type) {
    case "start":
      return { ...initial, runId: state.runId + 1, status: "running", stage: 1 };
    case "event":
      return applyEvent(state, action.ev);
    case "finish":
      return state.verdict
        ? { ...state, status: "done", stage: 5 }
        : { ...state, status: "error", stage: 0, error: state.error || "The investigation ended without a verdict." };
    case "fail":
      return {
        ...state, status: "error", stage: 0, error: action.message,
        rows: addRow(state, { kind: "error", agent: "system", text: action.message }),
      };
    default:
      return state;
  }
}

export function useInvestigation() {
  const [state, dispatch] = useReducer(reducer, initial, restorePersistedVerification);
  const [careerContext, setCareerContext] = useState(null);
  const [careerContextError, setCareerContextError] = useState("");
  const busy = useRef(false);
  const contextRestore = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    contextRestore.current = controller;
    const API_BASE = import.meta.env.VITE_API_URL ?? "";
    fetch(`${API_BASE}/api/career/context`, {
      credentials: "include",
      signal: controller.signal,
    })
      .then(async (response) => {
        if (response.status === 401 || response.status === 404) return null;
        if (!response.ok) throw new Error(`Server error ${response.status}`);
        return response.json();
      })
      .then((context) => {
        if (!controller.signal.aborted) setCareerContext(context);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setCareerContextError("Could not restore saved career access. Try refreshing the page.");
        }
      });
    return () => {
      controller.abort();
      if (contextRestore.current === controller) contextRestore.current = null;
    };
  }, []);

  const run = useCallback(async ({ offer, sender, websiteUrl = "", budget, inputType = "text" }) => {
    if (busy.current) return;
    busy.current = true;
    contextRestore.current?.abort();
    contextRestore.current = null;
    setCareerContext(null);
    setCareerContextError("");
    clearPersistedVerification();
    dispatch({ type: "start" });
    try {
      const API_BASE = import.meta.env.VITE_API_URL ?? "";
      const requestId = window.crypto?.randomUUID
        ? window.crypto.randomUUID()
        : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      const resp = await fetch(`${API_BASE}/api/investigate`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          offer,
          sender,
          website_url: websiteUrl,
          budget,
          input_type: inputType,
          request_id: requestId,
        }),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.error || err.detail?.[0]?.msg || `Server error ${resp.status}`);
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        let idx;
        while ((idx = buf.indexOf("\n\n")) >= 0) {
          const chunk = buf.slice(0, idx);
          buf = buf.slice(idx + 2);
          const line = chunk.split("\n").find((l) => l.startsWith("data: "));
          if (line) dispatch({ type: "event", ev: JSON.parse(line.slice(6)) });
        }
      }
      dispatch({ type: "finish" });
    } catch (err) {
      dispatch({ type: "fail", message: err.message });
    } finally {
      busy.current = false;
    }
  }, []);

  useEffect(() => {
    if (
      state.status !== "done"
      || state.verdict?.verdict !== "LIKELY_LEGIT"
      || !state.verificationId
      || !state.verificationExpiresAt
      || !state.claims?.company_name?.trim()
      || !state.claims?.claimed_role?.trim()
    ) return;
    try {
      window.sessionStorage.setItem(PERSISTED_STATE_KEY, JSON.stringify({
        verdict: state.verdict,
        claims: state.claims,
        verificationId: state.verificationId,
        verificationExpiresAt: state.verificationExpiresAt,
        stats: state.stats,
        domain: state.domain,
        websiteVerification: state.websiteVerification,
      }));
    } catch {
      console.warn("Unable to save the eligible verification state for this browser tab.");
    }
  }, [state]);

  return { state, run, careerContext, careerContextError };
}

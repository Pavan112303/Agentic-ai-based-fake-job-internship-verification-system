import { useEffect, useRef, useState } from "react";
import { safeUrl } from "../lib/format.js";

const MAX_QUESTION_LENGTH = 1_000;
const MAX_HISTORY = 8;
const ANSWER_TYPES = {
  evidence_based: "Evidence-based",
  model_knowledge: "AI knowledge · verify",
  general_guidance: "General guidance",
  insufficient_evidence: "Insufficient evidence",
};

export function CareerAssistance({
  status = "idle",
  verdict,
  claims,
  verificationId,
  careerContext,
  restoreError = "",
  apiBase = "",
}) {
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const requestRef = useRef(null);
  const endRef = useRef(null);
  const favourable = status === "done" && verdict?.verdict === "LIKELY_LEGIT";
  const recoveredEligible = careerContext?.verdict === "LIKELY_LEGIT"
    && typeof careerContext.verification_id === "string"
    && typeof careerContext.company_name === "string"
    && Boolean(careerContext.company_name.trim())
    && typeof careerContext.claimed_role === "string"
    && Boolean(careerContext.claimed_role.trim())
    && Number.isFinite(careerContext.expires_at)
    && careerContext.expires_at * 1000 > Date.now();
  const activeVerificationId = recoveredEligible ? careerContext.verification_id : verificationId;
  const companyName = recoveredEligible
    ? careerContext.company_name
    : typeof claims?.company_name === "string" ? claims.company_name.trim() : "";
  const jobRole = recoveredEligible
    ? careerContext.claimed_role
    : typeof claims?.claimed_role === "string" ? claims.claimed_role.trim() : "";
  const hasVerifiedContext = Boolean(
    activeVerificationId
    && companyName?.trim()
    && jobRole?.trim()
    && (favourable || recoveredEligible),
  );

  const chatVerificationId = hasVerifiedContext ? activeVerificationId : null;

  useEffect(() => {
    requestRef.current?.abort();
    requestRef.current = null;
    setMessages([]);
    setLoading(false);
    setError("");
    return () => requestRef.current?.abort();
  }, [chatVerificationId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, loading]);

  const sendQuestion = async (event) => {
    event.preventDefault();
    const text = question.trim();
    if (!text || loading || requestRef.current) return;

    const history = messages
      .slice(-MAX_HISTORY)
      .map(({ role, content }) => ({ role, content }));
    setMessages((current) => [
      ...current,
      { id: `user-${Date.now()}`, role: "user", content: text },
    ]);
    setQuestion("");
    setError("");
    setLoading(true);

    const controller = new AbortController();
    requestRef.current?.abort();
    requestRef.current = controller;
    try {
      const response = await fetch(`${apiBase}/api/career/chat`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ verification_id: chatVerificationId, question: text, history }),
        signal: controller.signal,
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.error || "The career assistant is temporarily unavailable. Please try again.");
      }
      if (typeof data.answer !== "string" || !data.answer.trim()) {
        throw new Error("The career assistant returned an invalid answer. Please try again.");
      }
      if (!controller.signal.aborted) {
        setMessages((current) => [
          ...current,
          {
            id: `assistant-${Date.now()}`,
            role: "assistant",
            content: data.answer,
            answerType: data.answer_type,
            sources: Array.isArray(data.sources) ? data.sources : [],
            warnings: Array.isArray(data.warnings) ? data.warnings : [],
          },
        ]);
      }
    } catch (requestError) {
      if (!controller.signal.aborted) {
        setError(requestError.message || "The career assistant is temporarily unavailable. Please try again.");
        setQuestion(text);
      }
    } finally {
      if (!controller.signal.aborted) {
        requestRef.current = null;
        setLoading(false);
      }
    }
  };

  const availabilityMessage = !hasVerifiedContext
    ? "Ask general career questions at any time. Verified company and role details are available after an eligible result."
    : restoreError;

  return (
    <section id="career" className="wrap career-section" aria-labelledby="career-title">
      <div className="section-heading">
        <p className="eyebrow">Career Assistance</p>
        <h2 id="career-title">Ask the AI Career Assistant</h2>
        {availabilityMessage && <p>{availabilityMessage}</p>}
        {hasVerifiedContext && (
          <p className="career-qualified">
            <b>{companyName}</b> · {jobRole}. Answers are guidance, not a guarantee of authenticity;
            verify important details through official channels.
          </p>
        )}
      </div>

      <div className="career-chat-panel">
        <div className="career-chat-context">
          <b>{hasVerifiedContext ? `${companyName} · ${jobRole}` : "General career support"}</b>
          <span>{hasVerifiedContext
            ? "Ask about the result, company, role, or next steps."
            : "Ask about applications, interview preparation, or how to check an offer safely."}</span>
        </div>

        <div className="career-chat-window" role="log" aria-live="polite" aria-relevant="additions text">
          {messages.map((message) => (
            <article className={`career-chat-message is-${message.role}`} key={message.id}>
              <div className="career-chat-message-heading">
                <b>{message.role === "user" ? "You" : "HireGuard AI"}</b>
                {message.answerType && (
                  <span className="career-chat-answer-type">
                    {ANSWER_TYPES[message.answerType] || "AI response"}
                  </span>
                )}
              </div>
              <p className="career-chat-message-text">{message.content}</p>
              {message.warnings?.map((warning, index) => (
                <p className="career-chat-warning" key={`${warning}-${index}`}>{warning}</p>
              ))}
              <ChatSources sources={message.sources || []} />
            </article>
          ))}
          {loading && <p className="career-chat-loading" role="status">Thinking…</p>}
          <div ref={endRef} />
        </div>

        {error && <p className="career-chat-error" role="alert">{error}</p>}
        <form className="career-chat-form" onSubmit={sendQuestion}>
          <label className="sr-only" htmlFor="career-question">Your question</label>
          <textarea
            id="career-question"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }}
            placeholder={hasVerifiedContext
              ? "Ask a question about this company or role…"
              : "Ask a career question…"}
            maxLength={MAX_QUESTION_LENGTH}
            rows={2}
            disabled={loading}
          />
          <div className="career-chat-form-footer">
            <span>
              {question.length}/{MAX_QUESTION_LENGTH} · Press Enter to send, Shift+Enter for a new line
            </span>
            <button className="btn btn-dark" type="submit" disabled={loading || !question.trim()}>
              {loading ? "Sending…" : "Send question"}
            </button>
          </div>
        </form>
      </div>
    </section>
  );
}

function ChatSources({ sources }) {
  if (!sources.length) return null;
  return (
    <ul className="career-chat-sources" aria-label="Sources">
      {sources.map((source) => {
        const href = safeUrl(source.url);
        if (!href) return null;
        return (
          <li key={source.id}>
            <a href={href} target="_blank" rel="noopener noreferrer">
              {source.title}
              {source.published_date ? ` · ${source.published_date}` : ""}
              {source.reliability ? ` · ${source.reliability.replace(/_/g, " ")}` : ""}
            </a>
          </li>
        );
      })}
    </ul>
  );
}

export function About() {
  return (
    <section id="about" className="about-section">
      <div className="wrap about-grid">
        <div>
          <p className="eyebrow">About HireGuard AI</p>
          <h2>Evidence before action.</h2>
        </div>
        <div className="about-copy">
          <p>
            Agentic AI Based Fake Job &amp; Internship Verification System is an intelligent job
            verification platform designed to protect students and freshers from fraudulent recruitment
            opportunities.
          </p>
          <p>
            The Claim Extractor, Investigator, Skeptic and Judge work together to extract claims,
            investigate companies and recruiters, weigh evidence and produce a risk-based assessment.
          </p>
          <p>
            After an eligible verification, users can ask follow-up questions about the verified company,
            role, evidence, and career preparation.
          </p>
          <p>
            Completed investigations can be revisited in this browser session and downloaded as PDF reports.
            Saved reports are historical snapshots; confirm current recruitment details through official channels.
          </p>
          <p>
            History is private to the browser session that created it; clearing its session cookie can make
            those saved records inaccessible.
          </p>
          <p className="stack"><b>Technology stack:</b> React.js · Python · FastAPI · LangChain · Gemini / Groq · SerpApi</p>
        </div>
      </div>
    </section>
  );
}

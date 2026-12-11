import { AnimatePresence, MotionConfig, motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { NextSteps, VerifyEmail } from "./components/Actions.jsx";
import { Footer, TopBar } from "./components/Brand.jsx";
import { About, CareerAssistance } from "./components/CareerAssistance.jsx";
import { EvidenceLedger, Flags } from "./components/Evidence.jsx";
import { VerificationHistory } from "./components/History.jsx";
import { Hero } from "./components/Hero.jsx";
import { InvestigationPanel } from "./components/Investigation.jsx";
import { OfferForm } from "./components/OfferForm.jsx";
import { SerpPanel } from "./components/SerpPanel.jsx";
import { Metrics, VerdictReveal } from "./components/Verdict.jsx";
import { WebsiteVerification } from "./components/WebsiteVerification.jsx";
import { useInvestigation } from "./lib/useInvestigation.js";
import { Icon } from "./components/Icons.jsx";
import { AGENTS } from "./lib/format.js";
import { usePageRoute } from "./lib/usePageRoute.js";

export default function App() {
  const [config, setConfig] = useState({
    max_budget: 16, ready: true, public: false,
    max_upload_bytes: 10 * 1024 * 1024, max_pdf_pages: 20, max_extracted_chars: 250_000,
  });
  const [configLoading, setConfigLoading] = useState(true);
  const [textDraft, setTextDraft] = useState("");
  const [sender, setSender] = useState("");
  const [websiteUrl, setWebsiteUrl] = useState("");
  const [budget, setBudget] = useState(12);
  const { page, anchor, navigate } = usePageRoute();
  const { state, run, careerContext, careerContextError } = useInvestigation();
  const panelRef = useRef(null);
  const resultsRef = useRef(null);
  const scrolledRun = useRef(null);

  const API_BASE = import.meta.env.VITE_API_URL ?? "";

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${API_BASE}/api/config`, { credentials: "include", signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("Configuration is unavailable.");
        return response.json();
      })
      .then((cfg) => {
        if (controller.signal.aborted) return;
        setConfig(cfg);
        setBudget((b) => Math.min(b, cfg.max_budget));
      })
      .catch(() => {})
      .finally(() => { if (!controller.signal.aborted) setConfigLoading(false); });
    return () => controller.abort();
  }, [API_BASE]);

  useEffect(() => {
    if (state.status !== "done" || page !== "verify" || anchor || scrolledRun.current === state.runId) {
      return undefined;
    }
    const id = setTimeout(() => {
      resultsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      scrolledRun.current = state.runId;
    }, 200);
    return () => clearTimeout(id);
  }, [state.status, state.runId, page, anchor]);

  const loadSample = async (name, signal) => {
    try {
      const response = await fetch(`${API_BASE}/api/samples/${name}`, { signal });
      if (response.ok) return (await response.json()).text;
    } catch {
      /* samples are optional */
    }
    return null;
  };

  const investigate = (inputType, submittedWebsiteUrl, offer) => {
    panelRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    run({ offer: offer.trim(), sender: sender.trim(), websiteUrl: submittedWebsiteUrl, budget, inputType });
  };

  let note = "";
  let noteTone = "info";
  if (state.status === "error") {
    note = state.error;
    noteTone = "error";
  } else if (!config.ready) {
    note = "This server is missing its API keys, so investigations can't run.";
    noteTone = "error";
  } else if (config.public) {
    note = `Public demo: ${config.daily_limit} investigations per day.`;
  }

  const { verdict, stats, domain, websiteVerification } = state;
  return (
    <MotionConfig reducedMotion="user">
      <TopBar page={page} navigate={navigate} />
      {page === "history" ? (
        configLoading
          ? <main className="wrap history-page"><p role="status">Loading verification history…</p></main>
          : <VerificationHistory apiBase={API_BASE} latestVerificationId={state.historyId}
              onBack={() => navigate("/verify")} />
      ) : page === "home" ? (
        <main>
          <Hero onCheck={() => navigate("/verify")} onTrySample={() => navigate("/#how")} />
          <section id="how" className="wrap landing-how" aria-labelledby="how-heading">
            <div className="section-heading">
              <h2 id="how-heading">How It Works</h2>
              <p>Submit text, screenshots or a PDF to receive an evidence ledger, risk assessment and next steps.</p>
            </div>
            <ol className="landing-agents">
              {AGENTS.map((agent) => (
                <li className={`card a-${agent.key}`} key={agent.key}>
                  <span className="gem">{agent.gem}</span>
                  <h3>{agent.name}</h3>
                  <p>{agent.blurb}</p>
                </li>
              ))}
            </ol>
            <p className="muted">Check a public job URL, revisit saved verifications and download PDF reports.
              Ask the AI Career Assistant general questions anytime, or get company and role guidance after an eligible result.</p>
          </section>
          <About />
        </main>
      ) : (
        <main className="verification-page">
          <section id="check" className="wrap workbench">
            <OfferForm
              textDraft={textDraft} setTextDraft={setTextDraft}
              sender={sender} setSender={setSender}
              websiteUrl={websiteUrl} setWebsiteUrl={setWebsiteUrl}
              budget={budget} setBudget={setBudget} maxBudget={config.max_budget}
              imageLimits={config.image_limits}
              maxUploadBytes={config.max_upload_bytes}
              maxPdfPages={config.max_pdf_pages}
              maxExtractedChars={config.max_extracted_chars}
              apiBase={API_BASE}
              onSubmit={investigate} onSample={loadSample}
              busy={state.status === "running"} initializing={configLoading} note={note} noteTone={noteTone}
            />
            <InvestigationPanel state={state} ref={panelRef} />
          </section>

          <AnimatePresence mode="wait">
            {state.status === "done" && verdict && (
              <motion.section
                key={state.runId}
                ref={resultsRef}
                className="wrap results"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                aria-label="Investigation results"
              >
                {state.historySaveError && (
                  <p className="history-save-warning" role="alert">{state.historySaveError}</p>
                )}
                {state.historyId && (
                  <a
                    className="btn btn-dark report-download"
                    href={`${API_BASE}/api/history/${encodeURIComponent(state.historyId)}/download`}
                  >
                    <Icon name="download" /> Download Report (PDF)
                  </a>
                )}
                <VerdictReveal verdict={verdict} />
                <WebsiteVerification data={websiteVerification} />
                <Metrics verdict={verdict} stats={stats} domain={domain} />
                <EvidenceLedger checks={verdict.claim_checks || []} />
                <Flags red={verdict.red_flags} green={verdict.green_flags} />
                <div className="two-col">
                  <VerifyEmail verdict={verdict} />
                  <NextSteps verdict={verdict} />
                </div>
                <SerpPanel log={stats?.search_log || []} />
              </motion.section>
            )}
          </AnimatePresence>
          <CareerAssistance
            status={state.status}
            verdict={verdict}
            claims={state.claims}
            verificationId={state.verificationId}
            careerContext={careerContext}
            restoreError={careerContextError}
            apiBase={API_BASE}
          />
        </main>
      )}
      <Footer navigate={navigate} />
    </MotionConfig>
  );
}

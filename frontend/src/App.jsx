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

export default function App() {
  const [config, setConfig] = useState({
    max_budget: 16, ready: true, public: false,
    max_upload_bytes: 10 * 1024 * 1024, max_pdf_pages: 20, max_extracted_chars: 250_000,
  });
  const [offer, setOffer] = useState("");
  const [sender, setSender] = useState("");
  const [websiteUrl, setWebsiteUrl] = useState("");
  const [budget, setBudget] = useState(12);
  const [page, setPage] = useState("home");
  const { state, run, careerContext, careerContextError } = useInvestigation();
  const checkRef = useRef(null);
  const panelRef = useRef(null);
  const resultsRef = useRef(null);
  const careerRef = useRef(null);

  const API_BASE = import.meta.env.VITE_API_URL ?? "";

  useEffect(() => {
    fetch(`${API_BASE}/api/config`, { credentials: "include" })
      .then((r) => r.json())
      .then((cfg) => {
        setConfig(cfg);
        setBudget((b) => Math.min(b, cfg.max_budget));
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (state.status !== "done" || page !== "home") return undefined;
    const id = setTimeout(() => resultsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 200);
    return () => clearTimeout(id);
  }, [state.status, state.runId, page]);

  const loadSample = async (name) => {
    try {
      const r = await fetch(`${API_BASE}/api/samples/${name}`);
      if (r.ok) {
        const text = (await r.json()).text;
        setOffer(text);
        return text;
      }
    } catch {
      /* samples are optional */
    }
    return null;
  };
  const goToCheck = () => checkRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  const goToHow = () => panelRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  const investigate = (inputType, submittedWebsiteUrl) => {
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
      <TopBar page={page} onPageChange={setPage} />
      {page === "history" ? (
        <VerificationHistory apiBase={API_BASE} onBack={() => setPage("home")} />
      ) : (
        <main>
          <Hero onCheck={goToCheck} onTrySample={goToHow} />

          <section id="check" ref={checkRef} className="wrap workbench">
            <OfferForm
              offer={offer} setOffer={setOffer}
              sender={sender} setSender={setSender}
              websiteUrl={websiteUrl} setWebsiteUrl={setWebsiteUrl}
              budget={budget} setBudget={setBudget} maxBudget={config.max_budget}
              maxUploadBytes={config.max_upload_bytes}
              maxPdfPages={config.max_pdf_pages}
              maxExtractedChars={config.max_extracted_chars}
              apiBase={API_BASE}
              onSubmit={investigate} onSample={loadSample}
              busy={state.status === "running"} note={note} noteTone={noteTone}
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
          <div ref={careerRef}>
            <CareerAssistance
              status={state.status}
              verdict={verdict}
              claims={state.claims}
              verificationId={state.verificationId}
              careerContext={careerContext}
              restoreError={careerContextError}
              runId={state.runId}
              apiBase={API_BASE}
            />
          </div>
          <About />
        </main>
      )}
      <Footer onPageChange={setPage} />
    </MotionConfig>
  );
}

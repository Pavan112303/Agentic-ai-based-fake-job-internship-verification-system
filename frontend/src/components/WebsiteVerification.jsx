import { safeUrl } from "../lib/format.js";
import { Icon } from "./Icons.jsx";

const SECURITY_COPY = {
  NO_KNOWN_THREAT: "Google Safe Browsing reported no known threats at the time of this check. This does not guarantee website safety or authenticity.",
  THREAT_DETECTED: "Google Safe Browsing reported a potential security threat for this website. This warning alone does not establish that the recruitment offer is fraudulent.",
  CHECK_UNAVAILABLE: "The website security check could not be completed. This is not a clean result.",
  CHECK_SKIPPED_PRIVACY: "The check was skipped to protect private information in the URL.",
  INVALID_URL: "The supplied value was not a valid public HTTP or HTTPS URL, so external checks were skipped.",
  NOT_PROVIDED: "No website URL was provided.",
};

const AFFILIATION_COPY = {
  OFFICIAL_DOMAIN_MATCH: "The registrable domain matches an official company domain found in sourced search results. This does not prove that the specific listing or offer is genuine.",
  AUTHORISED_RECRUITMENT_PLATFORM: "An official company source was found linking to this recruitment platform. This does not by itself verify the specific listing.",
  THIRD_PARTY_PLATFORM_UNVERIFIED: "This appears to be a known recruitment platform, but an official company link to it was not verified.",
  LOOKALIKE_DOMAIN_SUSPECTED: "The registrable domain resembles an official company domain. Similarity is an indicator only and does not prove impersonation.",
  DOMAIN_MISMATCH: "The registrable domain does not match the identified company domains. A mismatch alone does not prove fraud.",
  AFFILIATION_UNCONFIRMED: "Website affiliation could not be confirmed from the available sourced evidence.",
};

const LISTING_COPY = {
  CONFIRMED: "A matching public listing was found in the available search evidence.",
  NOT_FOUND: "No matching public Google Jobs listing was found. Absence of a listing is not evidence of fraud.",
  INCONCLUSIVE: "Available search evidence did not confirm or rule out this specific listing.",
  NOT_CHECKED: "This specific listing was not independently confirmed.",
};

function TextList({ title, items }) {
  if (!Array.isArray(items) || items.length === 0) return null;
  return (
    <div className="website-list">
      <b>{title}</b>
      <ul>{items.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul>
    </div>
  );
}

export function WebsiteVerification({ data, historical = false }) {
  if (!data || data.security_status === "NOT_PROVIDED") return null;
  const threat = data.security_status === "THREAT_DETECTED";
  const securityCopy = SECURITY_COPY[data.security_status] || "Website security status is unavailable.";
  const sources = Array.isArray(data.source_references) ? data.source_references : [];

  return (
    <section className={`card website-result${threat ? " is-threat" : ""}`} aria-label="Website verification">
      <div className="website-result-heading">
        <div>
          <p className="eyebrow">Optional website check</p>
          <h2>Website security and affiliation</h2>
        </div>
        {data.security_provider && (
          <span className="website-provider"><Icon name="google" size={14} /> Google Safe Browsing</span>
        )}
      </div>
      {historical && (
        <p className="website-history-note">
          Saved result from the original investigation. Viewing history does not run another website check.
        </p>
      )}
      <p className="website-status-copy">{securityCopy}</p>
      {threat && <p className="website-google-attribution">{data.warning_attribution || "Advisory provided by Google."}</p>}
      {data.submitted_domain && (
        <p className="website-domain"><b>Submitted domain:</b> {data.submitted_domain}</p>
      )}
      {data.threat_types?.length > 0 && (
        <p className="website-domain"><b>Threat categories:</b> {data.threat_types.join(", ")}</p>
      )}
      {Number.isFinite(data.safe_browsing_api_requests) && (
        <p className="website-domain"><b>Google Safe Browsing API requests:</b> {data.safe_browsing_api_requests}</p>
      )}
      {data.affiliation_status && data.affiliation_status !== "NOT_PROVIDED" && (
        <div className="website-subsection">
          <h3>Company affiliation</h3>
          <p>{AFFILIATION_COPY[data.affiliation_status] || AFFILIATION_COPY.AFFILIATION_UNCONFIRMED}</p>
          {data.official_domains?.length > 0 && (
            <p className="website-domain"><b>Official domains found:</b> {data.official_domains.join(", ")}</p>
          )}
        </div>
      )}
      {data.listing_verification_status && data.listing_verification_status !== "NOT_CHECKED" && (
        <div className="website-subsection">
          <h3>Job listing search</h3>
          <p>{LISTING_COPY[data.listing_verification_status] || LISTING_COPY.INCONCLUSIVE}</p>
          {data.listing_evidence && <p>{data.listing_evidence}</p>}
        </div>
      )}
      <TextList title="Supporting evidence" items={data.supporting_evidence} />
      <TextList title="Conflicting evidence" items={data.contradictory_evidence} />
      <TextList title="Lookalike indicators" items={data.lookalike_indicators} />
      <TextList title="Limitations" items={data.limitations} />
      {sources.length > 0 && (
        <div className="website-list">
          <b>Sourced references</b>
          <ul>{sources.map((source) => {
            const href = safeUrl(source);
            return (
              <li key={source}>
                {href ? <a href={href} target="_blank" rel="noopener noreferrer">{source}</a> : source}
              </li>
            );
          })}</ul>
        </div>
      )}
      {data.checked_at && (
        <p className="website-checked-at">Checked {new Date(data.checked_at).toLocaleString()}</p>
      )}
    </section>
  );
}

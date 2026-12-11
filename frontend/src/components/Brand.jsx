import { motion } from "framer-motion";
import { Icon } from "./Icons.jsx";

export function HireGuardMark({ size = 30, draw = true }) {
  return (
    <svg className="mark" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect x="2" y="5" width="28" height="22" rx="6" className="mark-stone" />
      <motion.path
        d="M8 20 C 12 12, 18 22, 24 11"
        className="mark-streak"
        initial={draw ? { pathLength: 0 } : false}
        animate={{ pathLength: 1 }}
        transition={{ duration: 1.1, ease: [0.65, 0, 0.35, 1], delay: 0.2 }}
      />
    </svg>
  );
}

function RouteLink({ href, navigate, children, ...props }) {
  return (
    <a href={href} {...props} onClick={(event) => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey
        || event.shiftKey || event.altKey) return;
      event.preventDefault();
      navigate(href);
    }}>
      {children}
    </a>
  );
}

export function TopBar({ page, navigate }) {
  return (
    <header className="topbar">
      <div className="wrap topbar-inner">
        <RouteLink className="brand" href="/" navigate={navigate} aria-label="HireGuard AI home">
          <HireGuardMark />
          <span className="brand-name">HireGuard <em>AI</em></span>
        </RouteLink>
        <nav className="topnav" aria-label="Main">
          <RouteLink href="/" navigate={navigate} aria-current={page === "home" ? "page" : undefined}>Home</RouteLink>
          <RouteLink href="/#how" navigate={navigate}>How It Works</RouteLink>
          <RouteLink href="/verify" navigate={navigate} aria-current={page === "verify" ? "page" : undefined}>Verify Job</RouteLink>
          <RouteLink href="/verify#career" navigate={navigate}>Career Assistance</RouteLink>
          <RouteLink href="/#about" navigate={navigate}>About</RouteLink>
          <RouteLink href="/history" navigate={navigate} aria-current={page === "history" ? "page" : undefined}>
            <Icon name="history" size={15} /> History
          </RouteLink>
        </nav>
      </div>
    </header>
  );
}

export function Footer({ navigate }) {
  return (
    <footer className="footer">
      <div className="wrap footer-grid">
        <div className="footer-inner">
          <div className="footer-brand"><HireGuardMark size={22} draw={false} /> HireGuard AI</div>
          <strong>Agentic AI Based Fake Job &amp; Internship Verification System</strong>
          <p>Verify Opportunities. Protect Your Career.</p>
          <p className="muted">Four-agent analysis with evidence from available search sources.</p>
        </div>
        <div className="footer-links">
          <b>Explore</b>
          <RouteLink href="/verify" navigate={navigate}>Verification</RouteLink>
          <RouteLink href="/history" navigate={navigate}>Verification History</RouteLink>
        </div>
        <div className="footer-inner footer-safety">
          <b>Stay safe</b>
          <p>Automated findings are guidance, not a guarantee. Confirm important details through official company channels.</p>
          <p>If you've already paid, report it at{" "}
            <a href="https://cybercrime.gov.in" target="_blank" rel="noopener noreferrer">cybercrime.gov.in</a>
            {" "}or call <b>1930</b>.
          </p>
          <p className="muted">Optional public website checks use Google Safe Browsing. A clean result is not a guarantee.</p>
          <p className="muted">Search powered by SerpApi · © {new Date().getFullYear()} HireGuard AI</p>
        </div>
      </div>
    </footer>
  );
}

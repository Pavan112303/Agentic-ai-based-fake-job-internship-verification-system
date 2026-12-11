# Agentic AI Based Fake Job & Internship Verification System

**Application name:** HireGuard AI  
**Tagline:** Verify Opportunities. Protect Your Career.

HireGuard AI is an Agentic AI-based platform designed to help students, fresh graduates and job seekers assess the credibility of job offers and internship opportunities. It uses a multi-agent investigation workflow, live web search, deterministic scam indicators and evidence-based reporting to identify warning signs and provide a reasoned assessment.

> **Project status:** The multi-agent verification workflow and a context-aware Career Assistant are implemented. Chat answers depend on the configured career-specific LLM, optional search credentials and available source evidence.

---

## Table of Contents

1. [Problem Statement](#1-problem-statement)
2. [Project Objectives](#2-project-objectives)
3. [Key Features](#3-key-features)
   - [3.8 Multiple Input Handling](#38-multiple-input-handling)
4. [How the System Works](#4-how-the-system-works)
5. [Multi-Agent Architecture](#5-multi-agent-architecture)
6. [Technology Stack](#6-technology-stack)
7. [System Architecture](#7-system-architecture)
8. [Project Structure](#8-project-structure)
9. [Prerequisites](#9-prerequisites)
10. [Installation and Setup](#10-installation-and-setup)
11. [Environment Configuration](#11-environment-configuration)
12. [Running the Application](#12-running-the-application)
13. [Using the Application](#13-using-the-application)
14. [API Endpoints](#14-api-endpoints)
15. [Risk Assessment and Guardrails](#15-risk-assessment-and-guardrails)
16. [Search Caching and Budget](#16-search-caching-and-budget)
17. [Sample Test Cases](#17-sample-test-cases)
18. [Career Assistant Chat](#18-career-assistant-chat)
19. [Security and Responsible Use](#19-security-and-responsible-use)
20. [Current Limitations](#20-current-limitations)
21. [Future Enhancements](#21-future-enhancements)
22. [Troubleshooting](#22-troubleshooting)
23. [Acknowledgement](#23-acknowledgement)
24. [Render and Vercel Deployment](#render-and-vercel-deployment)

---

## 1. Problem Statement

Students and fresh graduates regularly search for internships, fresher jobs and entry-level opportunities through job portals, email, messaging applications and social media. Fraudulent recruiters may impersonate established companies, advertise unrealistic salaries or stipends, request registration or training fees, collect personal information, or pressure candidates to respond quickly.

A message can look professional and still be fraudulent. Conversely, a genuine opportunity from a small or newly established company may have limited information available online. A simple text classifier or an LLM opinion is therefore not enough to establish whether an opportunity is trustworthy.

The system addresses this problem by extracting claims from a job offer and checking those claims against available live search evidence. Multiple AI agents investigate and challenge the evidence before a final structured assessment is produced.

## 2. Project Objectives

- Help students and job seekers assess suspicious job and internship offers before responding or making payments.
- Extract important information such as company name, job role, recruiter details, sender email, website, location, salary or stipend and requested payments.
- Investigate company and recruitment claims using live search results.
- Identify warning signs such as payment requests, urgency tactics, unofficial email domains and movement to messaging groups.
- Compare the sender's email domain with the company's official website domain identified during the investigation.
- Provide a transparent risk score, verdict, evidence ledger, red flags and positive indicators.
- Suggest practical next steps, including contacting the company through an official channel.

## 3. Key Features

### 3.1 Job and internship offer submission

Users can submit the text of a job or internship offer and optionally provide the sender's email address. The frontend also provides sample genuine and scam messages for testing.

### 3.2 Multi-agent investigation

Four agents perform different responsibilities: claim extraction, investigation, skeptical evidence review and final judgement.

### 3.3 Live web research

The investigation can use SerpApi search integrations to gather information from Google Search, Google News, Google Maps, YouTube and Google Jobs.

### 3.4 Deterministic scam-indicator checks

In addition to LLM reasoning, the backend scans offer text for known indicators such as payment requests, UPI references, urgency, limited seats, vague compensation and WhatsApp or Telegram recruitment groups.

### 3.5 Evidence-based verdict

The system returns one of four verdicts:

- `LIKELY_SCAM`
- `SUSPICIOUS`
- `NOT_ENOUGH_EVIDENCE`
- `LIKELY_LEGIT`

The report includes a 0–100 risk score, claim-by-claim evidence, red flags, green flags, official website or contact information when found, a suggested verification email and recommended next steps.

### 3.6 Live investigation progress

The FastAPI backend streams investigation events using Server-Sent Events (SSE), allowing the frontend to display agent activity and search progress while the investigation is running.

### 3.7 Search cache and usage budget

Search results are cached locally and each investigation has a configurable maximum number of live searches. Repeated searches can use cached results instead of consuming additional SerpApi searches.

### 3.8 Multiple Input Handling

Step 1 on `/verify` accepts pasted text, up to five screenshots from the same opportunity, or one PDF. The backend extracts text and returns it for review. The reviewed text is sent once to the existing verification endpoint.

- Images: up to five JPG, JPEG or PNG files per batch, 5 MiB each and 15 MiB total.
- PDFs: one PDF per request; 10 MB and 20 pages maximum by default.
- Digitally generated PDF pages use PyMuPDF text extraction. Scanned pages and uploaded images use local Tesseract OCR.
- Extracted text is shown in an editable preview. Text above the existing 8,000-character verification limit is not truncated; users must review and shorten it.
- Uploaded files use request-scoped buffers and temporary files that are closed after extraction. Embedded PDF scripts and attachments are not executed or extracted.
- Image OCR and scanned-PDF OCR require the separate Tesseract executable. If it is unavailable, image/scanned-page extraction reports temporary unavailability; text and digitally generated PDF verification remain available.

### 3.9 Career Assistance

General career chat is available before, during and after verification, including failed checks and every verdict. A completed `LIKELY_LEGIT` result with a company and role adds verified context. General chat uses the configured Career LLM without web searches.

- Access to verified context is checked by the backend using a random verification ID bound to an HttpOnly browser-session cookie; the browser cannot supply its own verified context.
- Chat replies use the existing career-specific LLM credentials and optionally the existing career SerpApi credential; no new provider key or integration is required.
- Every reply is generated by the configured Career LLM; there is no hard-coded answer content. The assistant uses available sources first and cites backend-issued source IDs. If sources are missing, it may answer from the LLM's learned knowledge only when reasonably confident, and labels that reply as unverified. It states uncertainty rather than inventing precise or current company details.
- A chat request includes the current question and up to eight recent turns. Each request uses at most one new targeted search, subject to the configured career search budget.
- Generated results and shared company research are cached in bounded backend memory for 24 hours by default and clear when the backend restarts. Eligible verification contexts persist in `data/career_contexts.sqlite3`, remain bound to the HttpOnly browser-session cookie, and expire after two hours.
- The current browser tab remembers the eligible result in `sessionStorage` across page reloads until the context expires. Starting another verification invalidates the previous context.
- Career Assistance credentials are optional for verification. Missing or invalid career keys affect only career requests.
- Career LLM failures are logged with the provider, exception type and HTTP status (when available), without logging exception text or credentials.

### 3.10 Optional website security and affiliation check

Users may provide a public job-posting URL. HireGuard validates and normalizes it, uses the Public Suffix List to compare its registrable domain with sourced company domains, and makes one logical Google Safe Browsing API v5 check as part of the existing investigation. The check is not a fifth agent and does not add LLM or SerpApi searches. The live results, saved history and PDF report include the original check status, sourced listing evidence, domain-affiliation context and limitations. Viewing or downloading a saved report does not recheck the URL.

- Set `GOOGLE_SAFE_BROWSING_API_KEY` to enable the optional check. Without it, the investigation continues and the website status is reported as unavailable.
- Only public HTTP(S) URLs are eligible. Local/private IPs, local names, invalid URLs and URLs containing credentials or sensitive personal data are not sent to Google.
- Do not submit private application links, authentication tokens or personal data. When sensitive values are detected, the submitted URL is not persisted in the report.
- HireGuard does not directly fetch or open the submitted website. The four existing agents use their existing search evidence to assess company affiliation and whether a role appears in public search results.
- A Safe Browsing threat match is a potential warning about the website and does not by itself prove a job offer is fraudulent. A clean result does not guarantee website safety or offer authenticity. A current threat match prevents a `LIKELY_LEGIT` result through a deterministic guardrail.
- Recruitment-platform domains remain unverified unless sourced evidence links them from an official company page. Domain similarity is an indicator, not proof of impersonation; absence of a public listing is not a scam signal.
- Google Safe Browsing's API is intended for non-commercial use; review Google's current terms and quotas before deployment.

## 4. How the System Works

The user submits an offer and, if available, the sender's email address. The backend extracts claims, runs deterministic checks and sends the case information through the agent workflow.

```mermaid
flowchart TD
    A[User submits job or internship offer] --> B[Claim Extractor]
    A --> C[Deterministic text checks]
    B --> D[Investigator Agent]
    C --> D
    D --> E[Live search and verification tools]
    E --> F[Official website and domain comparison]
    F --> G[Skeptic Agent]
    G --> H[Judge Agent]
    H --> I[Deterministic guardrails]
    I --> J[Verdict, risk score and evidence report]
    J --> K[Frontend displays results]
```

The result is an assessment based on the evidence found during the investigation. It is not a legal certification or an absolute guarantee that an opportunity is genuine or fraudulent.

## 5. Multi-Agent Architecture

The current implementation contains four agents.

| Agent | Responsibility | Output / contribution |
|---|---|---|
| **1. Claim Extractor** | Reads the offer and extracts structured information such as company, role, recruiter, sender email, phone or WhatsApp details, office address, website, compensation and requested money. | Structured claims that can be checked independently. |
| **2. Investigator** | Uses search tools to investigate the company, role, recruiter, location and other claims in the offer. | Search findings, possible official website and supporting or contradictory information. |
| **3. Skeptic** | Looks for evidence that the offer may be legitimate and challenges the initial concerns. | Counter-evidence and a check against premature conclusions. |
| **4. Judge** | Weighs the extracted claims, search evidence, red flags and counter-evidence. | Structured verdict, risk score, claim checks, email draft and next steps. |

### 5.1 Deterministic checks

The backend also runs code-based checks on the submitted text. These checks do not depend entirely on the LLM and include patterns related to:

- Registration, processing, training, laptop, kit, onboarding or verification fees and deposits.
- Payment amounts, UPI IDs and requests to pay.
- Gift cards, cryptocurrency and similar payment methods.
- Short deadlines, urgency and limited-seat pressure.
- WhatsApp or Telegram links and requests to move recruitment into chat groups.
- Vague compensation statements such as “up to” a stated amount or performance-based pay.
- Generic greetings such as “Dear Candidate”.

### 5.2 Domain comparison

The system compares the sender email domain with the official website domain discovered during the investigation. This can help identify free email providers and lookalike domains. A domain match alone does not prove that an offer is genuine.

## 6. Technology Stack

| Layer | Technology | Purpose |
|---|---|---|
| Frontend | React 18 | User interface and result presentation |
| Frontend tooling | Vite | Development server and production build |
| UI animation | Framer Motion | Interface transitions and animations |
| Backend | Python and FastAPI | API and investigation orchestration |
| ASGI server | Uvicorn | Runs the FastAPI application |
| Agent framework | LangChain | LLM-powered agent workflows and tools |
| LLM providers | Google Gemini or Groq | Claim extraction, agent reasoning and structured verdicts |
| Search integration | SerpApi and `serpapi-search-tools` | Live search evidence |
| Website security | Google Safe Browsing API v5 (optional) | Checks an explicitly supplied public job URL for reported threats |
| URL/domain validation | Public Suffix List, `tldextract`, `idna` | Public URL validation and registrable-domain comparison |
| Document extraction | PyMuPDF, Pillow, pytesseract and Tesseract OCR | PDF text extraction and local image OCR |
| Upload handling | python-multipart | Multipart file uploads to FastAPI |
| Configuration | python-dotenv | Loads environment variables from `.env` |
| Data validation | Pydantic | Validates investigation request and structured agent outputs |

## 7. System Architecture

The application has two main parts:

1. **React frontend:** collects the offer, starts an investigation, displays live progress and renders the final report.
2. **FastAPI and Python backend:** validates the request, runs the agent pipeline, invokes search tools, applies guardrails and streams events to the frontend.

```mermaid
flowchart LR
    U[User] --> FE[React Frontend]
    FE -->|Image or PDF upload| PRE[Input preprocessing API]
    PRE -->|Extracted text for review| FE
    FE -->|Reviewed text, sender and budget| API[Existing verification API]
    API --> PIPE[Agent investigation pipeline]
    PIPE --> LLM[Gemini or Groq]
    PIPE --> SEARCH[Verification SerpApi]
    PIPE --> RULES[Rule checks and domain comparison]
    LLM --> PIPE
    SEARCH --> PIPE
    RULES --> PIPE
    PIPE -->|SSE events and final result| API
    API --> FE
    FE -->|On-demand, session-bound request| CAREER[Career Assistance API]
    CAREER --> CAREER_LLM[Separate career LLM]
    CAREER --> CAREER_SEARCH[Separate career SerpApi]
    CAREER --> FE
    FE --> U
```

### Search engines used

| Search source | Purpose |
|---|---|
| Google Search | Find the official company website, careers page and company statements. |
| Google News | Find relevant news and reports about possible recruitment scams. |
| Google Maps | Investigate whether a stated office or business location has supporting information. |
| YouTube | Search for relevant videos or scam warnings. |
| Google Jobs | Check whether a role is publicly listed. |

Search availability and result quality depend on the SerpApi account, query and information indexed by the relevant service.

## 8. Project Structure

The main project structure is:

```text
project-root/
├── frontend/
│   ├── public/
│   │   └── favicon.svg
│   ├── src/
│   │   ├── components/
│   │   │   ├── Actions.jsx
│   │   │   ├── Brand.jsx
│   │   │   ├── Evidence.jsx
│   │   │   ├── Hero.jsx
│   │   │   ├── Icons.jsx
│   │   │   ├── Investigation.jsx
│   │   │   ├── OfferForm.jsx
│   │   │   ├── SerpPanel.jsx
│   │   │   ├── WebsiteVerification.jsx
│   │   │   └── Verdict.jsx
│   │   ├── lib/
│   │   │   ├── format.js
│   │   │   ├── motion.js
│   │   │   └── useInvestigation.js
│   │   ├── App.jsx
│   │   ├── main.jsx
│   │   └── styles.css
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
├── samples/
│   ├── README.md
│   ├── genuine_offer.txt
│   └── scam_impersonation.txt
├── touchstone/
│   ├── __init__.py
│   ├── llm.py
│   ├── pipeline.py
│   ├── preprocessing.py
│   ├── prompts.py
│   ├── schemas.py
│   ├── safe_browsing.py
│   ├── serp_client.py
│   ├── website.py
│   └── tools.py
├── .env.example
├── .gitignore
├── cli.py
├── README.md
├── render.yaml
├── requirements.txt
├── tests/
│   ├── test_preprocessing.py
│   └── test_extract_api.py
└── server.py
```

**Important:** The original Python package and some internal filenames may still contain the name `touchstone`. They are implementation files from the base project. Do not rename them unless imports and deployment configuration are updated and tested accordingly. The visible application brand can be HireGuard AI independently of internal module names.

## 9. Prerequisites

Install the following software:

- Python 3.12 (the deployment configuration specifies Python 3.12.7; the source README states Python 3.10 or later).
- Node.js and npm for frontend development.
- Visual Studio Code or another code editor.
- Git (recommended for version control).
- Tesseract OCR for image uploads and scanned PDF pages (install separately from Python packages).
- A SerpApi API key.
- A Google Gemini API key or a Groq API key.

Useful downloads:

- Python: https://www.python.org/downloads/
- Node.js: https://nodejs.org/en/download
- VS Code: https://code.visualstudio.com/
- Git: https://git-scm.com/downloads
- SerpApi: https://serpapi.com/
- Google AI Studio: https://aistudio.google.com/apikey
- Groq: https://console.groq.com/keys

## 10. Installation and Setup

The following commands are for Windows PowerShell. Run them from the project root directory.

### Step 1: Create a virtual environment

```powershell
python -m venv .venv
```

### Step 2: Activate the virtual environment

```powershell
.venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, you can use a Command Prompt terminal and run:

```cmd
.venv\Scripts\activate.bat
```

### Step 3: Upgrade pip

```powershell
python -m pip install --upgrade pip
```

### Step 4: Install Python dependencies

```powershell
pip install -r requirements.txt
```

### Step 4a: Install Tesseract OCR on Windows

`pytesseract` is a Python wrapper and does not install the Tesseract executable. Install the Windows build:

```powershell
winget install --id UB-Mannheim.TesseractOCR --exact
tesseract --version
```

If `tesseract` is not on `PATH`, the backend automatically checks the standard Windows install folder (`C:\Program Files\Tesseract-OCR\tesseract.exe`). For a custom install location, set `TESSERACT_CMD` in the root `.env` to the actual path of `tesseract.exe` and restart the backend. The `.env.example` contains only placeholders and optional upload defaults.

### Step 5: Install frontend dependencies

```powershell
cd frontend
npm install
cd ..
```

### Step 6: Create the environment file

Copy `.env.example` to `.env` in the project root and add your own API keys. See [Environment Configuration](#11-environment-configuration).

**Never commit or share your `.env` file.**

## 11. Environment Configuration

Create a `.env` file in the root directory:

```env
SERPAPI_API_KEY=your_serpapi_api_key
GOOGLE_SAFE_BROWSING_API_KEY=

LLM_PROVIDER=gemini
GOOGLE_API_KEY=your_google_ai_studio_api_key
GEMINI_MODEL=gemini-3.5-flash-lite

# Optional Groq provider configuration
# GROQ_API_KEY=your_groq_api_key
# GROQ_MODEL=openai/gpt-oss-120b

# Independent Career Assistance configuration; these do not fall back to the keys above.
CAREER_LLM_PROVIDER=gemini
CAREER_LLM_MODEL=
CAREER_GEMINI_API_KEY=
CAREER_GROQ_API_KEY=
CAREER_SERPAPI_API_KEY=
CAREER_SEARCH_BUDGET=3
CAREER_CACHE_TTL_SECONDS=86400
```

### Required keys

| Variable | Required? | Description |
|---|---|---|
| `SERPAPI_API_KEY` | Yes | Enables live search through SerpApi. |
| `GOOGLE_SAFE_BROWSING_API_KEY` | Optional | Enables one Google Safe Browsing API v5 lookup for a supplied public website URL. When unset or unavailable, verification continues without a clean result. |
| `LLM_PROVIDER` | Yes | Selects `gemini` or `groq`; defaults to `gemini`. |
| `GOOGLE_API_KEY` | Required for Gemini | Google AI Studio API key. `GEMINI_API_KEY` is also accepted by the backend. |
| `GEMINI_MODEL` | For Gemini | Model name; the source default is `gemini-3.5-flash-lite`. |
| `GROQ_API_KEY` | Required for Groq | Groq API key when `LLM_PROVIDER=groq`. |
| `GROQ_MODEL` | For Groq | Model name; the source default is `openai/gpt-oss-120b`. |

Career Assistance uses its own credentials and never falls back to the verification keys:

| Variable | Required? | Description |
|---|---|---|
| `CAREER_LLM_PROVIDER` | For career requests | `gemini` or `groq`; defaults to `gemini`. |
| `CAREER_LLM_MODEL` | For career requests | Explicit model name available to the career account; no model is assumed. |
| `CAREER_GEMINI_API_KEY` | For Gemini career requests | Separate Google AI Studio key. |
| `CAREER_GROQ_API_KEY` | For Groq career requests | Separate Groq key; only needed when `CAREER_LLM_PROVIDER=groq`. |
| `CAREER_SERPAPI_API_KEY` | If new research is needed | Separate SerpApi key. Existing verification evidence can be reused without a search key when sufficient. |

### Optional configuration

The backend also supports these optional environment variables:

| Variable | Default in source | Purpose |
|---|---:|---|
| `TOUCHSTONE_LLM_RPM` | `10` | Shared LLM request rate limiter target per minute. |
| `TOUCHSTONE_MAX_RESULT_CHARS` | Provider-dependent | Maximum search-result text passed to the LLM. |
| `TOUCHSTONE_CACHE_DIR` | `.serp_cache` | Directory used for cached SerpApi results. |
| `TOUCHSTONE_PUBLIC` | `0` | Enables public deployment quota controls when set to `1`. |
| `TOUCHSTONE_MAX_BUDGET` | `16` | Maximum live search budget accepted by the server configuration. |
| `TOUCHSTONE_DAILY_LIMIT` | `3` | Per-IP daily investigation limit in public mode. |
| `TESSERACT_CMD` | Tesseract on `PATH` | Full path to `tesseract.exe` when it is not available on `PATH`. |
| `TOUCHSTONE_MAX_UPLOAD_BYTES` | `10485760` | Maximum size of one uploaded image or PDF (10 MiB). |
| `TOUCHSTONE_MAX_PDF_PAGES` | `20` | Maximum pages per uploaded PDF. |
| `TOUCHSTONE_MAX_IMAGE_PIXELS` | `40000000` | Maximum decoded image pixel count. |
| `TOUCHSTONE_MAX_EXTRACTED_CHARS` | `250000` | Maximum extracted text returned for review; excess is rejected, never silently truncated. |
| `TOUCHSTONE_OCR_TIMEOUT_SECONDS` | `30` | Maximum duration for one OCR operation. |
| `TOUCHSTONE_MAX_OCR_SECONDS` | `120` | Maximum total OCR time for one PDF. |
| `TOUCHSTONE_IMAGE_BATCH_TIMEOUT_SECONDS` | `75` | Processing deadline for a batch of screenshots. |
| `FRONTEND_ORIGIN` | Unset | Additional allowed frontend origin, without a trailing slash. |
| `CAREER_SEARCH_BUDGET` | `3` | Maximum additional SerpApi searches per module request; accepts `0` to `3`. |
| `CAREER_CACHE_TTL_SECONDS` | `86400` | Expiration time for generated career results and shared research cache. |

The investigation request defaults to a search budget of 12 and validates a budget between 4 and 16. The server may apply a lower maximum when configured for public use.

## 12. Running the Application

Run the backend and frontend in two separate terminals.

### Terminal 1: Start the FastAPI backend

From the project root, activate the virtual environment and run:

```powershell
.venv\Scripts\Activate.ps1
uvicorn server:app --reload
```

The backend will be available at:

- API base URL: http://localhost:8000
- Configuration check: http://localhost:8000/api/config

### Terminal 2: Start the React frontend

```powershell
cd frontend
npm run dev
```

Vite normally displays the frontend URL:

http://localhost:5173

Open the URL printed in the terminal. The Vite configuration proxies `/api` requests to the backend on port `8000` during development.

### Production frontend build

To create an optimized frontend build:

```powershell
cd frontend
npm run build
```

The generated files are placed in `frontend/dist`. The FastAPI application serves the built frontend from that directory. Rebuild after frontend changes so the production-served files are updated.

To preview the production build locally:

```powershell
npm run preview
```

## 13. Using the Application

1. Open the HireGuard AI landing page at `/` and select **Verify Job / Internship** to open `/verify`. Saved investigations are available at `/history`.
2. Select Text Input, Image Upload or PDF Upload in Step 1.
3. Paste offer text, upload one PDF, or select up to five JPG, JPEG or PNG screenshots. In Image Upload, choose **Extract Text from All Images**. Each image is limited to 5 MiB, and the batch to 15 MiB. Review the combined text in selection order and shorten it to 8,000 characters if needed. Retry, replace or remove a failed image, or acknowledge incomplete evidence before proceeding with the readable text. Changing the image selection clears the extracted draft so it can be rebuilt from the current files.
4. Provide the recruiter email if it is not already included in the offer.
5. Select a search budget if the interface provides that option.
6. Start the investigation.
7. Follow the live agent activity and search progress.
8. Review the final verdict and risk score.
9. Read the evidence ledger and check the linked sources.
10. Review red flags, green flags and the suggested next steps.
11. If available, use the suggested verification email to contact the company through a contact channel independently confirmed from an official source.

Do not pay a fee or share sensitive personal information merely because the system returns `LIKELY_LEGIT`. Independently verify important details with the company.

## 14. API Endpoints

The current FastAPI backend exposes the following endpoints:

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/config` | Returns configuration information such as provider, public-mode settings, search budget limits and whether required keys are present. |
| `GET` | `/api/samples/{name}` | Returns a sample offer. Supported names in the current server are `genuine` and `scam`. |
| `POST` | `/api/extract` | Accepts exactly one multipart file field named `file` and returns extracted text and document metadata for user review. |
| `POST` | `/api/extract/images` | Accepts repeated multipart `files` fields for JPG, JPEG or PNG and returns combined text, individual results and warnings. |
| `POST` | `/api/career/company-insights` | Generates or returns cached Company Insights for a server-held eligible verification context. |
| `POST` | `/api/career/exam-pattern` | Generates or returns cached structured Company Exam Pattern results for an eligible verification context. |
| `POST` | `/api/career/interview-questions` | Generates or returns cached evidence-grounded interview questions for an eligible verification context. |
| `GET` | `/api/career/context` | Restores the latest eligible career context for the current browser session after a reload. |
| `POST` | `/api/career/chat` | Answers general career questions, or uses eligible verification context when a session-bound ID is supplied. |
| `GET` | `/api/history` | Lists this browser session's saved verification history with pagination, search, verdict filtering and sorting. |
| `GET` | `/api/history/{verification_id}` | Returns the full saved verification and career assistance results for the current session. |
| `GET` | `/api/history/{verification_id}/download` | Generates a deterministic PDF report from saved data without calling an LLM or search API. |
| `DELETE` | `/api/history/{verification_id}` | Deletes one saved verification and its associated career assistance results. |
| `DELETE` | `/api/history` | Clears saved verification history for the current browser session. |
| `GET` | `/api/credits` | Attempts to retrieve the remaining SerpApi searches for the configured account. |
| `POST` | `/api/investigate` | Starts an investigation and streams events using Server-Sent Events. |

### Investigation request

The `POST /api/investigate` request accepts a JSON body with these fields:

```json
{
  "offer": "Paste the job or internship offer text here. It must contain at least 20 characters.",
  "sender": "recruiter@example.com",
  "budget": 12
}
```

- `offer`: Required string, minimum 20 and maximum 8,000 characters.
- `sender`: Optional sender email string, maximum 200 characters.
- `budget`: Search budget, default 12, minimum 4 and maximum 16.
- `input_type`: Optional `text`, `image` or `pdf` value used for the saved report; defaults to `text`.
- `request_id`: Optional client-generated idempotency key. A repeat with the same key replays the saved completion instead of rerunning the agents.

The response uses `text/event-stream`. The frontend should consume the streamed events and update the investigation view as events arrive. The stream ends with a `done` event.
When a completed result is saved, the stream includes `history_saved` with its opaque `verification_id`; if persistence fails, it includes `history_save_failed` while still returning the investigation result.

Verification history is stored in `data/hireguard.db` and scoped to the opaque HttpOnly browser-session cookie. It survives refreshes and backend restarts while the database and browser cookie are retained; without account login it is not shared across browsers or devices. Clearing browser cookies may make the stored history inaccessible. Saved report content redacts email and phone values from the original offer text.

The history list accepts `search`, `verdict`, `sort` (`newest` or `oldest`), `offset` and `limit` (1–50). It returns summary items, a filtered `total`, and unfiltered `total_saved`. Supported verdict values are `LIKELY_LEGIT`, `SUSPICIOUS`, `LIKELY_SCAM` and `NOT_ENOUGH_EVIDENCE`.

The PDF download endpoint uses ReportLab to render the existing saved result, preserves the stored verdict and risk score, and does not make model or search requests. Career assistance content is included only if it was previously generated and saved. Deletion endpoints check the request origin against the configured frontend origins.

### Upload extraction request

Send one file as multipart form data in the `file` field:

```powershell
curl.exe -F "file=@offer.pdf" http://localhost:8000/api/extract
```

The success response contains `success`, `text`, `file_type`, `page_count`, `method` (`text`, `ocr` or `mixed`) and `warnings`. Failures return `success: false` and an actionable `error` message with an appropriate HTTP status. Extracted text is returned in full up to the configurable safety limit; it is not truncated to the verification endpoint's 8,000-character limit.

For a screenshot batch, repeat the `files` field in selection order:

```sh
curl -F "files=@offer.png" -F "files=@conversation.jpg" http://localhost:8000/api/extract/images
```

`GET /api/config` advertises `image_limits.max_files`, `image_limits.max_file_bytes` and `image_limits.max_total_bytes`. The per-image limit also respects a lower configured `TOUCHSTONE_MAX_UPLOAD_BYTES`. Each batch item has a 1-based `index`, a `success` flag, and either `text` or `error`. A processed batch returns HTTP 200 with ordered `results`, `warnings` and combined `text`, even if files fail individually. Its top-level `success` is true when at least one image produced readable text. Invalid multipart requests, size-limit violations and extraction capacity failures return an HTTP error.

The frontend sends reviewed text to `POST /api/investigate` as a single request with `input_type: "image"`. OCR uses Tesseract and consumes zero model or search credits.

### Career Assistant context restore

The frontend requests `GET /api/career/context` with the HttpOnly session cookie to restore verified chat context after a page reload. The response includes only the latest eligible verification ID, verdict, company, role and expiry; it does not restore the investigation report. The endpoint returns `401` without a valid browser session or `404` when that session has no unexpired eligible context.

### Career Assistant chat request

The frontend posts to `/api/career/chat` with a question and up to eight recent turns. Omit `verification_id` for general chat. Include the server-issued ID for verified context. In public mode, `CAREER_CHAT_DAILY_LIMIT` controls the daily chat limit per IP (20 by default).

```json
{
  "verification_id": "<server-issued opaque id>",
  "question": "What should I ask the recruiter about the interview process?",
  "history": [
    {"role": "user", "content": "What does this company do?"},
    {"role": "assistant", "content": "The verification evidence identifies the company as ..."}
  ]
}
```

`question` is required and limited to 1,000 characters. Each history message has `role` (`user` or `assistant`) and `content` (1–1,000 characters); `history` is limited to eight messages. The ID is valid only with the HttpOnly session cookie issued by `/api/config`, for the latest eligible result in that session, and expires after two hours. The server persists the minimal sanitized career context in `data/career_contexts.sqlite3` so it remains available across backend restarts. Chat endpoints do not accept a browser-supplied verdict or offer document.

The response has this shape:

```json
{
  "answer": "Based on my general knowledge, the hiring stages can vary by role and year; check the current TCS careers page for the process for this opening.",
  "answer_type": "model_knowledge",
  "sources": [],
  "warnings": [
    "This answer comes from the career LLM's learned knowledge, not verified current sources. Confirm company-specific details with official channels."
  ],
  "generated_at": "2026-01-01T00:00:00+00:00",
  "searches_used": 1
}
```

`answer_type` is `evidence_based`, `model_knowledge`, `general_guidance` or `insufficient_evidence`. The `sources` list contains only validated source references used in the response. The backend reuses cached research, may make at most one targeted SerpApi request per chat turn, and uses the existing `CAREER_SEARCH_BUDGET` setting. If no sources are available, the existing Career LLM still generates a response; model-knowledge answers are visibly labelled as unverified. Career/search caches are bounded and clear on backend restart; no separate chat credentials or provider are needed.

### Interactive API documentation

The source configures FastAPI with its built-in Swagger and ReDoc documentation disabled. The endpoints can be tested using an HTTP client such as Postman or an appropriate frontend/API test tool.

## 15. Risk Assessment and Guardrails

The system combines LLM-generated analysis with deterministic rules. The source applies guardrails after the Judge agent produces a verdict.

Examples of guardrail behavior include:

- An offer requesting money from a non-official email domain is not allowed to remain `LIKELY_LEGIT` or `NOT_ENOUGH_EVIDENCE`; it is raised to at least `SUSPICIOUS`.
- Recruitment moved into a chat group, or multiple pressure signals from an unverified sender, can raise the result to `SUSPICIOUS`.
- `LIKELY_LEGIT` requires the offer to come from the company's official email domain according to the domain check.
- The risk score is constrained to a range consistent with the verdict.

The score ranges described in the current source README are:

| Verdict | Risk score range |
|---|---:|
| `LIKELY_LEGIT` | 0–30 |
| `NOT_ENOUGH_EVIDENCE` | 30–60 |
| `SUSPICIOUS` | 45–74 |
| `LIKELY_SCAM` | 75–100 |

Some ranges overlap by design. The score is a risk indicator produced by the system, not a statistically calibrated probability of fraud.

## 16. Search Caching and Budget

The custom `CachedBudgetClient` in `touchstone/serp_client.py` provides:

- **Disk cache:** stores search results to avoid repeating identical live searches.
- **Per-investigation budget:** limits the number of live searches for an investigation.
- **Search log:** records the engine, query and status for the frontend investigation trace.
- **Graceful failure handling:** returns a readable note when a search fails rather than allowing a search exception to crash the workflow.
- **Result trimming:** reduces the amount of search-result text passed to the LLM while retaining the cached result.

The cache directory defaults to `.serp_cache`. Cached results may be reused on subsequent investigations. Search budget and cache behavior help control API usage, but they do not guarantee that every investigation will use the same number of live searches.

## 17. Sample Test Cases

The `samples/` directory contains two synthetic test messages:

| File | Purpose |
|---|---|
| `genuine_offer.txt` | Example of a legitimate-style offer with an official-domain sender and no payment request. |
| `scam_impersonation.txt` | Example of a scam-style offer involving impersonation, a free email sender, a refundable UPI deposit and a short deadline. |

These examples are synthetic test data. They were not sent by the companies named in the messages. They are provided to test the workflow and should not be treated as evidence about a real company.

### Backend tests

Run the standard-library test suite from the project root:

```powershell
python -m unittest discover -s tests -v
```

OCR-dependent unit tests mock the OCR engine so they can run without the system Tesseract executable. To manually verify real OCR, install Tesseract, then upload an image or scanned PDF through the Step 1 interface.

### Command-line testing

The project also includes `cli.py` for running an investigation from a local text file:

```powershell
python cli.py samples/scam_impersonation.txt --budget 10
```

To supply a sender email separately:

```powershell
python cli.py my_offer.txt hr@example.com --budget 10
```

## 18. Career Assistant Chat

The Career Assistant answers general questions even when there is no verification or the check fails. A `LIKELY_LEGIT` result with a session-bound company and role enables evidence-based answers about that opportunity. The assistant does not alter the verdict, verification agents, prompts or scoring, and its responses are not a guarantee that an offer is genuine.

### Using the assistant

1. If `.env` does not exist, copy `.env.example` to `.env`; if it already exists, preserve it and add only the career settings below. Configure the existing verification keys as before.
2. Set `CAREER_LLM_PROVIDER`, `CAREER_LLM_MODEL`, and the matching `CAREER_GEMINI_API_KEY` or `CAREER_GROQ_API_KEY`. Set `CAREER_SERPAPI_API_KEY` if live company/role research is needed.
3. Restart the backend so it loads the new environment settings.
4. Ask a general question before verifying and after a failed check. An eligible result adds company and role details.
5. Ask a question in the Career Assistant. Every reply comes from the configured Career LLM. Source-backed replies include citations; when no sources are available, a confident answer from model knowledge is labelled unverified.
6. To test missing-key behavior, leave the career LLM keys empty and send a chat question; the API returns a career configuration message without changing verification.

The latest eligible verification context is stored in the local SQLite file `data/career_contexts.sqlite3` and expires after two hours. The browser tab stores the corresponding result in `sessionStorage` so a page reload can restore verified context. A new verification replaces the previous context for that browser session.

### Existing module endpoints

The existing `/api/career/company-insights`, `/api/career/exam-pattern` and `/api/career/interview-questions` routes remain available for compatibility, but are no longer displayed as separate cards in the frontend. They continue to use the same career-specific credentials and verification context.

## 19. Security and Responsible Use

- Keep API keys in `.env` and never commit them to a public repository.
- Career Assistance keys are separate from verification keys and are never exposed to the frontend. The session cookie binds temporary context; it is not user authentication.
- Treat all uploaded content and extracted text as untrusted offer evidence. The application does not execute PDF scripts or attachments, open extracted URLs, or persist uploaded files.
- The optional Safe Browsing check sends eligible public URLs to Google. Sensitive/private URLs are skipped and are not saved as submitted URLs. Do not enter private application links or credentials.
- Google Safe Browsing results are advisories: threat matches are potential website warnings, clean results are not guarantees, and the feature is subject to Google's terms and quotas.
- Treat job-offer text, search results, links and external pages as untrusted input.
- Review the source links in the evidence ledger rather than relying only on the generated summary.
- Verify the company using contact details obtained independently from its official website.
- Do not make payments or share identity documents based only on an AI result.
- A `NOT_ENOUGH_EVIDENCE` result means that the system could not establish sufficient evidence; it does not mean the offer is safe.
- Small, new or local companies may have a limited online presence. Avoid treating a lack of search results as proof of fraud.
- Public deployments should enable the built-in quota controls and use appropriate hosting, monitoring and abuse protection.
- The sample offers are synthetic and should only be used for testing.

## 20. Current Limitations

- New, small or lesser-known companies may have limited online information, leading to `NOT_ENOUGH_EVIDENCE`.
- Search results can be incomplete, outdated or inaccurate.
- Google Safe Browsing may be unconfigured, rate-limited or unavailable; a failed check is shown as unavailable, never as clean. Its non-commercial-use terms may not fit every deployment.
- Website affiliation and public-listing conclusions depend on sourced search results and can be inconclusive. The application does not directly fetch or inspect the submitted page.
- LLM providers may apply rate limits or experience temporary service failures.
- A search result or domain match cannot independently prove that a recruiter or offer is genuine.
- The project has no general application database or user authentication system. Its dedicated SQLite file stores only the latest sanitized eligible career context per browser session; contexts expire after two hours, while career/search result caches clear on backend restart.
- Career assistance needs its own configured LLM provider, model and credentials. A separate SerpApi key is required when the verification evidence and shared research cache are insufficient.
- Some companies publish no reliable role-specific recruitment details. Exam Pattern then shows an explicit insufficient-evidence status and, when available, separately labeled AI-generated preparation guidance.
- Public search snippets may omit full report contents or report dates. A source publication date is not treated as the interview date; deduplication can only identify identical URLs and identical title/snippet records.
- Report counts are based on distinct cited non-official source URLs and cannot prove that separate URLs represent independent original candidate experiences.
- Career search results may be unavailable, outdated or rate-limited; source links and reported patterns should be checked independently.
- Local image uploads and scanned-PDF pages require Tesseract with English language data. The Render Docker image packages both.
- OCR quality depends on image resolution, contrast and language data installed with Tesseract. Users should review and correct extracted text before verification.
- Upload processing is limited by configurable file-size, PDF-page, image-pixel, OCR-time and extracted-character limits.
- The system is an assistance tool and should not replace independent verification or professional judgement.

## 21. Future Enhancements

Planned development directions include:

- Add user accounts and a secure history of previous investigations.
- Add a persistent database for saved reports and user preferences.
- Add more regional-language support.
- Explore reverse-image checks for recruiter profile photos, subject to privacy and source reliability.
- Explore a browser extension for reviewing job offers on supported websites and messaging interfaces.
- Improve source quality assessment and explainability.
- Add automated tests for API endpoints, agent outputs and frontend workflows.
- Extend the isolated Career LLM provider factory with a local provider such as Ollama. Ollama is not installed or implemented in this stage.

These are future development ideas and should not be represented as completed features until implemented and tested.

## 22. Troubleshooting

### Problem: `pip install -r requirements.txt` cannot find a package

First upgrade pip inside the activated virtual environment:

```powershell
python -m pip install --upgrade pip
```

Then retry:

```powershell
pip install -r requirements.txt
```

If installation still fails, check the exact package name, Python version, network connection and configured package index. Do not remove a dependency from `requirements.txt` without checking whether the source code uses it.

### Problem: Backend says API keys are missing

- Confirm `.env` is in the project root, alongside `server.py`.
- Confirm the variable names are spelled correctly.
- Confirm there are no placeholder values left.
- Restart Uvicorn after changing `.env`.
- Check `http://localhost:8000/api/config` to see whether the backend reports that its required keys are present.

### Problem: Frontend cannot connect to the backend

- Confirm the backend is running at `http://localhost:8000`.
- Confirm the frontend is running through Vite.
- Check `frontend/vite.config.js` and preserve its `/api` proxy configuration.
- Inspect the browser developer console and backend terminal for errors.

### Problem: Frontend changes do not appear in the production-served application

Run a fresh build:

```powershell
cd frontend
npm run build
```

The FastAPI server serves the generated files from `frontend/dist`.

### Problem: LLM rate limit or provider error

- Check the selected provider and API key.
- Wait for the provider's rate limit window to reset.
- Consider switching between Gemini and Groq by updating `LLM_PROVIDER` and configuring the corresponding API key.
- Restart the backend after changing environment variables.

### Problem: Career Assistant returns HTTP 503

- The Career Assistant uses `CAREER_LLM_PROVIDER`, `CAREER_LLM_MODEL` and its matching career-specific key (`CAREER_GEMINI_API_KEY` or `CAREER_GROQ_API_KEY`); it does not fall back to the verification key.
- Temporary upstream 500/502/503/504 errors are retried once with a short delay. If the provider remains unavailable, wait briefly and retry the question.
- Check that the selected model is enabled for the career API account and that the provider service/quota is available. A Gemini warning that its sampling defaults ignore `temperature` is informational; it does not cause an HTTP 503.
- Do not paste API keys into logs, screenshots or chat. Restart Uvicorn after changing `.env`.

### Problem: Search returns no evidence

Check the SerpApi key, remaining account searches, query relevance and network connectivity. A lack of search results should be reported as insufficient evidence rather than automatically treated as proof of fraud.

## 23. Acknowledgement

This project uses an existing open-source multi-agent job and internship offer investigation codebase as its technical starting point. The HireGuard AI project identity, academic project framing and evidence-grounded Career Assistant are the intended project-level adaptations.

Retain and comply with the original repository's license and attribution requirements when redistributing or publishing modified source code. Review the original repository and its license file before public release.



## Render and Vercel deployment

### Back up history before changing the Render service

SQLite stores history in `data/hireguard.db` and eligible career context in `data/career_contexts.sqlite3`. Render's free service has an ephemeral filesystem. A redeploy, restart or service replacement can lose the data stored there. Career contexts retain their original expiry. Restoring the database preserves browser access where the same session cookie and backend hostname are available.

If you have shell access to the old service, run this from its project root before changing anything. For a local deployment, run it in the local project directory. The SQLite backup API includes committed changes held in the WAL and leaves the active databases in place.

```sh
python - <<'PY'
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

backup_dir = Path(tempfile.mkdtemp(prefix="hireguard-backup-"))
for filename in ("hireguard.db", "career_contexts.sqlite3"):
    source = Path("data", filename).resolve()
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
        with closing(sqlite3.connect(backup_dir / filename)) as backup:
            original.backup(backup)
            assert backup.execute("PRAGMA integrity_check").fetchone() == ("ok",)
print(backup_dir)
PY
```

Copy both backup files to private storage outside the old instance and verify that both arrived before starting the migration. If a free service offers no shell or disk access, download the needed PDF reports from **History** in the originating browser before switching. The PDF exports cannot restore database records.

For durable SQLite on Render, use a plan with a persistent disk mounted at `/app/data`. To restore, confirm the container user can write to the mount, then place both backed-up databases there during a maintenance window before accepting traffic. Preserve any existing destination database files and their WAL/SHM files separately. Keep SQLite processes closed while replacing databases, and retain the original backup outside the service.

### Render backend

1. Apply the reviewed source changes to your repository. Keep the environment files, SQLite files and search cache outside Git and the build context.
2. In Render, deploy a Web Service with **Runtime = Docker**, the source project directory as **Root Directory** (leave it blank when the project is the repository root), and Dockerfile path `./Dockerfile`. For Blueprint-managed infrastructure, use the root `render.yaml`. If the existing native Python service cannot change runtime in place, create a separate Docker Web Service from the same repository and branch. Keep the old service available during validation.
3. Clear native Python build and start overrides on the Docker service and set the health-check path to `/api/config`. The Dockerfile installs Tesseract, English data and report fonts, checks the executable and language at build time, and starts Uvicorn on Render's `PORT`. The Docker base image selects the Python version.
4. In **Environment**, transfer the existing backend variables. Set `SERPAPI_API_KEY`, `LLM_PROVIDER` and the selected provider's key and model (`GOOGLE_API_KEY` or `GEMINI_API_KEY` with `GEMINI_MODEL`, or `GROQ_API_KEY` with `GROQ_MODEL`). Retain `TOUCHSTONE_PUBLIC`, `TOUCHSTONE_MAX_BUDGET` and `TOUCHSTONE_DAILY_LIMIT` for the public demo. For website security, set `GOOGLE_SAFE_BROWSING_API_KEY`. For Career Assistance, retain the independent `CAREER_LLM_PROVIDER`, `CAREER_LLM_MODEL`, selected `CAREER_GEMINI_API_KEY` or `CAREER_GROQ_API_KEY`, and optional `CAREER_SERPAPI_API_KEY` and career limits. Set `FRONTEND_ORIGIN` to the exact Vercel origin if it differs from the existing allowed origin. Remove any Windows-specific `TESSERACT_CMD` override so Docker uses its packaged path. Render supplies `PORT`.
5. Deploy the Docker service. Verify its build log shows Tesseract and the `eng` language. Test OCR directly against the Render URL before changing the frontend. If using a replacement service, retain the old service until cutover and history checks are complete.

### Vercel frontend

1. In **Project Settings → Build and Deployment**, set **Root Directory** to `frontend`, **Framework Preset** to Vite, **Build Command** to `npm run build`, and **Output Directory** to `dist`. The SPA rewrites are in `frontend/vercel.json`, inside that root.
2. In **Environment Variables**, set `VITE_API_URL` to the tested Render HTTPS origin, without a trailing slash. Set it for Production and for Preview if that preview should use the same backend. Expose backend credentials through Render only.
3. Redeploy so Vite embeds the updated API origin. Verify history and reports in a browser that allows the application's session cookie. Changing the backend hostname changes that cookie's scope.

### Local testing

Run from the project root with a Python 3.12 virtual environment active:

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
tesseract --version
tesseract --list-langs
cd frontend
npm ci
npm run build
cd ..
python -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/verify` to test with the built frontend, or run `npm run dev` from `frontend` with the API on port 8000. On Debian or Ubuntu install `tesseract-ocr` and `tesseract-ocr-eng` for real OCR. On Windows use the Tesseract installation steps above. To test the backend container independently:

```sh
docker build -t hireguard-backend .
docker run --rm -e PORT=10000 -p 127.0.0.1:10000:10000 hireguard-backend
```

The container runs the API. Test it at `http://127.0.0.1:10000/api/config` and submit synthetic images to `/api/extract/images`. Only provider-backed features require API keys.

### Production verification checklist

- [ ] Render reports healthy at `/api/config` and returns the expected image limits and public usage settings.
- [ ] Render extracts text from synthetic JPG, JPEG, PNG and scanned PDF files. A digital PDF works through the original single-file endpoint.
- [ ] A batch with a corrupted or blank screenshot identifies the failed image, keeps successful text and requires acknowledgement to submit incomplete evidence. Check retry and the 8,000-character review limit.
- [ ] Vercel serves and refreshes `/`, `/verify` and `/history`. Header and footer links reach their destinations.
- [ ] Run one synthetic live investigation after deployment. Confirm a single stream and result, evidence and website security output when configured, and a history entry with a downloadable PDF. Check Career Assistance when the result is eligible.
- [ ] Confirm session isolation in a separate browser profile and SQLite durability if a persistent disk is configured.

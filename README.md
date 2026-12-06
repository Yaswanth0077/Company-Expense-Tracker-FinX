# FinX

**Predict. Detect. Optimize.** FinX is a corporate financial intelligence and budget management platform. It includes portfolio totals and trends, transactions with expense classification, department budgets, four-week forecasts, anomaly review, FinX Analyst, model performance, monthly reports, and what-if analysis.

## Architecture

| Component | Responsibility |
| --- | --- |
| React and Vite in `frontend/` | Dashboard, hash navigation, Supabase email/password sign-in, protected transaction workspace |
| FastAPI in `backend/` | Financial calculations, JWT verification through Supabase Auth, tenant membership and ownership checks, local inference |
| `machine_learning/` | Verified synthetic data, four trusted Joblib artifacts, training code and evaluation reports |
| Supabase | Auth and real transaction storage, with organization membership and RLS after manual migration |

FastAPI loads the four local artifacts once per worker. FinX Analyst can use Groq to choose read-only financial tools and explain their results. Python supplies the displayed figures. The local intent classifier remains available when Groq is unavailable or sharing is unauthorized. Demo modules read a shared, session-specific ledger built from immutable synthetic CSVs and validated transaction changes. Changes survive reloads in the same tab for up to four hours and clear on server restart or redeploy. The browser keeps the session token in session storage. The backend caps storage at 256 active sessions and 2,000 changes per session. Use one backend instance and one Uvicorn worker so requests reach the same in-memory store. The protected company workspace uses explicitly organization-scoped Supabase reads and writes through the user's JWT. Members can read their company's transactions and manage their own entries. Managers can update company and department allocations. Legacy unscoped budget writes remain disabled.

For conversational Analyst, configure backend `LLM_API_KEY` and optionally `LLM_BASE_URL` (the Groq OpenAI-compatible endpoint) and `LLM_MODEL` (a supported tool-calling model such as `openai/gpt-oss-120b`). The key remains on the backend. Demo questions should contain fictional details only. Groq processes synthetic demo questions only. Company Analyst questions use local processing. [Groq local tool calling](https://console.groq.com/docs/tool-use/local-tool-calling)

### Company workspace

After staging verification, sign in from Settings and open the protected workspace using an authorized organization ID. The company month picker accepts dates beyond the demo dataset, including months with allocations and zero transactions. Company imports use the downloadable UTF-8 CSV template, accept up to 500 rows, and require preview and confirmation. Files with invalid rows must be corrected; known duplicates are skipped. Export spreadsheets as CSV before uploading.

Actuals, planned allocations, forecasts and what-if scenarios are displayed separately. Simulations never write to the ledger. Forecasts and anomalies use company history only and the existing models trained on synthetic data. Insufficient history and future months without an as-of cutoff are reported explicitly. No demo records fill company data gaps.

## Held-out synthetic results

All four models were trained and evaluated on synthetic data. These scores describe held-out synthetic performance. Production validation remains pending.

| Model | Test result |
| --- | --- |
| [Expense classifier](machine_learning/reports/expense_classifier_metrics.json) | Calibrated Linear SVM: 43.07% accuracy and 0.3483 macro F1. The threshold accepted 173 of 750 predictions at 63.01% accuracy. |
| [Anomaly detector](machine_learning/reports/anomaly_detector_metrics.json) | Isolation Forest: 4.39% precision, 15.83% recall, 0.5008 ROC-AUC and 0.0323 average precision. It detected 19 of 120 anomalies with 414 false positives. |
| [Expense forecaster](machine_learning/reports/expense_forecaster_metrics.json) | Random Forest: ₹46,328 MAE, ₹80,367 RMSE and 0.890 R² on rolling four-week forecasts. Day-15 budget projections detected 5 of 16 overspends with one false alert. The 80% actual-spend rule flagged none at day 15. |
| [Analyst intent classifier](machine_learning/reports/intent_classifier_metrics.json) | TF-IDF Logistic Regression: 44.08% accuracy and 0.4028 macro F1. No validation threshold qualified for free-form routing. Explicit commands such as `Revenue in 2026-11` and caller-confirmed intents remain available. |

The dataset contains 30,399 transactions across eight departments and 24 months for one fictional company. Spending and budget relationships come from the generator. Forecasts use two annual cycles and prorate weekly predictions uniformly across days. Date-only records limit detection of same-day anomalies, and injected labels and synthetic wording do not establish performance on real records. Anomaly scores are review priorities.

## Local setup

Use Python 3.12.6 and Node.js 22.12 or later in the 22.x series. From the repository root:

~~~powershell
python -m venv backend/.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt -r machine_learning/requirements.txt httpx
.\backend\.venv\Scripts\python.exe -m uvicorn --app-dir backend main:app --host 127.0.0.1 --port 8000
~~~

In a second terminal, change to `frontend/`, run `npm.cmd ci` and `npm.cmd run dev`. The dev API defaults to `http://localhost:8000`. The synthetic demo works without Supabase credentials. Production builds require a valid `VITE_API_URL`.

### Checks

~~~powershell
.\backend\.venv\Scripts\python.exe -B -m unittest discover -s machine_learning/tests -v
.\backend\.venv\Scripts\python.exe -B -m unittest discover -s backend -v
Set-Location frontend
npm.cmd test
npm.cmd run lint
npm.cmd run build
~~~

## Deploy the demo manually

The production bundle and Render startup command have been checked locally. Hosted Render and Vercel releases and live Supabase policies still require verification.

1. Review and publish the release branch manually. Include the four files under `machine_learning/models/`, their evaluation JSON files, and the synthetic CSVs and metadata. Verify the staged list contains no credentials or environment files.

   ~~~powershell
   git status --short --branch
   git add -- README.md backend frontend machine_learning render.yaml
   git diff --cached --name-status
   git diff --cached --check
   git commit -m "Prepare FinX demo release"
   git push -u origin feature/finx-ml
   ~~~

2. In Render, import the root `render.yaml` Blueprint or create a Python web service for that revision. Use the repository root, Python 3.12.6, build command `pip install -r backend/requirements.txt`, start command `uvicorn --app-dir backend main:app --host 0.0.0.0 --port $PORT --workers 1`, and health check `/api/ready`. Render supplies `PORT`. Verify `/api/health` for liveness, `/api/ready` for complete model and demo packaging, and `/api/ml/performance` for all four loaded artifacts and reports. [Render Blueprint reference](https://render.com/docs/blueprint-spec) · [Render Python version](https://render.com/docs/python-version)
3. In Vercel, import the same revision with root `frontend`, Vite preset, Node.js 22.x, install command `npm ci`, build command `npm run build`, and output directory `dist`. Set `VITE_API_URL` before building. The Vercel rewrite serves SPA HTML, and client routes use URLs such as `/#demo/forecasts`. [Vite on Vercel](https://vercel.com/docs/frameworks/frontend/vite) · [Vercel Node versions](https://vercel.com/docs/functions/runtimes/node-js/node-js-versions)
4. Set Render `FRONTEND_ORIGINS` to the exact Vercel production origin and any approved preview origins, comma-separated. Restart Render. Verify CORS and smoke-test the hosted demo from Vercel: transaction reads and session edits, categorization, anomalies, four-week forecasts, predictive alerts, Analyst and model metrics. Keep real-data mode off.

### Environment variables

| Location | Names |
| --- | --- |
| Render | `PYTHON_VERSION`, `FRONTEND_ORIGINS`. `PORT` is supplied by Render. |
| Render with Supabase Auth | `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`. The service key is backend-only. |
| Render real-data gate | Set `FINX_REAL_DATA_ENABLED=false` for demo deployments. |
| Render with Groq | `LLM_API_KEY`. Optional overrides are `LLM_BASE_URL` and `LLM_MODEL`. |
| Vercel | `VITE_API_URL` is the Render HTTPS origin. Add `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` for sign-in, using a browser-safe anon or publishable key. |

Redeploy after changing Vite variables because they are embedded at build time. [Vite environment variables](https://vite.dev/guide/env-and-mode) · [Supabase API key types](https://supabase.com/docs/guides/getting-started/api-keys)

### Supabase staging and manual SQL

Troubleshoot signup in Supabase **Logs → Auth Logs** for the failing `/signup` request. If the code is `over_email_send_rate_limit` or `email_address_not_authorized`, open **Authentication → Emails → SMTP Settings**, enable custom SMTP, and enter the provider's host, port, username, password, sender address and sender name. Verify the sender with the provider and review **Authentication → Rate Limits** before retrying. Keep email confirmation enabled. Signup and post-verification workspace provisioning are separate operations. [Supabase SMTP setup](https://supabase.com/docs/guides/auth/auth-smtp)

1. Apply [the base schema](backend/schema.sql) if the tables are absent, then apply [001 organization isolation](backend/migrations/001_organization_isolation.sql), [002 company tracking](backend/migrations/002_company_tracking.sql) and [003 account onboarding](backend/migrations/003_account_onboarding.sql) in order. The account function creates an independent, empty organization on the registrant's first verified account load. Existing membership is preserved. Company name and email domain never grant membership.
2. In Supabase Auth, enable email/password, public signup and **Confirm email**. Set the Site URL to the production frontend and allow the exact frontend callback URLs ending in `/?auth=verify` and `/?auth=recovery` for local and deployed origins. Keep the standard confirmation and reset links in the email templates and configure SMTP for staging/production. Open verification and reset links in the same browser that requested them for the PKCE exchange. Configure Supabase's password policy to match the form. [Supabase password authentication](https://supabase.com/docs/guides/auth/passwords)
3. Run the rollback-only [organization RLS check](backend/migrations/check_organization_isolation.sql), [budget RLS check](backend/migrations/check_company_tracking.sql) and [account-onboarding check](backend/migrations/check_account_onboarding.sql). Verify actual signup, email verification, reset, and two-account isolation in staging. Assign legacy rows only after verifying their owners.
4. Enable the real-data flag only after staging checks pass. Leave shared legacy category-budget writes disabled. [Supabase RLS guide](https://supabase.com/docs/guides/database/postgres/row-level-security)

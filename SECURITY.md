# Security Policy

## Supported Versions

| Version | Supported | Notes |
| :--- | :--- | :--- |
| `0.1.x` (`main`, Alpha) | Yes | Active maintenance and security updates |
| Legacy pre-refactor archive | No | Unreleased legacy code is not maintained |

---

## Reporting a Vulnerability

**Please DO NOT report security vulnerabilities via public GitHub issues, pull requests, or discussions.**

Instead, please report them privately using one of these channels:

1. **GitHub Private Vulnerability Reporting (Preferred):**
   Open a private advisory directly at:
   <https://github.com/korporalK/RiverAnalysisTool/security/advisories/new>
2. **Direct Email:**
   Send an encrypted or plain-text report to **Aadil Hamid Ganie** (`aadilhamid3079@gmail.com`) and **Raihan Ahmad Khan** (`raihanahmadkhan@gmail.com`) with the subject `[SECURITY] RiverAnalysisTool: <short summary>`.

Please include:
- A clear description of the vulnerability and potential impact.
- Steps to reproduce (minimal script, CLI invocation, or ArcGIS Pro configuration).
- Affected version/commit SHA and Python / GDAL / ArcGIS Pro environment details.

### Response Timeline

- **Acknowledgment:** Within **72 hours** of receipt.
- **Assessment & Fix Plan:** Within **7 days**, with coordinated disclosure timing agreed upon before any public advisory.

---

## Credential & Data Hygiene Best Practices

When running Tool `1.1` (`RiverBodyExtractor` / `river-analysis extract`):

- **Prefer zero-login Cloud STAC** (default mode) so no credentials are stored at all.
- If using `Direct Download (Copernicus CDSE + USGS M2M)` or a Planetary Computer subscription key (`PC_SDK_SUBSCRIPTION_KEY`):
  - Store credentials outside the repository at `~/.config/river_analysis/api_credentials.json` or pass them via environment variables.
  - **Never commit** `api_credentials.json`, `.env` files, or raw tokens/passwords to git.
  - Note that `.pyt` parameter history in ArcGIS Pro masks `GPStringHidden` parameters, and `river_analysis.credentials` redacts secrets as `***REDACTED***` in `GpMessages/` and CLI logs.
- **Inspecting untrusted inputs:** Do not load untrusted `.gdb`, `.aprx`, or pickle/joblib model artifacts from unknown sources without reviewing their provenance.

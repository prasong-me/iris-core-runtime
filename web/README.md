# IRIS Runtime Web Console

Static operator UI for the IRIS Core Runtime API.

## GitHub Pages

The repository workflow at `.github/workflows/pages.yml` publishes this directory to GitHub Pages after the Python compile and test gates pass.

Expected site URL: https://prasong-me.github.io/iris-core-runtime/

## Use

1. Open the site. The tool catalog renders from `tools.json` before any connection is made, so the page is never empty.
2. Enter the deployed runtime API HTTPS origin to resolve the MCP endpoint.
3. Run the health check, then read scope state or submit a dispatch.
4. Enter the operator Bearer token in the password field only for operator calls. MCP clients authorize through OAuth and never receive it.
5. Read `guide.html` for the mobile setup path: which AI apps can hold a remote MCP connector, how to add one, and how each tool is meant to be called.

## Usage guide

`guide.html` is the operator-facing manual for connecting from a phone. It covers the endpoint values, the platform matrix (Claude, Perplexity, Gemini, ChatGPT), the OAuth consent steps, the tool list, the security model, and known limitations. Keep it in sync with the deployed behaviour when the auth flow changes.

## Tool catalog

`tools.json` is generated from `iris_core_runtime/tools.py`:

```
python -m iris_core_runtime.tools > web/tools.json
```

`tests/test_tools.py` fails if the published copy drifts from the server registry, so regenerate it whenever a tool changes.

The UI does not store the API token in local storage, cookies, or source files. The token remains in the current browser page memory and is sent only as an Authorization header to the configured HTTPS API origin.

## CORS

The API permits the GitHub Pages origin by default. Set `IRIS_CORS_ORIGINS` to a comma-separated list of exact origins if the site uses a custom domain. Do not use a wildcard origin.

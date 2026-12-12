# IRIS Runtime Web Console

Static operator UI for the IRIS Core Runtime API.

## GitHub Pages

The repository workflow at `.github/workflows/pages.yml` publishes this directory to GitHub Pages after the Python compile and test gates pass.

Expected site URL: https://prasong-me.github.io/iris-core-runtime/

## Use

1. Open the site and enter the deployed runtime API HTTPS origin.
2. Run the health check.
3. Enter the API Bearer token in the password field.
4. Review and edit the JSON request body, then submit a dispatch.

The UI does not store the API token in local storage, cookies, or source files. The token remains in the current browser page memory and is sent only as an Authorization header to the configured HTTPS API origin.

## CORS

The API permits the GitHub Pages origin by default. Set `IRIS_CORS_ORIGINS` to a comma-separated list of exact origins if the site uses a custom domain. Do not use a wildcard origin.

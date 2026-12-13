<!-- Reusable prerequisites for tasks that call the local V2 API.
     Include all of it:          --8<-- "prereq-local-api.md"
     or one section only:        --8<-- "prereq-local-api.md:token" -->

--8<-- [start:api-running]
- The {{ product.short }} V2 API is running locally on port {{ api.v2.port }}. See [Run the portal and API locally](/developers/get-started/windows-local-development/03-run-portal-and-api.md).
--8<-- [end:api-running]
--8<-- [start:token]
- The `{{ api.v2.token_env }}` environment variable is set to the sandbox token `{{ api.v2.sandbox_token }}`.
--8<-- [end:token]

# AI DevOps validation

38 automated backend tests passed. Frontend stream checks and production build passed.

| Feature | Validation |
| --- | --- |
| Failure logs | Bounded context, stack-frame matching and API wiring tested. |
| Commit / PR | Real local Git snapshot diff and controlled PR resolution tests passed. Live GitHub metadata request was rate-limited. |
| Regression generation | Live local-model response captured; its single code block was syntax/structure validated. |
| Docker verification | Real container: generated test failed before the known fixture correction, passed afterward, and existing suite had no detected regressions. Original source unchanged. |
| CI/CD | Workflow YAML, pinned actions, authenticated API, credential redaction and error artifacts checked. Not executed on GitHub. |
| Incremental indexing | Live Ollama cold build embedded 1 chunk; warm build reused 1 and embedded 0. Changed/deleted chunks and model revisions tested. |
| Observability | Measured stage spans, errors, usage, persistence, aggregation and API responses tested. |

The known fixture correction was supplied to verify orchestration; this is not an AI-generated repair success claim. These integration checks do not establish general bug-localization accuracy.

See DEVOPS.md for usage and required CI URL/token configuration. PR requests may need GITHUB_TOKEN when unauthenticated rate limits are exhausted.
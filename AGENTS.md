# Working in this repository

Read PROJECT_STATUS.md, SECURITY.md and docs/architecture.md first. Keep the current milestone explicit. Update PROJECT_STATUS.md with actual results and outstanding risks after each work session.

* Preserve the discovery-only boundary of inspect. Treat commands as executable code and server content as untrusted data. Do not log raw definitions or responses.
* Use uv with the checked-in lockfile. Run the checks in CONTRIBUTING.md before reporting completion.
* Test protocol behavior with local synthetic fixtures. Separate estimated serialization from provider usage and do not invent benchmark numbers.
* Coordinate file ownership when working in parallel. Do not publish, push, access credentials, send outreach or run external benchmarks without specific authorization.

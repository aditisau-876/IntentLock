# IntentLock + OxCode workflow

Use OxCode as an actual engineering agent during the hackathon. Keep a truthful record of agent-assisted work and commits.

## Plan mode prompt
Read this repository and explain its architecture, data flow, API contracts, and risks. Do not modify files. Identify the smallest safe improvements that fit a 48-hour hackathon.

## Agent mode tasks
1. Review backend models and API routes. Add tests for project creation, requirement compilation and upload validation. Do not change unrelated files.
2. Review the Python AST analyzer. Add fixtures for nested classes, decorators, FastAPI routes and pytest functions. Run tests and fix failures.
3. Review traceability scoring. Ensure an LLM response alone can never mark a criterion satisfied. Add tests for all four statuses.
4. Review Docker test execution. Confirm network is disabled, filesystem is read-only, resource limits are present and commands are not shell-interpolated.
5. Review React API error states and report export. Run the production build.

## Commit checklist
- Review `git diff`.
- Confirm tests/build pass.
- Exclude `.env`, secrets, uploads, database files and generated artifacts.
- Ask OxCode to create a descriptive commit through its agent workflow if the event rules require OxCode-authored commits.
- Keep a short log of prompts, files changed, tests run and commit hashes.

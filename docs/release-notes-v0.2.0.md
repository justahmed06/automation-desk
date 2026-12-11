# Automation Desk v0.2.0

This release adds IRM 2.0, an offline Roster workspace for editing participants with explicit selection, previews and approval. It also tightens the optional local Qwen correction flow in Review.

## What changed

- Correct data, add participants, find duplicates, filter and sort the current view, normalize selected data, or archive participants from the Roster tab.
- Review before-and-after values and affected counts before approving changes. Stale previews are rejected. Undo restores the latest eligible revision.
- Review and Roster protect certificates, email previews and history for live sends, uncertain live delivery and in-flight attempts. Changes to eligible participants regenerate affected artifacts and invalidate the affected delivery approvals.
- Qwen organizer-note suggestions stay optional and local. A conflicting name and ID require clarification. A proposal can fill only the matching selected recipient's form, and switching participants or editing the note invalidates pending responses. Saving remains a separate action.

## Installation

The Windows x64 `AutomationDesk.exe` includes Python and is unsigned. Download the executable and compare its SHA-256 with `SHA256SUMS.txt` in the same release. The verified executable hash is `c1fdc3ca3db5e07fe4de9e19b988cb32dcde6fa0df521ad7354f538eecefe76b`.

Standalone installations keep using `%LOCALAPPDATA%\Automation Desk`. For an existing portable workspace, close the app, make a workspace backup and retain the old executable. Replace `dist\AutomationDesk.exe`, then use `Launch Packaged Automation Desk.bat` to reopen the existing events. [Official website](https://justahmed06.github.io/automation-desk/)

## Gmail and Qwen availability

Local certificate generation, Roster and simulation work without a Google account or an AI model. Qwen requires a separate Ollama installation and the local `qwen-json-extractor:latest` tag. Model weights are excluded from the executable.

Live Gmail requires the sender's consent. The app checks the verified Google email against the event sender using OpenID email identity and requests `gmail.send` for approved delivery. The bundled publisher client is intended for its configured External Testing accounts. Broader use depends on Google's OAuth verification and account policies. **The latest live Gmail smoke test was deferred.** Simulated delivery and automated OAuth checks passed. [Google verification requirements](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification) · [Privacy policy](https://justahmed06.github.io/automation-desk/privacy.html)

## Verification

The Windows executable corresponds to merged source at `e8a58e4a41edf732888b2d426985866666e6958b`, which has the same source tree as the tested candidate. All 55 Python regressions, 55 browser acceptance cases and five targeted Qwen proposal regressions passed. The package was checked against all 11 application modules. User authorization tokens, private data and experimental models are excluded.

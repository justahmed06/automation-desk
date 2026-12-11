<img src="assets/automation-desk.png" alt="Automation Desk icon" width="88">

# Automation Desk

Automation Desk is a local Windows app for generating personalized PDF certificates and preparing their emails. Import a PNG template and a CSV roster or reviewed JSON manifest. Review each certificate and its email, then simulate delivery or send the approved batch through Gmail. Each email includes the recipient's PDF.

## Install or upgrade

Download `AutomationDesk.exe` for Windows x64 from the release page. Python is bundled. Verify its SHA-256 against `SHA256SUMS.txt` when the release includes it, then open the executable. It runs locally and opens your browser. The standalone app stores its data under `%LOCALAPPDATA%\Automation Desk`. [Windows downloads](https://github.com/justahmed06/automation-desk/releases/latest) · [Installation and upgrade guide](docs/installation.md)

To upgrade a portable workspace, close the app and back up `desk.db`, `output\`, `credentials\` and your rosters. Keep the previous executable. Replace `dist\AutomationDesk.exe` and open `Launch Packaged Automation Desk.bat` beside the existing database. [Rollback steps](docs/installation.md#upgrade-an-existing-installation)

## Workflow

1. **Import** a PNG template and roster. For CSV, map the name, student ID, program and explicit email columns you have. IDs retain leading zeros. Set the event sender, optional Cc, subject, body and address rule.
2. **Review** the PDF and email together. Adjust name placement, or edit a participant and save to regenerate their artifacts.
3. **Roster** provides six offline IRM 2.0 workflows. Correct data, add participants, find duplicates, filter and sort, normalize data, or archive participants. Mutations show a before-and-after preview and require approval. Stale previews are rejected, and the latest eligible change can be undone. Filtering and sorting in the Roster UI affect the current view. [Roster management guide](docs/intelligent-roster-engine.md)
4. **Send** simulates delivery locally or sends through a verified Gmail account. Approval binds the recipient, headers, body and attachment. A relevant edit invalidates the affected approval. The app preserves live delivery history and skips a record already marked sent. Check the sender's Gmail Sent folder for entries that need reconciliation before taking any further delivery action.

## Optional local Qwen

In **Review**, Qwen can propose a correction from one pasted organizer note. It uses `qwen-json-extractor:latest` through Ollama at `http://localhost:11434`. Conflicting names and IDs require clarification. A matching proposal can fill only the selected participant's form, and saving is a separate step. The deterministic Roster workflows, manual edits and simulated delivery work without Ollama. [Local Qwen setup](docs/installation.md#optional-local-qwen)

## Optional Gmail

Choose **Connect Gmail** and complete Google's consent screen. The verified Google email must match the event sender. Automation Desk checks identity using `openid` and `userinfo.email` and sends approved messages with `gmail.send`. A build with the publisher's Desktop OAuth client still requires each sender's consent. While that project is in External Testing, its client is limited to configured test accounts. Public Gmail onboarding depends on Google's verification and account policies. The latest live Gmail smoke test for v0.2.0 was deferred. [Gmail setup and troubleshooting](docs/installation.md#optional-gmail) · [Privacy policy](https://justahmed06.github.io/automation-desk/privacy.html)

## Run or build from source

From PowerShell in this folder, install dependencies with `python -m pip install -r requirements.txt`. Open `Launch Automation Desk.bat` or run `python main.py` and visit `http://127.0.0.1:8765`. Run `& '.\Launch Automation Desk.bat' --create-shortcut` to create the desktop shortcut.

To build on Windows x64, install PyInstaller and run `& '.\Build Windows EXE.ps1'`. It writes `dist\AutomationDesk.exe`. Use `-OAuthClientPath <path>` to include an approved Google **Desktop app** client configuration. Keep authorization tokens, local databases, rosters and generated artifacts out of the package. [Build details](docs/installation.md#build-from-source)

Install `httpx` for the offline Python tests, then run `python -m unittest discover -s tests -v`. On Windows with Node 22+ and Chrome, run `node tests/test_roster_browser.mjs` for browser regressions, or pass an isolated executable path to test the package.

[Official website](https://justahmed06.github.io/automation-desk/) · [v0.2.0 release notes](docs/release-notes-v0.2.0.md) · [MIT license](LICENSE)

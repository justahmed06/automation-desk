<img src="assets/automation-desk.png" alt="Automation Desk icon" width="88">

# Automation Desk

**Automation Desk generates personalized certificates and prepares their emails in one workflow.** Upload a PNG template and a CSV or JSON roster. The app adds each person's name to the template and attaches the resulting PDF to a separate email. Review each PDF and email before simulating delivery or sending the approved batch through Gmail. Every email includes its personalized PDF.

## Windows executable

Download and run `AutomationDesk.exe` on Windows x64. The executable opens the app in your browser and stores your data under `%LOCALAPPDATA%\Automation Desk`. Keep its console open while using the app.

Python is bundled. To use the optional correction suggestions, run Ollama with the configured `qwen-json-extractor:latest` model.

To use the packaged app with an existing workspace, place it at `dist\AutomationDesk.exe` and run `Launch Packaged Automation Desk.bat` from the workspace containing `desk.db`. When moving a workspace, keep `desk.db`, `output\`, and `credentials\` together. Close the app before copying them.

For live sending, choose **Connect Gmail** and complete Google's consent screen. Builds without the publisher's OAuth configuration need a Google Desktop OAuth file at `%LOCALAPPDATA%\Automation Desk\credentials\credentials.json`. Each organizer authorizes their own Gmail account. Use **Switch Gmail account** to choose a different sender or reconnect after access expires or is revoked.

## Run from source

From PowerShell in this folder, install dependencies with `python -m pip install -r requirements.txt`. Open `Launch Automation Desk.bat` or run `python main.py` and visit http://127.0.0.1:8765 in your browser.

To create a shortcut with the Automation Desk icon, run `& '.\Launch Automation Desk.bat' --create-shortcut` from PowerShell. Open `Automation Desk.lnk` to launch the app.

1. **Import** a PNG template and a CSV roster or reviewed JSON manifest. Map CSV columns to participant name, student ID, program, and explicit email. Configure the sender, optional Cc, subject, body, and address rule.
2. **Review** the PDF and email together. Adjust name placement or correct recipient details before approving.
3. **Roster** opens offline tools for correction, bulk additions, duplicate checks, temporary filtering and sorting, normalization, and archival. Select participants, preview the changes, and approve them. Use **Undo last roster change** for the latest eligible revision.
4. **Send** in simulated mode to check the workflow. For live Gmail delivery from source, create a Google Cloud Desktop OAuth client with the Gmail API enabled, save its client configuration as `credentials/credentials.json`, and use **Connect Gmail**. The account must match the event sender.

Automation Desk uses Google's OpenID email identity to check that your verified email matches the event sender and uses `gmail.send` to send approved batches. It requires fresh consent when upgrading from the old Gmail mailbox grant. To remove that previous grant, revoke Automation Desk in your [Google Account connections](https://myaccount.google.com/connections) before reconnecting. For any delivery marked **Needs Reconciliation**, check the sender's Gmail Sent folder manually. [Privacy policy](https://justahmed06.github.io/automation-desk/privacy.html)

For a demo, use fictional roster entries and template artwork. A live Gmail demo should go only to an inbox you control. Generated PDFs and email previews go under `output/`. The SQLite database, OAuth files, generated output, and original event verification scripts stay local.

To build the executable on Windows x64, install the requirements and PyInstaller, then run `& '.\Build Windows EXE.ps1'` from PowerShell. The build writes `dist\AutomationDesk.exe`.

To build with Gmail onboarding, pass the publisher's **Desktop app** client JSON to `-OAuthClientPath <path>`. The build packages only the Desktop OAuth client fields. Each organizer's authorization is stored locally in `credentials/token-send.json`, alongside any legacy `credentials/token.json`. Keep both token files out of the distribution. A project in **Testing** permits the configured test accounts. Complete Google's verification for `gmail.send` before distributing the build for general use. [Google Auth Platform verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification)

Install `httpx` for the offline HTTP tests, then run `python -m unittest discover -s tests -v`. See [roster management](docs/intelligent-roster-engine.md) for the roster workflows and their limits.

Run the narrow-screen roster regressions with `node tests/test_roster_browser.mjs` on Windows with Node 22+ and Chrome. Pass an isolated QA executable path as the optional argument to check that package.

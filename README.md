<img src="assets/automation-desk.png" alt="Automation Desk icon" width="88">

# Automation Desk

**Automation Desk generates personalized certificates and prepares their emails in one workflow.** Upload a PNG template and a CSV or JSON roster. The app adds each person's name to the template and attaches the resulting PDF to a separate email. Review each PDF and email before simulating delivery or sending the approved batch through Gmail. Every email includes its personalized PDF.

## Windows executable

Download and run `AutomationDesk.exe` on Windows x64. The executable opens the app in your browser and stores your data under `%LOCALAPPDATA%\Automation Desk`. Keep its console open while using the app.

Python is bundled. To use the optional correction suggestions, run Ollama with the configured `qwen-json-extractor:latest` model.

For live sending, choose **Connect Gmail** and complete Google's consent screen. Builds without the publisher's OAuth configuration need a Google Desktop OAuth file at `%LOCALAPPDATA%\Automation Desk\credentials\credentials.json`. Each organizer authorizes their own Gmail account. Use **Switch Gmail account** to choose a different sender.

## Run from source

From PowerShell in this folder, install dependencies with `python -m pip install -r requirements.txt`. Open `Launch Automation Desk.bat` or run `python main.py` and visit http://127.0.0.1:8765 in your browser.

To create a shortcut with the Automation Desk icon, run `& '.\Launch Automation Desk.bat' --create-shortcut` from PowerShell. Open `Automation Desk.lnk` to launch the app.

1. **Import** a PNG template and a CSV roster or reviewed JSON manifest. Map CSV columns to participant name, student ID, program, and explicit email. Configure the sender, optional Cc, subject, body, and address rule.
2. **Review** the PDF and email together. Adjust name placement or correct recipient details before approving.
3. **Send** in simulated mode to check the workflow. For live Gmail delivery from source, create a Google Cloud Desktop OAuth client with the Gmail API enabled, save its client configuration as `credentials/credentials.json`, and use **Connect Gmail**. The account must match the event sender.

Automation Desk requests your Google email address and permission to send mail. For any delivery marked **Needs Reconciliation**, check the sender's Gmail Sent folder manually.

For a demo, use fictional roster entries and template artwork. A live Gmail demo should go only to an inbox you control. Generated PDFs and email previews go under `output/`. The SQLite database, OAuth files, generated output, and original event verification scripts stay local.

To build the executable on Windows x64, install the requirements and PyInstaller, then run `& '.\Build Windows EXE.ps1'` from PowerShell. The build writes `dist\AutomationDesk.exe`.

For a public build with Gmail onboarding, configure a separate production project in [Google Auth Platform](https://developers.google.com/identity/protocols/oauth2/production-readiness/policy-compliance), enable the Gmail API, and obtain approval to use `gmail.send` with basic Google identity. Download the **Desktop app** client configuration as `gmail-oauth-client.json`, then pass it to the build with `-OAuthClientPath <path>`. Each organizer's authorization is stored locally in `token-send.json`. Personal and testing credentials should stay out of the distribution.

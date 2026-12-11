# Install Automation Desk on Windows

## New installation

1. Download `AutomationDesk.exe` from the latest public release. Python is bundled in the Windows x64 executable. [Windows downloads](https://github.com/justahmed06/automation-desk/releases/latest)
2. Download `SHA256SUMS.txt` if it is listed with the same release. In PowerShell, run `Get-FileHash -Algorithm SHA256 -LiteralPath '.\AutomationDesk.exe'` and compare the hash with the `AutomationDesk.exe` line in the checksum file. The executable is unsigned, so Windows may show a publisher warning.
3. Open `AutomationDesk.exe`. It starts a loopback server and opens the app in your browser. Keep the console open while using the app. The standalone data directory is `%LOCALAPPDATA%\Automation Desk`.
4. Import a PNG template and a CSV roster or reviewed JSON manifest. Use **Simulated** in the Send tab to exercise approval and delivery tracking locally.

## Upgrade an existing installation

1. Close Automation Desk so the database and output files can be copied together. Back up the entire workspace or app data directory, including `desk.db`, `output\`, `credentials\` and any local rosters. Preserve any SQLite sidecar files present in the backup. Keep the current executable as a rollback copy.
2. For standalone use, replace the previous downloaded executable and launch the replacement the same way. It uses the same default app data directory. For a portable workspace, replace `dist\AutomationDesk.exe` and use `Launch Packaged Automation Desk.bat` beside `desk.db`. The portable launcher selects the workspace's database, outputs and credentials.
3. Check that the event switcher, an existing PDF and its email preview open.

To roll back, close the app and restore the previous executable. If the older build cannot open the current workspace, use a **copy** of the matching pre-upgrade workspace backup. Keep the newer workspace and its delivery records intact.

## Optional local Qwen

For organizer-note suggestions, install Ollama and start its local service at `http://localhost:11434`. Automation Desk expects `qwen-json-extractor:latest`. If that tag is already installed, use it as-is. [Ollama for Windows](https://docs.ollama.com/windows)

The tested model is the original Qwen3-1.7B Q4_K_M hackathon purchase-request extractor, used with Automation Desk's roster correction prompt and validation. Its GGUF is a separate download of about 1.11 GB. [Original GGUF](https://huggingface.co/justahmed06/qwen3-1.7b-purchase-extractor-gguf/tree/main)

For a new setup, save `Qwen3-1.7B.Q4_K_M.gguf` with a `Modelfile` in the same folder. [Ollama GGUF import reference](https://docs.ollama.com/modelfile#build-from-a-gguf-model)

```text
FROM ./Qwen3-1.7B.Q4_K_M.gguf
PARAMETER num_ctx 2048
PARAMETER temperature 0
```

```powershell
ollama create qwen-json-extractor:latest -f .\Modelfile
ollama list
```

In **Review**, select one participant, paste a short correction note and request a proposal. Review the match before applying it to the form and saving. An ambiguous note may require clarification or a manual edit. This feature accepts pasted text and handles individual proposals. Use **Roster** for bulk changes.

## Optional Gmail

The publisher build includes a Google Desktop OAuth client configuration. In **Send**, choose **Connect Gmail** and authorize the exact account set as the event sender. The publisher client in External Testing is limited to its configured test accounts. Managed Workspace accounts can also be subject to administrator policy. Broad public onboarding depends on Google's verification for `gmail.send`. Manual review and simulation work without a Gmail connection. [Google sensitive-scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification)

For a build or source checkout without a bundled client, enable the Gmail API in a Google Cloud project you administer, create a **Desktop app** OAuth client, and save its configuration as `credentials.json` in the app's `credentials` directory. The standalone executable uses `%LOCALAPPDATA%\Automation Desk\credentials\credentials.json`. A portable workspace or source checkout uses `credentials\credentials.json` in that workspace. Your Google Cloud project governs consent and account eligibility.

Use **Switch Gmail account** to reconnect or choose a different sender. Upgrades from older mailbox-reading grants require fresh consent with the current scopes. If Google returns the older scope set, revoke the old grant in your Google Account and reconnect. Authorization for the current build is saved to `credentials\token-send.json`. Keep the token local and out of backups you share. [Google Account connections](https://myaccount.google.com/connections) · [Privacy policy](https://justahmed06.github.io/automation-desk/privacy.html)

Review the recipient, body and PDF before binding approval for **Live Gmail**. Sending requires separate confirmation. For **Needs Reconciliation**, check the sender's Gmail Sent folder before any further delivery attempt. The latest v0.2.0 live Gmail smoke test was deferred.

## Build from source

From PowerShell at the repository root, install Python dependencies and PyInstaller.

```powershell
python -m pip install -r requirements.txt
python -m pip install pyinstaller
& '.\Build Windows EXE.ps1'
```

The build writes `dist\AutomationDesk.exe`. Pass `-OAuthClientPath` with a Desktop app client JSON to include the onboarding configuration. Keep user tokens, private rosters, databases and generated material out of the distributable.

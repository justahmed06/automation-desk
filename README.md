# Automation Desk

Automation Desk is a local Windows app for generating personalized event certificates and preparing one email per participant. Import a roster and certificate template, review the generated PDFs and emails, then choose simulated delivery or send through a verified Gmail account.

## Run locally

From PowerShell in this folder, install dependencies with `python -m pip install -r requirements.txt`. Open `Launch Automation Desk.bat` or run `python main.py` and visit http://127.0.0.1:8765 in your browser.

1. **Import** a PNG template and a CSV roster or reviewed JSON manifest. Map CSV columns to participant name, student ID, program, and explicit email. Configure the sender, optional Cc, subject, body, and address rule.
2. **Review** the PDF and email together. Adjust name placement or correct recipient details before approving.
3. **Send** in simulated mode to check the workflow. For live Gmail delivery, create a Google Cloud Desktop OAuth client with the Gmail API enabled, save its client configuration as `credentials/credentials.json`, and use **Verify Gmail account**. The account must match the event sender.

For a demo, use fictional roster entries and template artwork. A live Gmail demo should go only to an inbox you control. Generated PDFs and email previews go under `output/`. The SQLite database, OAuth files, generated output, and original event verification scripts stay local.

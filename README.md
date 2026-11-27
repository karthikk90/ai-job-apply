# JobPilot

JobPilot is a local Flask app for finding public remote job listings and comparing them with resume keywords. It helps organize a job search; it does not submit applications automatically.

## Features

- Search Remotive listings for DevOps, platform, and integration roles, or search for a role of your choice.
- Compare listing keywords with local resumes and display a match score.
- Save your name and email and optionally upload a fallback PDF, TXT, or Markdown resume.
- Review a listing and open the employer's application page yourself.
- Open a separate IITJobs search in your browser.
- Refresh target-role listings in the background every two hours while the app is running.

## Requirements

- Python 3.10 or later
- Internet access to retrieve public listings from Remotive

## Run locally

From the project directory, create and activate a virtual environment, then install the dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

On macOS or Linux, activate the environment with:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Set credentials in the current terminal session, then start the app. In PowerShell:

```powershell
$env:APP_USERNAME = Read-Host "App username"
$secret = Read-Host "App password" -AsSecureString
$env:APP_PASSWORD = [System.Net.NetworkCredential]::new("", $secret).Password
python app.py
```

On macOS or Linux:

```sh
export APP_USERNAME=your-app-user
read -rsp "App password: " APP_PASSWORD; echo
export APP_PASSWORD
python app.py
```

Open [](http://127.0.0.1:5000) in your browser. Search for listings from the page; the background refresh runs every two hours after the app starts.

## Resumes and local data

For resume-based matching, the app expects an engineer PDF and a manager Word document at the paths configured in `app.py`. Keep these files in the local `resumes/` directory, which is excluded from Git. If either file is absent, its role category will not have that resume's text available for matching.

The SQLite database (`jobpilot.db`) and uploaded fallback resumes (`uploads/`) are also stored locally and excluded from Git. The app creates the database and upload directory as needed. Back up any data you want to keep before removing them.

## Privacy and deployment

Resume text is used locally for matching and is not sent to Remotive by the app; searches do request listing data from Remotive. Treat resumes, profile details, and the database as sensitive. All non-static routes require HTTP Basic Auth using `APP_USERNAME` and `APP_PASSWORD`; the app returns an error if either is unset. Use a strong, unique password. Basic Auth does not encrypt traffic, and the built-in Flask server is for local development only. Debug mode is disabled. For remote access, use a production WSGI server behind HTTPS; never expose this app over plain HTTP.

# The Literary Bloom – Your English Growth Journal

A Flask + MySQL English-learning web application with individual accounts, vocabulary tracking, comprehension quizzes, an essay library, and data-driven progress charts.

## Requirements
- Python 3.10+
- MySQL 8.0+ (or MariaDB 10.5+) running locally or remotely
- Internet connection for Chart.js (loaded from CDN) and Google Fonts (optional)

## MySQL setup
1. Make sure MySQL is running and you can log in (e.g. `mysql -u root -p`).
2. Copy `.env.example` to `.env` and set `MYSQL_USER`, `MYSQL_PASSWORD`, etc.
3. Start the app. It creates the `wordly` database and all tables automatically.
   (Optional: you can create them yourself with `mysql -u root -p < schema.sql`.)

## Run in VS Code

### Windows (PowerShell)
```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

If PowerShell blocks activation, run:
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000

### macOS / Linux
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

## First use
Register an account. The app creates its MySQL tables (database `wordly`) and seeds the original comprehension and essay library automatically. Sample content is available to every user, but it is not counted as completed until the user completes it.

## Main features
- Secure password hashing and session-based authentication
- User-specific vocabulary, essay favourites, reading history and quiz attempts
- Vocabulary status/category management
- Original comprehension passages and multiple-choice quizzes
- 100 original essay entries generated from curated topic templates
- Weekly/monthly/yearly dashboard filters and charts based on real database activity
- Weekly progress report and streak calculation
- Responsive pastel yellow/pink interface

## Notes
- This is a local development project. Before public deployment, set a strong `SECRET_KEY` environment variable, enable HTTPS, configure production hosting, and add rate limiting / email verification.
- Data is stored in MySQL. Back it up regularly with `mysqldump -u root -p wordly > backup.sql`.

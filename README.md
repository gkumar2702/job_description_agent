# JD Agent

Turns a job description into interview preparation. It runs on your own computer, with a web page at `http://localhost:8020`.

![The questions of an example job](docs/questions.png)

You give it a job description. It gives you:

| | |
|---|---|
| **Details** | Company, role, location, work mode, experience, salary and requirements. Each one shows the words it came from. What the text doesn't say stays empty |
| **Questions** | 10 to 50 questions for the interview rounds you choose, each with a hint, an answer, the points an interviewer looks for and the requirement it covers |
| **Practice** | You type an answer. It is marked against the interviewer's points, and weak questions come back first |
| **Company** | How the company interviews and recent news, with links to the sources |
| **Resume** | Which requirements your resume shows, partly shows or misses, with the line from your resume |
| **Export** | The whole guide as Markdown or PDF |

![A marked practice answer](docs/practice.png)

A job can be pasted, uploaded (PDF, Word, text, `.eml`) or picked from Gmail.

## Set up

You need a Mac, Python 3.12 or newer, and [Claude Code](https://code.claude.com/docs/en/overview) signed in. The app asks Claude through the `claude` command, so there is no API key. The calls count towards the usage limit of your Claude plan.

```bash
git clone https://github.com/gkumar2702/job_description_agent.git
cd job_description_agent
python3.12 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/jd-agent start
```

It also starts on Linux, but Python answers are not run there, because the sandbox is part of macOS.

### Gmail (optional)

The app can only read email. It can't send, change or delete any.

1. In [Google Cloud](https://console.cloud.google.com/), create a project and enable the Gmail API.
2. Set up the consent screen and add yourself as a test user.
3. Create an [OAuth client](https://console.cloud.google.com/auth/clients) of the type "Desktop app" and download its file.
4. Save the file as `~/.jd-agent/google_client.json`.
5. Run `.venv/bin/jd-agent gmail-login` and sign in.

While the Google project is in testing mode, Google ends the sign-in after 7 days. Run the last command again then. `jd-agent gmail-logout` deletes the sign-in from your computer.

## How answers are checked

- **Details:** code looks up every quote in the job description. A detail without a real quote is left out.
- **Code:** SQL answers run in an in-memory SQLite database. Python answers run in the macOS sandbox without network or access to your files. They are labelled "tested", or "not tested" with the reason. An answer that fails is corrected once, then dropped.
- **Questions:** a second Claude call reads every question and rejects wrong, vague or unanswerable ones.
- **Company research:** only links that the search really returned are kept.
- **Failures:** if Claude can't answer, the page says why. There are no built-in replacement questions.

Answers can still be wrong. Check anything you plan to say in an interview.

## Your data

- Jobs, answers, your resume and the Google sign-in are saved in `~/.jd-agent`, readable only by your user account. Delete that folder to remove everything.
- Job descriptions, your practice answers and your resume are sent to Claude. Web searches contain only the company name and the role.
- The page is available only on this computer. It has no password, so other people who are logged in to the same computer could open it while the app runs.
- Text from emails and files is treated as untrusted. Claude gets no tools while it reads them.

## Limits

- Scanned PDFs without text can't be read.
- Python answers use the standard library. Answers that need pandas or numpy are not run.
- SQL answers use SQLite, which differs from other databases, mainly in date functions.
- 30 questions take about 3 minutes.

## Development

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/python tests/demo.py --port 8031   # the page with invented data, without Claude
```

| File in `jd_agent/` | Task |
|---|---|
| `reader.py`, `gmail.py` | files and emails to plain text |
| `extract.py` | text to checked details |
| `questions.py`, `code_check.py` | questions, second check, running code |
| `practice.py`, `resume.py`, `research.py` | marking, resume match, company research |
| `export.py` | Markdown and PDF |
| `llm.py` | calls to the `claude` command |
| `store.py`, `tasks.py` | SQLite storage, background work |
| `api.py`, `cli.py`, `static/` | web server, commands, page |

Settings are listed in [env.example](env.example).

## Licence

[MIT](LICENSE)

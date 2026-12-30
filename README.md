<img src="jd_agent/static/icon.svg" alt="" width="72">

# JD Agent

Turns a job description into interview preparation. It runs on your own computer, with a web page at `http://localhost:8020`.

![The overview of an example job](docs/overview.png)

You give it a job description. It gives you:

| | |
|---|---|
| **Overview** | The next step, how ready you are for each round, your weak questions, and which requirements have no question or are missing from your resume |
| **Details** | Company, role, location, work mode, experience, salary and requirements. Each one shows the words it came from. What the text doesn't say stays empty |
| **Questions** | 10 to 50 questions for the interview rounds you choose, each with a hint, an answer, the points an interviewer looks for and the requirement it covers |
| **Practice** | You type an answer. It is marked against the interviewer's points, and weak questions come back first |
| **Company** | How the company interviews and recent news, with links to the sources |
| **Resume** | Which requirements your resume shows, partly shows or misses, with the line from your resume |
| **Export** | The whole guide as Markdown or PDF |

The pictures show invented data.

## How to use it

1. **Add a job.** Paste the text, choose a file (PDF, Word, text, `.eml`) or pick an email from Gmail.
2. **Check the details.** They are next to the job description, with the source words marked. Correct what is wrong and add your interview rounds with their dates.
3. **Write questions** for the rounds you expect. Search them, or filter by round, difficulty and how well you knew them.

   ![The question list with one open question](docs/questions.png)

4. **Add your resume** and compare it with the job. One resume is used for all jobs.
5. **Practise** all questions, one round, or only the weak or unanswered ones, and choose how many. For SQL and Python, **Run** runs your code on the given data and compares the result with the model answer before you submit. It also warns when PostgreSQL would reject a query that SQLite accepts. Each answer gets a score, the points you covered and missed, and a model answer.

   ![A marked practice answer](docs/practice.png)

6. **After a round,** choose passed, waiting or rejected, and add the questions you were asked. Claude completes them and writes answers. The next step then follows the next round.
7. **Export** the guide as Markdown or PDF.

When a second email about a job arrives, add it to that job. The app recognises the company, and Claude looks for an interview date. You decide whether to take it over.

The Jobs page shows the days to each interview and the next step for each job. The page has a light and a dark look and works in a narrow window.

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

The app only searches and reads email. It never sends, changes or deletes any.

The app uses the Gmail connection of your Claude account. If you have none yet, connect Gmail once at [claude.ai](https://claude.ai/customize/connectors). Nothing else is needed.

- `claude` searches or opens an email, and the app takes the text from Gmail's own reply. Claude is allowed to search and read only, and is stopped as soon as the reply is there.
- Claude sees the emails that are listed or opened. Each search uses a little of your Claude plan and takes about 7 seconds.
- Attached files are not read this way. Download them and choose the file.

**Another way: sign in to Google directly.** This is faster and reads attached files, but needs a Google Cloud project. The app uses it when you are signed in.

1. In [Google Cloud](https://console.cloud.google.com/), create a project and enable the Gmail API.
2. Set up the consent screen and add yourself as a test user.
3. Create an [OAuth client](https://console.cloud.google.com/auth/clients) of the type "Desktop app" and download its file.
4. Save the file as `~/.jd-agent/google_client.json`.
5. Run `.venv/bin/jd-agent gmail-login` and sign in.

While the Google project is in testing mode, Google ends the sign-in after 7 days. Run the last command again then. `jd-agent gmail-logout` deletes the sign-in from your computer.

## How answers are checked

- **Details:** code looks up every quote in the job description. A detail without a real quote is left out.
- **Code:** SQL answers run in an in-memory SQLite database. Python answers run in the macOS sandbox without network or access to your files. They are labelled "tested", or "not tested" with the reason. An answer that fails is corrected once, then dropped. Your own code in practice runs the same way, and Claude gets the real result when it marks your answer.
- **Questions:** a second Claude call reads every question and rejects wrong, vague or unanswerable ones.
- **Company research:** only links that the search really returned are kept.
- **Failures:** if Claude can't answer, the page says why. There are no built-in replacement questions.

Answers can still be wrong. Check anything you plan to say in an interview.

## Your data

- Jobs, answers (also unfinished ones), your resume and the Google sign-in are saved in `~/.jd-agent`, readable only by your user account. Delete that folder to remove everything.
- The app copies the database once a day to `~/.jd-agent/backups` and keeps the last 7 copies. What you delete stays in these copies until they are replaced. To go back to one, stop the app and copy it over `~/.jd-agent/jobs.db`.
- Job descriptions, your practice answers and your resume are sent to Claude. Web searches contain only the company name and the role.
- The page is available only on this computer. It has no password, so other people who are logged in to the same computer could open it while the app runs.
- Text from emails and files is treated as untrusted. Claude gets no tools while it reads them.

## Limits

- Scanned PDFs without text can't be read.
- Python code can use the standard library, pandas and numpy. Code that needs other packages is not run.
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
| `reader.py` | files and emails to plain text |
| `mailbox.py`, `gmail.py` | job emails through Claude's Gmail connection, or directly from Google |
| `extract.py`, `invite.py` | text to checked details, interview dates in later emails |
| `questions.py`, `code_check.py` | questions, second check, running code |
| `try_code.py`, `sql_notes.py` | running and comparing the user's code, SQL that PostgreSQL would reject |
| `practice.py`, `resume.py`, `research.py` | marking, resume match, company research |
| `export.py` | Markdown and PDF |
| `llm.py` | calls to the `claude` command |
| `store.py`, `tasks.py` | SQLite storage, background work |
| `api.py`, `cli.py` | web server, commands |
| `static/` | the page: plain HTML, CSS and JavaScript without a build step |

Settings are listed in [env.example](env.example).

## Licence

[MIT](LICENSE)

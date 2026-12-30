# Substitute Teacher job alerts (free, always on)

Every 6 hours this checks Indeed for new postings in **Illinois, outside the city of Chicago**, that contain the exact phrase **"Substitute Teacher"**. It sends a push notification to your phone for each new one. Tap the notification to open the job.

It runs on GitHub's free servers, so your computer doesn't need to be on. Notifications come through the free **ntfy** app, which doesn't need an account.

---

## Setup (one time)

### 1. Get the ntfy app on your phone
1. Install **ntfy** from the App Store or Google Play.
2. Tap **+** and type a long, hard-to-guess topic name. Leave **Use another server** off, then tap **Subscribe**.
3. Allow notifications when your phone asks.

### 2. Create the repository on GitHub
1. Go to github.com, click **+** at the top right, then **New repository**.
2. **Repository name:** `sub-alerts`. Leave **Public** selected and **Add README** off.
3. Click **Create repository**.

### 3. Upload the script
1. On the new page, click **uploading an existing file**.
2. Drag in **`monitor.py`** and **`README.md`**, then click **Commit changes**.

### 4. Save your ntfy topic as a "secret"
A secret is a private setting stored in your repository. The script can read it, but nobody visiting your page can see it. This keeps your topic name private, so strangers can't read your alerts or send you fake ones.

1. On the repository page, click **Settings**. It's the last tab in the row that starts with Code, Issues, Pull requests.
2. In the left sidebar, click **Secrets and variables**, then **Actions** underneath it.
3. Click the green **New repository secret** button.
4. **Name:** type exactly `NTFY_TOPIC` (all capitals, with the underscore).
5. **Secret:** type your topic name exactly as it appears in the ntfy app.
6. Click **Add secret**.

### 5. Add the schedule (the "workflow")
1. Click the **Actions** tab at the top of the repository.
2. Click the blue link **set up a workflow yourself**. An editor opens with a little code already in it.
3. Select everything in the editor (Ctrl+A on Windows, Cmd+A on a Mac) and delete it.
4. Open **`job-alert.yml`** on your computer with Notepad or TextEdit. Copy all of it and paste it into the editor.
5. Click the green **Commit changes…** button at the top right, then **Commit changes** again in the box that pops up.

### 6. Test it
1. Click the **Actions** tab, then **Substitute Teacher Alerts** in the left list.
2. Click **Run workflow** on the right, then the green **Run workflow** button.
3. Wait about 1–3 minutes. Your phone should get **"Job monitor is live"**.
   - A yellow dot means the run is still going. A green ✓ means it worked. A red ❌ means something went wrong; see "If nothing arrives" below.

That's it. It now runs about 6 AM, noon, 6 PM and midnight (Central time), every day.

---

## What you'll get
| Notification | Meaning |
|---|---|
| 🏫 **Substitute Teacher** with the district, city and pay | A new posting. Tap it to open it on Indeed. |
| 🏫 **+N more new posting(s)** | More than 15 new postings showed up at once. Tap it to see the rest on Indeed. |
| 👀 **Still watching** (once a day, silent) | Proof it's running, plus how many new postings came in during the last 24 hours. |
| ⚠️ **Having trouble** | Two checks in a row (about 12 hours) couldn't reach Indeed. You'll get a ✅ message when it recovers. |

## Changing settings
In the repository, open the `.github/workflows` folder and click the workflow file. Click the ✏️ pencil icon, edit the **YOUR SETTINGS** block, then commit.
- **Include Chicago too:** change `EXCLUDE_CITIES: "Chicago"` to `EXCLUDE_CITIES: ""`
- **Fewer, closer matches:** `TITLE_ONLY: "true"` only alerts when the phrase is in the job title, not just somewhere in the description.
- **More phrases:** `SEARCH_PHRASES: "Substitute Teacher; Guest Teacher"`
- **No daily check-in:** `HEARTBEAT_HOUR: "off"`

When you change the search, you'll get a new "Job monitor is live" message. Postings that are already up won't flood your phone.

**To pause:** go to Actions, then Substitute Teacher Alerts, then the **⋯** menu, then **Disable workflow**.

## Good to know
- **Only the city of Chicago is skipped.** Suburbs like Chicago Heights, Chicago Ridge, Evanston and Naperville are still included.
- **Timing:** GitHub sometimes starts scheduled runs a little late when its servers are busy. A new job reaches you within about 6 hours of being posted.
- **Public vs. private:** your topic name stays hidden either way. In a public repository, your settings and the list of job IDs already sent are visible to anyone who looks. On this 6-hour schedule, a **Private** repository also stays free. To switch, go to Settings, then General, then scroll to **Change repository visibility**.
- **Indeed:** this uses the open-source JobSpy library to read Indeed's search results. Indeed's terms don't allow automated access, and Indeed can change its site at any time. If that happens, you'll get the ⚠️ alert. The workflow installs the newest compatible version of JobSpy on every run, so fixes show up on their own once the library is updated.

## If nothing arrives
1. Open **Actions** and click the latest run, then click **check** to see its log. The error is usually near the bottom in red.
2. **"No notification channel set":** the `NTFY_TOPIC` secret is missing, or its name is misspelled.
3. **"Update seen jobs" fails with "permission denied":** go to **Settings**, then **Actions**, then **General**, then **Workflow permissions**. Choose **Read and write permissions**, then click **Save**.
4. **Runs show a green ✓ but your phone stays silent:** check that the topic name in the ntfy app matches the secret exactly, letter for letter. Also check that notifications are allowed for ntfy in your phone's settings.

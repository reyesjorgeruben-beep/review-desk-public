# Review Desk

Review a pull request by behavior, trace the code behind it and return to the same report after a fix. The report opens directly in a browser. Python 3.12 and Git are the only requirements for local comparisons. Live synchronization also uses an authenticated GitHub CLI and Git credentials for private fetches.

## Start a review

Clone Review Desk once. Run `git pull --ff-only` inside that checkout to update the framework. Local comparisons work without GitHub or Codex.

### Accounts and privacy

Each reviewer runs this tool on their own computer. There is no hosted model proxy or bundled account. For live PRs, install GitHub CLI and sign in with `gh auth login`. For the Windows terminal button, install Codex CLI, make sure `codex.exe` is on PATH and sign in with your own account. Check `gh auth status` and `codex login status` locally. The desktop app alone may not expose the CLI. You can also paste the prepared request into your own Codex desktop app.

Model calls use the credentials and quota configured on the machine running Codex. Check environment overrides, particularly on shared computers. A Codex session can send code and feedback to the configured provider. Only launch it for trusted checkouts and material you may share. Keep credentials, review folders and launcher URLs private. Never publish generated reports or progress exports.

Open the Review Desk checkout in Codex to use the included `$review-desk` skill. Point it at a separate local checkout of the code being reviewed. From another project, provide the full path to this checkout’s `.agents/skills/review-desk/SKILL.md`, or link that skill directory into your user skills directory and keep the original checkout. Cloning the project alone does not install a global skill. See the [Codex skills guide](https://developers.openai.com/codex/skills/).

From this project directory, point to an existing checkout. Change the PR number and output directory for each review.

```powershell
python review.py --repo "C:\code\my-project" --pr 42 --sync --out ".reviews/my-project-42"
```

Open `.reviews/my-project-42/index.html`. Run the same command after another push and refresh the page. A different head or merge base creates a round. A repeated comparison updates the current round in place. Existing rounds are snapshots. The first run captures the current PR, so earlier revisions have to be supplied explicitly to reconstruct older rounds.

For offline use, compare commits that are already available locally.

```powershell
python review.py --repo "C:\code\my-project" --base origin/main --head HEAD --pr 42 --out ".reviews/my-project-42"
```

Omit `--pr` for a local branch comparison. The generator infers the GitHub slug from origin. Supply `--github owner/repo` if needed. No checkout, push or GitHub write occurs. Live sync reads metadata and inline comments and can fetch missing objects. Local comparisons never fetch. To refresh only the GitHub comments on a pinned comparison use `--sync-comments`. To supply captured inline comments use `--comments comments.json` with a GitHub review-comments JSON array.

## Continue from review comments

Open **Conversation** beside **What to check** to see a block's inline GitHub discussions and local follow-ups through the selected round. Use **Review block** in Feedback for removed symbols. The number counts threads. GitHub replies appear after sync. Local Codex responses appear after refreshing the SQLite tab and stay out of portable HTML. A green check links to the verified revision reported by the agent. Reading a block and making an unrelated edit never create a check. Earlier chats are not automatically imported.

The continue-pr skill saves answers with `--answer TICKET "text"` and verified changes with `--fixed TICKET` on the feedback command with `--verified-head SHA`. Use inline tickets from the scanner or note tickets from `--shared`. Keep `feedback.local.json` private alongside the SQLite file.

On Windows with Codex CLI installed, start the viewer with the target checkout specified.

```powershell
python review.py --out ".reviews/my-project-42" --repo "C:\code\my-project" --serve --open
```

In the latest GitHub round, click **Continue in Codex**. The terminal shows the request before starting Codex. Choose a row and press Enter.

| Scope | Default approvals | Automatic approval review |
| --- | --- | --- |
| Local fixes and tests only | Enter | `auto` |
| Also push verified fixes and refresh this review | `push` | `auto push` |

Use `auto push intelligent` to choose the model before starting Codex, or `auto intelligent` for local work. Python checks pending GitHub feedback and queued SQLite questions without calling a model. An empty queue or failed scan stops the launch. The selected agent rechecks live tickets before acting.

| Highest workload detected | Preset |
|---|---|
| Explanations, typos, docs and simple renames | luna |
| Routine changes or unclear requests | sol |
| Architecture, refactoring, security, concurrency or truncated feedback | astra |

These are keyword heuristics. Only the astra route can add a read-only luna helper, by default for at least three distinct questions in files outside the implementation requests. Unknown file locations do not qualify. The parent verifies answers and owns all writes. This aims to reduce overhead, with no guaranteed quota savings.

Edit [models.toml](models.toml) to change model IDs, reasoning effort and the parallel question threshold. Both the main agent and helper use these settings on the next launch. The terminal aliases stay stable. Append `luna`, `sol` or `astra` instead of `intelligent` to force a preset. A model name alone runs local fixes with default approvals. Omitting the model keeps your Codex default.

Any other input cancels. The automatic choices use [Codex CLI's --approve-for-me](https://developers.openai.com/codex/cli/reference/) for this run only. The workspace sandbox stays on. Requests can still be denied or require attention. Click **Load updated review** or refresh the tab after the agent finishes.

The CLI starts in Review Desk with the review folder and specified checkout added as writable directories. Use a trusted framework checkout. The skill requests only pending local questions and unhandled GitHub feedback. No note or comment text is passed on the command line. The offline page and systems without the Windows launcher offer a copyable prompt instead.

Open the framework in Codex and ask `$continue-pr Continue PR #42 in owner/repo with my latest feedback. Use the existing review folder. Commit and push verified fixes to its current branch.` Omit the push instruction for local repairs only. Supply the checkout and review paths when they are not evident from the project. The [continue-pr skill](.agents/skills/continue-pr/SKILL.md) handles the repair phase and hands the refreshed comparison to Review Desk.

For a read-only preview, run the following from the framework checkout.

```powershell
python -m desk.feedback --github owner/repo --pr 42 --out ".reviews/owner-repo-42" --counts
```

Omit `--counts` for the individual tickets. The scanner defaults to your authenticated GitHub login. The first run includes older unresolved inline feedback and unrecorded discussion or review text. These are candidates for assessment, including questions. Explicitly handled ticket fingerprints and verified commit IDs live in the private review folder as `feedback.local.json`. Edits and replies can reopen work. The scanner never posts to GitHub.

## Save checks in private SQLite

After generating a report, use the same output directory each time. Run this command to launch the private viewer.

```powershell
python review.py --out ".reviews/my-project-42" --serve --open
```

Keep the terminal open while reviewing. Wait for **SQLite · Saved** before stopping it with Ctrl+C. The open tab checks for updated history and replies every ten seconds while visible and on focus. Refresh or click **Load updated review** after saving. The server stays running. A new session gets a new local URL. It binds only to 127.0.0.1. Anyone with local filesystem access to the database can read its contents. SQLite is not encrypted by this tool. Keep the directory out of shared drives and version control.

On the first launch, the viewer indexes the existing history and tasks. To migrate old checks, open the original offline page in the browser you used, choose **Export progress**, then choose **Import** in the SQLite viewer. Imported notes start private. Opening index.html directly still uses browser storage. The standalone page never contains SQLite notes.

In the SQLite viewer, use **Ask Codex** and **Queue for Codex** to save a question for the next run. **Clear** removes it from the queue. Answers and verified fixes retire the exact question, even across rounds. Saving unchanged text at the same target does not resend it. Edit the question or clear it and ask again to reopen it. Existing private notes stay private until you queue them. Run `python review.py --out ".reviews/my-project-42" --shared` for unanswered questions or use `--summary` for counts. Neither command posts to GitHub. Back up the entire output folder while the service is stopped, including history.json and review.sqlite3. Each reviewer should use a separate private folder.

## Take a quick pass

Blocks containing only added or deleted blank lines, spaces or tabs start reviewed. Uncheck one to reopen it. The original file diff stays intact. Blocks with code edits, metadata changes or linked findings still require review.

The queue groups standard-library imports and recognized local imports into a single block per Python file. Third-party and unrecognized imports remain separate. Use **Reviewed together** to check the visible imports, or expand the block for individual checks, feedback and links. Storage tracks each member separately.

1. Open **History** to compare a round with the previous head. **Impact map** follows incoming and outgoing static references. Choose a component and select **Review selected**. The round picker keeps the current view.
2. In **Review queue**, use **Since last round**, **Recheck**, **Human** or **Unread**. Select a name to open its definition, follow a dotted identifier or inspect **Uses & callers**. Check **What to check** and the score breakdown. The full PR and the direct between-round comparison have different baselines.
3. Check **Reviewed** to collapse a block and advance. **Undo** reverses the action. An overview checkbox in Files changed is independent of every child. In a file diff, click + or − to open the owning block. Click a line number to open GitHub.
4. **Ask Codex** queues a question in the SQLite viewer. **Flag for follow-up** saves a browser-only note offline. Copy it and open the GitHub link to post it yourself. **Feedback** contains those flags, imported inline comments and supplied findings. A live PR link can move with the branch. Use the pinned definition for historical source.
5. In offline mode, export progress before changing browsers, moving the page or clearing site data. Import merges matching events and reports skipped ones. In SQLite mode each saved action goes to the private review database.

## Trace a change

The map opens on a connected component. Switch to **Modules** for the files behind it. The selected node sits between callers and dependencies. Select a numbered connector to see the individual references and their source locations. Green and dashed red show references added and removed. On retained connections, blue and amber reflect extension or behavior-change annotations on the linked units. A new reference alone does not establish a behavioral change. Uncertain references are excluded.

**Links → Since round …** compares the two head snapshots within the current inventory. Gray indicates a retained reference. The node badges still describe the full PR. Select the historical round to inspect blocks that left the review.

The question editor offers separate line ranges for distinct edits. Choose a target to change the live PR link, pinned definition and copied feedback together. Deletions point at the base version. Metadata-only changes use a file target. The line numbers on the diff also link to individual lines.

**Save locally** stores the note in this browser. It remains visible on subsequent rounds at the same report path. The CLI and the next agent cannot read browser storage. Under **Feedback → Copy notes for agent**, select the notes to share and paste them into the next chat. Earlier notes keep their original code links. Nothing is posted to GitHub. The full progress export contains private notes, including earlier edits.

## Keep the next run inexpensive

The generator calls no model. It computes diffs, block ownership, usage evidence, groups, scores, review stamps and revision comparisons. A project-local [agent skill](.agents/skills/review-desk/SKILL.md) explains the optional enrichment step. From a different project, give the agent this skill's path and the existing output directory.

* `--limit 0` suppresses agent questions. The default is eight, with an absolute maximum of 32. Each source excerpt is capped at 900 characters. Unchanged units and mechanical imports or formatting normally receive no tasks.
* A refreshed head reuses compatible annotations. Identical reruns emit no repeated questions. Use `--reissue` to recreate a batch for the current comparison.
* Answer one or more tickets from `tasks.json` following the skill example. Run `python review.py --out ".reviews/my-project-42" --apply answers.json`. This reads only local review metadata. An outdated ticket is rejected. No broader review is necessary.
* For bulk migration, `--annotations notes.json` takes an object keyed by unit ID with matching fingerprint and context, plus the same optional fields. Supply `--findings findings.json` for an array of findings. Each entry has id, title, severity, state, evidence, units (an array of unit IDs), and optional next and epoch. Use confirmed, recurred, fix-verified or resolved for state. A verified fix needs all linked units read and **Finish re-review**. Updating a GitHub discussion alone cannot close a confirmed bug.

## Data and limits

Keep the output directory private. It contains source code, comments, a history.json ledger, tasks.json and a self-contained HTML page. Back up the directory and your separate browser progress export together. The HTML embeds every round and gets larger with long histories.

Python declarations use AST analysis. Other text, including unsupported syntax, stays visible as hunks. File metadata covers binaries and pure moves. Static references can miss dynamic dispatch and runtime rebinding. Ambiguous references are labeled. Unchanged definition previews are capped at 8,000 characters. There is no automatic trust transfer from older unrelated preview formats. Review groups, priorities and generated guidance are estimates. Check evidence before making a decision.

## Optional project rules

By default the review uses file paths, declarations, tests and dependencies. For project-specific rules, copy [the example](examples/profile.toml) to `profile.toml` in the private `--out` folder, edit it and regenerate the review. Reuse that folder on later rounds. Copy the file to another review folder to reuse it for another PR. Removing the profile restores generic defaults on the next generation. Earlier rounds keep their original metadata.

Rules are data only. Conditions use case-insensitive shell globs on `path` (repository-relative with forward slashes), `stem` (filename without extension), `name` and `role`. Each list matches any of its alternatives. Different conditions must all match. The first matching value wins per field. Assign components using file paths, stems and roles. Use `group` to connect declarations and tests. After grouping, `in_group` can select checks, expected results and score adjustments. Risk, importance and human judgment adjustments are integers from -9 to 9, with final scores bounded to 1–10 and finding floors preserved. Explicit annotations take precedence over profile guidance. Reading progress is tied to code and context, so a profile edit alone does not reset it.

## Verify the project

```powershell
python -m unittest discover -s tests
node --test tests/viewer.test.cjs
```

Node is only needed for the optional viewer tests. The generated viewer needs a modern browser. All rendering assets are bundled locally.

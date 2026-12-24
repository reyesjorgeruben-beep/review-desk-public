# Review Desk

Review a pull request by behavior, trace the code behind it and return to the same report after a fix. The report opens directly in a browser. Python 3.12 and Git are the only requirements for local comparisons. Live synchronization also uses an authenticated GitHub CLI and Git credentials for private fetches.

## Start a review

Clone Review Desk once. Run `git pull --ff-only` inside that checkout to update the framework. Local comparisons work without GitHub, Copilot or Codex.

### macOS: local review with GitHub Copilot or Codex

**Open Review Desk.app from the Dock or double-click [Review Desk.command](<Review Desk.command>) in Finder.** Keep the app next to the command file. Leave the Terminal window open while reviewing; press Ctrl+C there when finished.

**Open or reopen a PR:** Paste a trusted GitHub PR link and click **Continue**. Review Desk syncs commits and inline comments from GitHub, then opens the latest round with that PR’s saved questions, answers and review progress. Your local conversations are never posted by sync.

**Refresh a PR:** In a GitHub PR opened from the Mac launcher, use **Refresh from GitHub** or the browser’s reload button to sync commits, the title and inline comments. Finish any active agent session first. If sync is unavailable, the viewer shows a warning and loads the saved review. **Load updated review** reads saved updates such as agent replies without contacting GitHub. Local comparisons and standalone `--serve` sessions still reload only from disk.

If the managed checkout has local edits or is on a branch, Review Desk preserves it and prepares a clean Git worktree at the synced PR commit for agent requests. The worktrees share Git objects, not uncommitted files or local environments.

**From an existing checkout:** Leave the URL field blank and click **Continue**. Choose the repository root, then select **Local** to compare the checked-out commit with a base revision (blank uses `origin/main`), or **GitHub PR** to sync a PR number for that repository. Neither switches branches. Local comparisons work offline and exclude uncommitted changes.

The launcher opens the SQLite viewer in your browser. It reuses a private folder under `~/.reviews` per GitHub PR or local checkout, branch and base. Terminal shows the report path. Starting a review never starts an agent. **Cancel** exits without creating a report.

#### Using the command line or reopening an existing folder

Run these commands in an interactive terminal from Review Desk using Python 3.12 or newer. Replace the target and use a separate private report folder **outside** the target checkout. For an existing report, only the second command is needed.

```sh
python3 review.py --repo "$HOME/code/my-project" --base origin/main --head HEAD --out "$HOME/.reviews/my-project"
python3 review.py --out "$HOME/.reviews/my-project" --repo "$HOME/code/my-project" --serve --open
```

#### Send a request to an agent

Choose **GitHub Copilot** (default) or **Codex CLI** for each request. Terminal launches use `copilot` or `codex` on the viewer’s `PATH` in the displayed checkout. Review Desk never switches providers automatically, installs skills or handles model credentials. Use only providers, accounts, checkouts and data your policies allow. Review Desk cannot verify those policies.

1. Choose **Ask agent** on a block. Copy from the diff, definition or previous conversation while writing. Closing the dialog keeps unsent text and the selected lines for that block and round in this tab until you reload or choose **Discard draft**. **Queue for agent** saves locally; it does not contact either provider.
2. In the latest round, choose **Continue with agent**. Each queued question appears with its original block’s diff, including nearby context, and the selected symbol, range, revision and round. Questions are sorted by file and line. Changed or missing targets are flagged; the viewer never substitutes newer code. Uncheck **Include targeted code blocks and original locations** before editing for questions only. Review the full draft and remove anything you cannot share. The visible text is the prompt; no private notes or report files are attached.
3. Choose the agent, terminal **Effort** (low, medium, high or xhigh, subject to model support) and **Answer** or **Answer + fix**. A paired Copilot conversation uses its own effort setting. Switching agent or effort keeps your text but clears confirmation. Check the checkout and destination, then confirm and send, or **Cancel** without sending. **Copy request** works even without a CLI or valid checkout.

**Answer** is the default. In a connected Copilot conversation the extension uses a tool hook to deny other tools during the request; this is not an OS sandbox. Copilot CLI restricts the tool list, denies shell and file writes and exits after answering. Codex runs interactively with a `read-only` sandbox for Answer or `workspace-write` for fixes, with approvals `on-request`. Review any permission requests in the terminal and type `/exit` when done. **Titles & hints** stays separate: it uses the selected CLI in read-only mode without Review Desk answer tools or queued questions.

**Answer + fix** uses the agent’s normal permissions for edits, tests and commits. For local comparisons the request says not to push. For a PR, selecting this mode checks the live branch and head with `gh` without sending your draft. Review the exact destination before authorizing a push. Review Desk rechecks the clean checkout, PR head and origin before sending. Closed, stale, forked, base-branch and default-branch targets are blocked. The request asks the agent to check the test environment, try direct pytest if Poetry lacks it, and ask before installing dependencies or using remote environments. The checkbox does not override permission prompts or grant staging access.

#### Connect an existing conversation

The [Review Desk extension](.github/extensions/review-desk) must be available **in the target conversation**. The project copy loads only in Review Desk itself. For other checkouts, if approved, copy the entire `review-desk` extension folder (both `.mjs` files) to your personal Copilot extensions folder, normally `~/.copilot/extensions/review-desk/`. Reload extensions or restart the conversation. This makes the extension available across projects; Review Desk does not install it, edit the target repository or change global permissions. Avoid enabling two copies in one conversation.

1. **Continue with agent** opens a preview, not a chat. With GitHub Copilot selected, under **Copilot app · Not connected**, follow the one-time setup if shown. **Open Copilot app** runs `copilot app` in the displayed checkout without sending a prompt. Choose or start an idle local conversation rooted at that exact path, not another worktree of the same repository.
2. Check that `/review-desk` appears as a command. Use **Copy connection command** and run it there within five minutes. Use only a command from your own trusted viewer: it lets that viewer submit requests to this chat until disconnected. Never paste it as ordinary chat text. If extensions, custom commands or loopback connections are unavailable, use the terminal or manual copy instead.
3. Click **Check connection**, verify the conversation ID prefix and confirm the request. **Send to Copilot** now targets that conversation. Leave the viewer running and wait for the turn to finish before using the chat again. **Disconnect** ends the pairing. Restarting the viewer or changing its checkout requires pairing again. There is no automatic retry or fallback to a different chat.

Copilot CLI uses the **Astra** model in [models.toml](models.toml); Codex uses its configured model. Each CLI uses its own account and permissions. Review Desk checks publication when the connected turn ends or the CLI exits. It verifies a clean checkout and a new descendant commit confirmed by GitHub on the same open PR branch. The last result is saved in `push.local.json`. Refresh from GitHub to review published changes.

#### Local answers

Both modes give the chosen agent access to this review’s SQLite answers **on demand**, without pasting the history into your prompt. The desktop extension uses the loopback viewer for the active request; each CLI gets a launch-local stdio MCP server. Only `list_answers` (saved replies and their shared questions) and `save_answers` (replies to selected tickets) are exposed. There is no arbitrary SQL or private-note tool. Removing a ticket excludes it from new replies. Edited, cleared, already answered or stale tickets cannot be overwritten. A tool result may become part of the agent’s conversation. Codex replies must be saved through these tools; Review Desk does not read Codex chat logs.

If Copilot cannot save directly, Review Desk can still import tagged `[note-…] answer` lines from the terminal’s one-shot output or the first interactive request’s local log. It does not read desktop chat logs. The final **Review Desk** line counts selected questions with replies in local SQLite and reports how many it imported from inline output. **Saved 3 of 3** means all three have local replies, even if Copilot reported unavailable tools. No retry is needed. This does not confirm publication to GitHub.

Click **Load updated review** or refresh. Each saved batch opens a local **Replies** round at the same commit. Blocks with unreviewed answers come first in the review queue and **Next unread**, even across groups and later rounds. This does not change their scores. Filters still apply, and the selected sort order applies within each set. **Recheck** shows the answered blocks still awaiting review in that reply round; other ticks carry over. **History** lists the replies, and **Conversation** shows the original question, ticket and reviewed commit. The question leaves the queue. An answer is not a verified fix or a new Git revision. Replies stay out of portable HTML. Older replies without batch information appear together once per saved revision.

Both agents can read and share project context, including local files and repository instructions. In the terminal the prompt is a process argument and may be visible to local process inspection or CLI history. Keep secrets out of it. Editing, copying or launching a draft does not retire questions. Opening `index.html` directly still uses browser storage and manual copy only.

#### Optional first pass: titles and hints

The review opens locally without a model call. The sidebar and section heading use a suggested topic rather than a directory path. For example, `@realtime_feature_view` suggests `real_time feature construction`. The file path stays on the card. Titles do not move tests, combine review groups or reset reading progress. Explicit group names from profiles and annotations take precedence.

1. On macOS, open **Titles & hints** in the latest round. Choose the agent and effort. The editable request lists the base and head revisions, ticket IDs, numbered topics, paths, symbol names and change types for up to 32 unannotated blocks. The draft includes no source excerpts or queued questions.
2. Confirm the target and launch, or copy the request to an approved agent. The request asks for a short topic, behavior summary, concrete check, expected result and evidence. It also invites optional **Impact map** suggestions: file areas and up to three evidence-backed dependencies or data transfers per source ticket. Verify the reply against the code.
3. Choose **Titles & hints → Paste response**, paste the JSON and select **Apply to review**. Review Desk checks the revisions, tickets and fields, not the accuracy of the model's claims. Suggestions are saved to the local report, including the portable HTML, and reused while code and reference context match. Repeat only if more blocks need hints.

#### Search for opportunities

In **Continue with agent**, check **Search for opportunities** to include a reuse search in that request. It is off by default and independent of **Titles & hints**. Use **Answer** to search without queuing any questions. The editable search text lists up to 32 unchecked changed functions and methods, highest priority first. The agent inspects the current checkout directly, not Git history. Use a checkout matching the review and remove any targets you don't want to share before confirming.

Select **Load updated review** after the agent saves its checks. The **Opportunities** tab and lightbulb filter show only positive matches, with the other implementation, benefit and coupling cost. Skipped targets stay unchecked. Checks are stored in local SQLite for that revision, not in conversation history or portable HTML. They never change scores, titles, hints or reading progress. No JSON paste is needed.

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

### Windows: Codex CLI

The continue-pr skill saves answers with `--answer TICKET "text"` and verified changes with `--fixed TICKET` on the feedback command with `--verified-head SHA`. Use inline tickets from the scanner or note tickets from `--shared`. Keep `feedback.local.json` private alongside the SQLite file.

To recover a missed local answer without GitHub access, use the pending ticket from `--shared` and the full saved head from `--summary`. Repeat `--answer` for a batch; a stale ticket or revision rejects the whole batch. This command only records answers, not verified fixes or GitHub receipts.

```sh
python3 review.py --out "$HOME/.reviews/my-project" --head SAVED_SHA --answer note-TICKET "Answer text"
```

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

Codex starts in Review Desk with the review folder and specified checkout added as writable directories. Use a trusted framework checkout. The skill requests only pending local questions and unhandled GitHub feedback. No note or comment text is passed on the Codex command line. The offline page offers a copyable prompt instead.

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

In the SQLite viewer, use **Ask agent** on macOS or **Ask Codex** on Windows to queue a question. **Clear** removes it from the queue. Recorded answers and verified fixes retire the exact question, even across rounds. Saving unchanged text at the same target does not requeue it. Edit the question or clear it and ask again to reopen it. Existing private notes stay private until you queue them. Run `python review.py --out ".reviews/my-project-42" --shared` for unanswered questions or use `--summary` for counts. Neither command posts to GitHub. Back up the entire output folder while the service is stopped, including history.json and review.sqlite3. Each reviewer should use a separate private folder.

## Take a quick pass

Below the overall reviewed count, **By priority** shows progress for the entire selected round, regardless of queue filters. Each item counts once, using its displayed priority: **8.5+**, **6.5–8.4**, **5.0–6.4** or **Under 5**. Grouped imports and declarations count individually, just as they do in the overall total.

Click a range to filter the review queue from its lower bound upward. For example, **6.5–8.4** includes **8.5+** items too. **Under 5** shows only items below 5. Click the same range again to remove the filter or another range to replace it. **Active filters** shows the combined restrictions and lets you remove them individually or clear them all.

Click the **Unread conversations** speech bubble beside the status filter to show only blocks with saved answers awaiting review. Its badge counts answered questions across the selected round, even when other filters hide some of them. Opening a conversation keeps it unread. Marking its block **Reviewed** clears its answers from the count.

Blocks containing only added or deleted blank lines, spaces or tabs start reviewed. Uncheck one to reopen it. The original file diff stays intact. Blocks with code edits, metadata changes or linked findings still require review.

The queue groups standard-library imports and recognized local imports into a single block per Python file. Third-party and unrecognized imports remain separate. Use **Reviewed together** to check the visible imports, or expand the block for individual checks, feedback and links. Storage tracks each member separately.

Outside tests, Python class headers, docstrings, fields and class constants appear together in one diff per class within a review group. Searching for a field shows the whole matching class block. Methods, assignments to `self` or `cls`, and nested classes stay separate. **Reviewed together** checks only the declarations shown by the current filters. Expand **Individual declarations and feedback** for field-specific notes, links and progress.

1. Open **History** to compare a round with the previous head. In **Impact map**, click through **Global → Functionalities → Blocks → Inside block**. Use **Review selected** to read the changes in a node. The round picker keeps the current view.
2. In **Review queue**, use **Since last round**, **Recheck**, **Human (≥7/10)** or **Unread**. Use the **Back** and **Forward** arrows beside the title to revisit blocks in this tab without changing review progress. They restore the round and filters, switching to **All** if the block no longer matches its status filter. Select a name to open its definition, follow a dotted identifier or inspect **Uses & callers**. Code previews have their own arrows until you close the dialog. Check **What to check** and the score breakdown. The full PR and the direct between-round comparison have different baselines.
3. **Reviewed** advances to the next unread block, while **Reviewed together** keeps the current card open if it still matches your filters. Neither changes your filter. To reopen a block, uncheck its own **Reviewed** box. If **Unread** is empty, choose **Show all blocks** to see completed work without changing progress. An overview checkbox in Files changed is independent of every child. In a file diff, click + or − to open the owning block. Click a line number to open GitHub.
4. **Ask agent** or **Ask Codex** queues a question in the SQLite viewer. **Flag for follow-up** saves a browser-only note offline. Copy it and open the GitHub link to post it yourself. **Feedback** contains those flags, imported inline comments and supplied findings. A live PR link can move with the branch. Use the pinned definition for historical source.
5. In offline mode, export progress before changing browsers, moving the page or clearing site data. Import merges matching events and reports skipped ones. In SQLite mode each saved action goes to the private review database.

### How priority is estimated

Click **Priority** on a review block to see its score breakdown. **Files changed** shows the highest block score per file in the full comparison. The queue combines 45% risk, 35% importance and 20% human judgment. Confirmed findings and pending rechecks keep their existing priority floors and ordering.

* **Reach:** For Python, distinct runtime use sites and consumers raise risk. Review Desk follows callers and dependencies through unchanged code, counting each symbol once per direction and excluding the starting symbol, ambiguous links, imports and type references. It uses the head tree, or the base for removed definitions. Indirect counts stop at 512 per direction. More dependencies increase review effort. Repeated references have diminishing weight.
* **Tests:** Distinct `test…` functions or methods in test files that directly reference a definition raise its importance, not its production caller count. Newly added tests also raise Human by up to 2 points, with diminishing weight. Three new tests add 1 point; repeated calls from the same test count once. This does not change review groups or add unchanged tests to the queue. It is not measured coverage; fixtures, parametrization and dynamic dispatch can hide tests.
* **Behavior:** Python and SQL calculations, aggregations and conditional values suggest business rules. Data transformations rank above routine edits; presentation and mechanical changes usually rank lower. Python raises, asserts, exits and potentially unsafe divisions increase priority when no matching local handler is apparent. These are clues, not proof of business meaning or whether execution will stop. No reviewed code is run.
* **Human judgment:** Evidence that existing behavior may change sets a baseline of at least **7/10** before project adjustments. Examples include removing a definition, revising a numeric cutoff in Python or SQL, or replacing a Python calculation, comparison, literal return or parameter default. An evidence-backed **Behavior** or **Removes** annotation also qualifies. An **Extends** annotation with evidence that the existing contract survives suppresses the automatic baseline for edits. Adding code, renaming a variable or editing a file alone is not enough. These are static clues, not proof of a regression.
* **Decision details:** Numeric cutoffs and changed literal parameter defaults each add one Human point per block, not per occurrence. For example, changing `< 90` to `<= 90` prompts a check of what should happen on day 90. A cutoff in entirely new code gets the one point but not the existing-behavior baseline.
* **New branches:** One added decision sets a Human baseline of 5, two set it to 6, and three or more set it to 7. The higher baseline wins; they do not stack. The count uses the net increase in Python `if`/`elif` conditions, conditional expressions, `match` cases, `when` calls and SQL `WHEN` clauses in the edits. This estimates branching, not the number of possible execution paths.

Regenerate an existing review to update its current scores. Earlier rounds retain their original scores; ranking changes alone do not reset reading progress.

## Trace a change

Select **View in map** on a review block, or the map icon beside a compact row, to focus that block in the current round's **Structure** map. Even blocks without resolved connections appear. Click the highlighted card to go **Inside block**, or **Review selected** to read the diff. **Back** returns to the last open review block with its filters intact.

**Global** shows components, splitting shared packages at directory boundaries and respecting custom names. **Functionalities** uses the same groups and titles as the review queue, so a feature and its tests can stay together across folders. **Blocks** shows review cards, including grouped declarations and imports. Dashed cards represent unchanged code; click an unchanged block to inspect its references.

**Inside block** shows a source tree, not an execution trace. For Python definitions, branches show parameters, assignments, calls, conditions, returns and nested definitions. Select an element to preview its source lines. The tree uses the saved head definition, or the base for removed blocks. Unparsed changes show source lines instead of inferred relationships. Choose **Blocks** to return to the focused graph, or **Review block** to open the diff.

Both views use the same direction: `feature_list` **is read by** `train`, which **writes to** `model`. Mutual dependencies can have arrows in both directions. Select a verb or list entry to see the original source reference, such as `train` **reads** `feature_list`. **Is used by** can group different kinds of references. Green and dashed red indicate added and removed references. Uncertain references are excluded.

The diagram prioritizes connected implementation elements and shows at most nine cards, ten connectors and four connections per card. **Focus** includes the entire inventory at the current level. The list below the diagram includes every connection for that selection, even those omitted from the drawing.

**Data** shows static reads from value to reader and writes from writer to target, not verified runtime lineage. It does not infer a dataframe pipeline from filenames. For relationships the static analyzer misses, **Titles & hints** can suggest components and named transfers such as datasets between listed tickets. Suggestions are labeled separately from static evidence, stored for that snapshot only and excluded from link comparisons. No model call is needed to browse the map.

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

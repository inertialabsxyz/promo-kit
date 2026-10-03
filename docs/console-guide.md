# promo-kit console guide

This guide has two parts:

- **Part 1 — Testers.** How to use the test console and how to give feedback that improves promo-kit. A copy of Part 1 is also available online for testers who do not have access to this repository. When you change Part 1, change the online copy too.
- **Part 2 — Judge evaluation.** How the maintainers use the tester labels to make sure that the automated judge agrees with people.

The console is the dev console in `devtool/`. Its specification is `prompts/devtool/README.md`. Its deployment is in `docs/deployment.md`, section "The hosted dev console".

---

## Part 1 — Testers

### 1. What you test, and why it is important

promo-kit uses the basic details of an event to make four draft marketing assets:

- social posts
- a poster
- a web page (landing page)
- an email

The test console is a web page. You give it an event, you read the result, and you tell us which version you prefer.

Your judgement is the part that software cannot do. Software can make sure that a caption is not too long for Instagram, or that the date is correct. Software cannot tell if the text sounds like a real venue. An automated judge scores the text. Your choices tell us if we can trust that judge.

All output is a draft. The console does not publish, post or send anything.

### 2. Log in

1. Open <https://promo-kit-ten.vercel.app/>.
2. Type the name and the access code that you received.
3. Select **log in**.

The header shows your name. You stay logged in for seven days on that browser. On a shared computer, select **log out** when you finish.

The first request after a quiet period takes some seconds more. The service stops when nobody uses it, and it must start again.

### 3. Make a promo kit

Type the event details on the left. Then select **Generate promo kit**. A full kit usually takes approximately 20 seconds. A progress bar shows the time.

You can supply an event in two ways:

- **Select a preset.** The preset menu has 18 sample events. When you select one, it fills the form. Only runs from a preset can be compared and labelled. Use a preset when you want to record your preference.
- **Type your own event.** Keep the preset at "ad hoc event" and fill in the fields. This shows how promo-kit works with a real event. You cannot label these runs. Send a report instead (see section 9).

| Field | What to type | Necessary |
| --- | --- | --- |
| title | The name of the event | Yes |
| description | Some sentences about the event | Yes |
| eventDate | Date and time, for example `2026-11-14T19:30` | No |
| venue | The place of the event | No |
| price | The price as you write it, for example `€12` or `Free` | No |
| category | One or two words, for example `music` | No |
| imageUrl | The web address of a picture for the poster | No |
| platforms | Instagram, X, or both | No (both is the default) |
| brandVoiceExamples | Old posts in the voice that you want, one on each line | No |

When the kit is ready, a header shows the run number (for example `r-0012`), the time it took, and a link to compare and label. The **run history** list shows all runs from all testers. Select a run in the list to open it again.

### 4. Examine the four assets

The four assets are on four tabs. Each tab shows a status: **ok**, or **error** if that asset failed. When one asset fails, the other three still work. Always look at all four tabs.

| Tab | What you get | What to examine |
| --- | --- | --- |
| social | Three posts for each platform: an announcement, a reminder, and a last call | Do the three posts show a progression, or is each post the same text with different words? Does the X post start with the important point? Does each post tell the reader what to do, for example book or come? |
| poster | An image, 1080 × 1350 pixels, with the title and your picture or generated artwork | Can you read the text easily? Is all of the text inside the poster? Is the artwork correct for the event? |
| landing | A page title, a description for search results, body text, and event data for search engines | Is the title and description clear in a search result? Is any information that a visitor needs missing? |
| email | A subject line and an email with a placeholder for the unsubscribe link | Do you want to open the email when you read only the subject? Does the body give the correct facts? |

On each tab, examine the facts first. The date, the time, the price, the venue and the names must be the same as the text that you typed. promo-kit must never add a fact that you did not give, for example a start time, a ticket link or a performer. An invented fact is the most serious fault. Report it, also when the remaining text is good.

### 5. Make one asset again with a hint

Each tab has a **steering hint** box and a **regenerate** button. They make that one asset again. The other three assets do not change.

1. Type a short instruction, for example "more playful", "start with the price", or "shorter, no emoji".
2. Select **regenerate**.

You can also select **regenerate** with an empty box to get a new attempt.

Each regenerate is a new run with its own number in the run history. We want to know if promo-kit followed the hint, and if the facts are still correct.

### 6. Compare and label

Labels are the most useful thing that you can give. Each label records one human preference between two versions of the same text.

1. Make a kit from a preset.
2. Select **compare & label** in the run header.
3. Read the rubric on the left one time. The automated judge gets the same rubric.
4. Read the two versions, **Left** and **Right**.
5. Write the reason in the box above the buttons. One sentence is sufficient.
6. Select **Left better**, **Right better**, or **Tie — I cannot tell**. The console records the label immediately, with the reason that is in the box.

Each run has a maximum of two pairs: one for the social posts and one for the email. You do not label posters or web pages.

One version is the text that promo-kit wrote for your run. The other version is the text that we accept at this time for that event. The page does not tell you which version is which. For some pairs, it shows the two versions in the opposite order. Judge only the words that you see.

The rubric tells you to examine these criteria, in this order:

1. **Clarity.** The reader understands what the event is, when it is, and why they can go.
2. **Call to action.** The text asks the reader to do a specific thing.
3. **No general phrases.** Phrases that are correct for all events, for example "don't miss out", are a fault.
4. **Register.** The text is correct for the platform. Instagram can be warm. X must be short.
5. **Different posts.** The announcement, the reminder and the last call show a progression.

Do not judge length, the number of emoji or hashtags, or the format. Longer text is not better text.

These rules keep the labels reliable:

- **Select Tie when you cannot decide.** A guess adds errors. We record ties, but we do not count them.
- **Always write a reason.** When you and the judge disagree, your reason is the only way for us to know why.
- **You can change your decision.** When you label the same pair again, your new label replaces the old one.
- **Judge alone.** The console shows only your own labels. Do not talk about your decisions with other testers before you label.

### 7. Where you give the most value

The sample events are simple. Real events are not. You know real events. We want you to try these things. The first rows give the most value.

| Try this | What it tells us |
| --- | --- |
| Label pairs from many different presets, one or two from each | If the judge agrees with people for different types of events |
| Type real events from your own programme | If you can publish the text with only small changes. Write down what you change |
| Look for invented facts | If promo-kit adds a time, price, name or link that you did not give. This fault is the most important |
| Leave out the date, the venue or the price | If promo-kit continues correctly, or if it invents the missing information |
| Use difficult text: very long descriptions, other languages, quotes, emoji, symbols | If something breaks, is cut off, or reads strangely |
| Put three to five real old posts in brandVoiceExamples | If the text moves towards that voice. Tell us which posts you used. The best posts can become the standard examples |
| Use steering hints | If promo-kit follows the hint, and if the facts stay correct |
| Give the poster the address of a real picture | If the picture fits correctly and the title is easy to read on it |

To compare a regenerated asset with the original, open the compare page with the two run numbers in the address. Put the newer run first, for example `/compare?run_id=r-0013&other=r-0012`. The two runs must come from the same preset.

If you change the fields of a preset before you make the kit, do not label that run. The accepted text for that preset is for the original event, not for your changed event.

### 8. Limits and rules

- **50 runs each day for each tester.** Each kit and each regenerate is one run. The count starts again at 00:00 UTC. Each run costs money. The limit keeps the cost under control.
- **Keep your access code secret.** The console records your labels with your name. If you think that another person knows your code, tell us. We will give you a new code.
- **Do not type private information.** An AI provider receives the text that you type. All testers can see all runs in the run history. Use only public event details. Do not type personal data or events that are not announced.
- **The console publishes nothing.** It makes only drafts. It cannot post to social media or send email.
- **Do not open "export labels" before you finish your labels.** It downloads the labels of all testers. If you see the decisions of other testers, they can change your decisions.
- **The console is a test tool.** It can have small faults. The quality of the promo-kit text is the most important thing.

### 9. Report a problem

Send problems and observations to the promo-kit maintainer. Each report must have these four items:

1. **The run number**, for example `r-0012`. It is in the run header and in the run history. With it, we can find the request and the result.
2. **The tab**: social, poster, landing or email.
3. **What you expected**, in one sentence.
4. **What you got.** Copy the words, or tell us what was wrong on the poster.

Always report these problems:

- A fact in the text that you did not give.
- A tab that shows **error**.
- Text on the poster that is cut off or goes outside the poster.
- A hint that promo-kit did not follow.
- Text that you do not want to publish, and why.

---

## Part 2 — Judge evaluation

This part is for the maintainers.

### 10. Why the judge needs evaluation

The judge is an LLM that compares two versions of copy against the rubric in `tests/quality/rubrics.py` (`COPY_QUALITY`). `make test-quality` uses the judge to decide if a prompt change makes the copy better or worse (requirements §12, Layer 2).

A judge that nobody examines is not reliable. Two checks examine the judge:

| Check | Command | What it does |
| --- | --- | --- |
| Synthetic controls | `make eval-calibrate` | Makes sure that the judge gives a tie for the same text, and prefers real copy to copy that breaks the rubric. No people are necessary. |
| Human agreement | `make eval-agreement` | Makes sure that the judge agrees with the tester labels. |

This part is about the second check.

The labels do not change the judge automatically. A person reads the report and decides what to change.

### 11. Put the labels into the repository

The hosted console keeps the labels in its database. `make eval-agreement` reads only the file `devtool/labels/labels.jsonl`. Thus you must copy the labels from the console to the file.

A local console (`make console`) without a database writes the labels directly to `devtool/labels/labels.jsonl`. For those labels, go to step 4.

1. Log in to the console.
2. Select **export labels** in the header. The browser downloads `labels.jsonl`. This file has all labels from all testers.
3. Add only the lines that are not already in the repository file:

   ```bash
   mkdir -p devtool/labels && touch devtool/labels/labels.jsonl
   grep -vxFf devtool/labels/labels.jsonl ~/Downloads/labels.jsonl >> devtool/labels/labels.jsonl
   ```

   If the browser gives the download a different name, for example `labels (1).jsonl`, use that name in the command. Put quotes around a name that has spaces.

   Each export has all labels again. If you append the full export each time, the file gets duplicate lines. The `grep` command adds only the new lines. A label line is always the same text, so this comparison is reliable.

4. Commit the file. The labels are evidence, as the Layer 2 baseline is. Do not edit a label line. A changed decision is a new line.

### 12. Run the agreement report

The report calls the judge one time for each label. It does not generate copy. It is live and it costs money, but the cost is small.

1. Set the provider key: `export PROMOKIT_ANTHROPIC_API_KEY=...`
2. For a first, small run, use five labels:

   ```bash
   make eval-agreement ARGS="--limit 5"
   ```

3. For a full run, use all labels:

   ```bash
   make eval-agreement
   ```

The report uses the latest label for each pair. `--limit` always selects the same labels, so you can compare two runs.

### 13. Read the report

The report has three parts:

| Part | What it shows |
| --- | --- |
| Agreement rate | The percentage of decided pairs where the judge and the tester selected the same winner. The minimum is **70%**. A random judge gets approximately 50%. |
| Tie counts | Pairs where only the tester selected a tie, and pairs where only the judge selected a tie. The rate does not include these pairs. |
| Disagreements | Each pair where the judge and the tester selected different winners, with the reason from each. |

The rate tells you if there is a problem. The disagreement list tells you the cause. Read each disagreement.

When there are no labels, the report says so and stops with an error. This is not a pass.

### 14. Find the cause and decide the action

For each disagreement, compare the reason from the tester with the reason from the judge. Then find the cause.

| Cause | Action |
| --- | --- |
| The judge applies a criterion incorrectly | Change the rubric in `tests/quality/rubrics.py`. The rubric is the prompt of the judge. |
| The rubric does not include a criterion that is important to testers | Add the criterion to the rubric. |
| Testers disagree with each other on similar pairs | Do not change the rubric. Give the testers a clearer instruction (Part 1, section 6). |
| The judge model cannot apply the rubric | Change the judge model. Do not change the rubric. |
| The tester did not follow the rubric (for example, preferred the longer text) | Do not change the rubric. Tell the tester. |

### 15. After a rubric change

1. Run `make eval-agreement` again on the same labels. You do not need new labels, because each label keeps both texts.
2. Do not change the rubric only to agree with a small set of labels. A rubric that fits one small set can fail on new labels.
3. To get an independent check, wait for new labels. Testers make them after the change. Run the report again when there are sufficient new labels.
4. Run `make eval-calibrate`. Make sure that the synthetic controls still pass.
5. Commit the rubric change. The git history of `tests/quality/rubrics.py` records the date. Compare it with `labelled_at` on each label to know which rubric a tester saw.

Remember these points:

- **Testers see the same rubric.** The compare page shows it. Labels made before a rubric change answered a different question.
- **The rubric does not change the copy.** It changes only how the judge scores copy. To improve the copy, change the generation prompts. Then use `make test-quality` to compare the new copy with the accepted copy (`.claude/rules/testing.md`, "Layer 2 quality evals").

### 16. Known limits

- **Only preset runs can be labelled.** Runs of real events from testers give reports, not labels.
- **One label for each pair in the report.** When two testers label the same pair, the report uses only the latest label. The other label stays in the file, but the report does not use it.
- **The export is not blind.** All logged-in testers can download all labels. The console asks testers not to open it before they finish.
- **Labels are from the same prompts.** When the generation prompts do not change, the two versions in a pair come from the same prompts. The labels then test the judge. They do not test a prompt change.

### 17. Related files

| File | Purpose |
| --- | --- |
| `tests/quality/rubrics.py` | The rubric that the judge and the testers use |
| `tests/quality/agreement.py` | The agreement report (`make eval-agreement`) |
| `tests/quality/calibrate.py` | The synthetic controls (`make eval-calibrate`) |
| `tests/quality/judge.py` | The judge |
| `devtool/labels/labels.jsonl` | The committed human labels |
| `prompts/devtool/README.md` | The console specification, §7 (agreement) and §9 (hosted mode) |
| `.claude/rules/testing.md` | The test layers and the Layer 2 design rules |

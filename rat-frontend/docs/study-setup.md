# Set up a study

After you have [uploaded your results](upload.md), you set up the study in the section **Configuration & Design** of the study page. The box **Ready to start?** at the top of the study page shows what is still missing; **Go there** takes you to the
setting.

**Collapse what you do not need:** click the heading of a card (or press Enter on it) to collapse or open it; **Expand all** and **Collapse all** are at the top of the page. RAT remembers this in your browser for all your studies, and the dashboard and analysis page work the same way. A collapsed card opens by itself when a field in it needs your attention.

## Set up with the assistant

**New study** opens a setup assistant (if the [getting-started help](README.md#getting-started) is on). It asks
a few questions with answer buttons and sets up the study from your answers:

| Question | What it sets |
| --- | --- |
| What do you want to find out? | Scenario, result types participants assess, starting questions, task description |
| What should participants see? | Saved copies of the pages or [Live Link mode](#live-link-mode) |
| Should one person rate all results of a search query? | Whole search queries or single results ([assessment settings](assessment-settings.md)) |
| How many people should rate each result? | Ratings per result |
| Questionnaires before or after? | Example [pre-survey and post-survey](questionnaire.md#pre-survey-and-post-survey) |
| Where do your results come from? | Only the hint for the next step |

The assistant uses fixed rules, not an AI: the same answers always give the same setup. Before the study is made
it shows a summary; **Change my last answer** goes back. All of it can be changed on the study page.

## Device

**Made for** (step 1 of the study page) says on which device participants should take part:

- **Desktop (computer or tablet)**, the default: participants on a phone see a request to use a larger screen
  on the start page. They can still take part.
- **Mobile (phone)** or **Both**: no request.

RAT saves the width of every participant's browser window with the first answer: on the
[participant list](monitoring.md#screen-width), in the export and in the methods record. In desktop studies,
participants with a phone-sized screen get the quality hint "small screen".

### Saved pages on phones

Which version of the result pages the backend saves (the pages of the search results and the pages an AI answer
cites) is set under **Saved result pages**, next to the scenario at the top of the study page. It applies in every
scenario:

- **Version of the search device** (recommended, the default of new studies): every page in the version of the
  device it was found with. A result of a phone search (extension engine "Google (mobile)", column `device`) is
  saved as a phone shows it: 412 px wide, with touch and the user agent of an Android phone, so websites send their
  mobile version. A desktop result is saved as a computer shows it (1280 px wide). Classifiers read that version.
- **Always the desktop version** / **Always the phone version**: one version for all results.
- **Both versions**: both are saved, which takes twice as long. The version of the search device is the main
  capture, and classifiers read it. Studies made for **Both** devices show participants on a screen narrower than
  768 px the phone version and all others the desktop version; if one version could not be saved, everyone sees
  the other. Every answer records the version the participant saw: column **Shown Version** in the export.

Why this matters: the same address is often a different page on a phone (other layout, folded text, other ads
and pop-ups). A result of a phone search judged or classified as a desktop page measures something else than what
phone users saw.

**Same address in desktop and phone results.** With duplicate filtering, an answer to a page is copied to other
results with the same address. With "Version of the search device" this happens only between results of the same
device, because the desktop and the phone page are different pages. With one version for all, both versions
(each participant sees the one that fits the screen) or Live Link mode, answers are copied as before.

**Export.** The columns **Search Device** (the device of the search) and **Page Version** (the version of the
saved page, which classifiers read) are in the sheets of results, AI answers, AI sources and classifier results.

Set this before the pages are saved: pages saved earlier keep their version. Studies made before this setting
existed keep what they did: desktop studies save desktop pages, phone studies phone pages, studies for both
devices both versions.

### Search results as a phone sees them

In the browser extension, add the search engine as usual and choose **📱 Phone** instead of **💻 Desktop** below
it (every search engine of the extension has a phone version: Google, Bing, DuckDuckGo, YouTube and
the image searches). **💻+📱 Both** adds the desktop and the phone version in one step, with the same country
and language. In the study they appear as e.g. "Bing (mobile)", and the task list marks every task with 💻 or 📱.
For each query the extension collects all search engines one after the other (in the order they were added),
then moves on to the next query; so the desktop and phone version of a query are collected close together. The extension then opens the search engine as an Android phone
(412 px wide, touch, phone user agent), so it sends its mobile result page, and saves that page. Keep Chrome's bar "RAT started debugging this browser" open while it
collects: closing it ends the phone view, and the extension then does not save the page. Further pages are loaded
by their address (on phones, Google shows no "next" button and Bing ignores a scripted click on it).

Pages collected this way are marked as phone pages when you import them (column `device`) and are shown in
phone size. YouTube videos are saved with their `www.youtube.com` address, as on the desktop.

### Light design

Screenshots are taken in the light design, whatever the computer is set to: the backend asks every page for its
light version, and so do the extension's phone engines. Desktop engines in the extension take the colours of
Chrome: if Chrome is in dark mode, Google and Bing send dark result pages. The extension's side panel then shows
a note; set Chrome to light (Chrome menu → Settings → Appearance → Mode: Light) before collecting.

## When participants take part

Once the first participant has joined, the study page shows progress, analysis and export first. The setup (data,
questions, settings, invitation link) folds away under **Study setup** and opens with one click.

## Choose the scenario

The scenario decides which parts of the study page you see. See also [Which scenario fits my study](README.md#which-scenario-fits-my-study).

1. Open the study page.
2. Under **Choose the scenario**, open the list **Choose a workflow scenario...**.
3. Choose one:
    - **Human Assessment Studies**: participants assess the results with your questions.
    - **Automatic Classification of Results**: classifiers analyse the results; no participants.
    - **Hybrid Research (Automated Classifiers + Human Assessment)**: both.
4. Click **Save study settings**.

With **Human Assessment** and **Hybrid** you get the section **Human Assessment Settings** and the section **Launch & Invite Participants**. With **Automatic Classification** and **Hybrid** you get **Automated Classifiers** (see [Classifiers and LLM tasks](classifiers.md)).

You can switch the scenario later. What is already saved in the hidden sections is kept and comes back when you switch again. Changes you have not saved yet are lost.

Some settings are only shown when you switch on **Show advanced options: limits, duplicates, URL and rank filters** at the top of step 4 ("How much each participant assesses"): URL filters, rank filters and most limits. The switch is on whenever advanced settings are in use, and lists them next to it ("In use: ..."). Switching it off only hides them: they keep applying.

## Live Link mode

Only in the scenario **Human Assessment**. Optional.

Normally RAT saves a copy of every result page (a [saved page](glossary.md#saved-page)), and participants see this copy. In Live Link mode RAT saves nothing: participants open the current web page instead.

- The study can start at once. You do not wait for the pages to be saved.
- The pages may have changed since the search. Note this in your methods section.
- The web address of each result is always shown to participants.
- Classifiers cannot run. If you switch to **Hybrid** or **Automatic Classification**, Live Link mode is switched off.

To use it: switch on **Live Link Mode (Lightweight Study)** and click **Save study settings**.

## Task description

Optional. The text in **Task for participants** is shown above every result while participants assess it. Say what participants should look at.

- Write `[QUERY]` where the search query should appear. Example: "How relevant is this result for the search query [QUERY]?"
- You can use Markdown, e.g. `**bold**` or lists.

The questions themselves are set up separately, see [Questions and surveys](questionnaire.md).

## Result types to assess

Needed for human assessment: at least one result type.

1. Go to **Result types to assess** (step 1).
2. Tick the result types participants should assess, e.g. **Organic Results (Standard Links)**, **AI Overview (Generative AI Answer)**, **AI Sources (Citations / Source Links)**, **Image Search Results** or **SERP (Search Engine Result Page)**.
3. Click **Save study settings**.

Only the result types found in your uploaded data are listed. If the list is empty, upload results first. Each ticked type gets its own assessment page; the [pretest](pretest.md) shows one example of each.

## What participants see

In the box **What participants see**:

- **Show the web address (URL) of each result**: shows the web address of each result. It can influence judgements (e.g. a well-known brand). Leave it off for a blind assessment. Always on in Live Link mode ("Forced by Live Mode").
- **Show the sources cited in AI answers**: shows the sources an AI Overview cites below the answer.
- **Also assess results whose page could not be saved**: see [Pages that could not be saved](assessment-settings.md#pages-that-could-not-be-saved).

The language of buttons and hints and the title participants see are set elsewhere, see [Participants](participants.md#language-and-own-texts).

## Saving settings

Most settings on the study page are kept only after you click **Save study settings** at the bottom of the page.

- When you have unsaved changes, a bar says "You have unsaved changes". Click **Save Now**.
- If you click a link that leaves the page (e.g. **Pretest**), RAT asks first. Choose **Save and continue**, **Leave without saving** or **Stay here**.
- **Edit participant texts** only takes over your changes into the page. Click **Save study settings** afterwards.
- The main questions and both surveys are saved from their dialog (**Save questions**, see [Questions and surveys](questionnaire.md)). URL filters are saved on their own page (**Save Filters**).

If participants have already answered, changes to questions, result types or limits apply only to answers given from now on. Results that no longer fit the new settings are removed from the participants' open work. Note such changes in your methods section.

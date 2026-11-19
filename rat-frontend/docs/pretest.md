# Pretest

Only for the scenarios **Human Assessment** and **Hybrid**. Optional, but recommended before you [invite participants](participants.md#invite-participants).

The pretest walks you through all pages of your study as a participant would see them. Nothing is saved: no participant is created, no answers are stored, and your results stay untouched. You stay signed in to RAT.

## Run the pretest

1. Save your settings first (**Save Study Configurations**). The pretest shows the saved state.
2. On the study page, go to **Launch & Invite Participants**, box **Pretest & Preview**.
3. Click **Run full pretest**. It opens in a new tab.
4. A blue bar at the top says "Pretest Step 1 of ...", lists all steps and has **Back** and **Next**. You can also click a step to jump to it.
5. Click **Finish pretest** on the last step, or **Exit** at any time, to go back to the study page.

The steps are, in this order and only if you have set them up:

- **Start page** (always; with your welcome text, if set)
- **Consent**
- **Pre-survey**
- **Assessment**: one page for each result type you assess, e.g. "Assessment: Organic result", with an example result
- **Post-survey**
- **End page**

If there is no example yet for a result type (e.g. no page has been saved yet), the bar says "No items yet for: ..." and leaves that page out.

You can run the pretest before the invitation link is unlocked, e.g. while RAT is still saving pages.

To look at one page only, use the buttons under **Or open single pages**: **Test Start Page**, **Test Pre-Survey**, **Test Assessment**, **Test Post-Survey** and **Test End Page**.

Do not test with your own invitation link while you are signed in: starting there signs you out of RAT. If you want to test the real flow, including name and code, open the invitation link in a private browser window. This creates a real participant with real answers; delete it afterwards in the participant list (see [Follow your study](monitoring.md)).

## What to check

Go through the pretest once yourself and ideally once with a colleague who does not know the study.

- **Texts:** Is the [task description](study-setup.md#task-description) clear? Is `[QUERY]` replaced by the search query? Are the welcome text, consent text and end page right?
- **Language:** Are buttons and hints in the [language](participants.md#language-and-own-texts) you chose? Check templates other than English and German with a native speaker.
- **Title:** Do participants see the right [title](participants.md#title-for-participants), not an internal study name?
- **Questions:** Do all questions fit every result type? Are the answers in a sensible order, and are the [values](questionnaire.md#labels-and-values) numbers where you want averages or agreement?
- **Result pages:** Does each result type show what participants need, e.g. the saved page, the AI Overview with or without its sources, the web address or not (see [What participants see](study-setup.md#what-participants-see))?
- **Surveys:** Are the right questions marked **Required**?
- **Time:** How long does one result take? Multiply by the results per participant (see [Limits](assessment-settings.md#limits)) and tell participants the expected duration, e.g. in the welcome text.
- **Panels:** If you use a panel, check that the [completion link](participants.md#completion-link) is set.

Change what you need, click **Save Study Configurations** and run the pretest again.

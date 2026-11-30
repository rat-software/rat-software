# Participants

Only for the scenarios **Human Assessment** and **Hybrid**. Participants are anonymous: RAT gives each one a name such as `user12` and a 4-digit code.

What a participant goes through: start page with your welcome text (invitation link) → consent (if set) → name and code → pre-survey (if set) → results → post-survey (if set) → end page with your completion text.

## Welcome page

Optional. Your own introduction, shown on the start page that the invitation link opens - instead of the general
sentence "Welcome! In this study you rate search results.". So participants are welcomed once, with your words.

1. In step 3 "Before and after the assessment", switch on **Show a welcome text on the start page**.
2. Write the text in **Welcome text**, e.g. what the study is about and how long it takes. You can use Markdown.
3. Click **Save study settings**.

Participants from a panel link (e.g. Prolific) skip the start page; they see your welcome text once on a page of
its own before the first question.

The end page works the same way: with your own **End page text** participants see only your text; without it
they see a short standard thank-you.

## Consent

Optional. If you fill in **Consent text (optional)**, participants see this text first and must agree before they answer anything.

- Participants click **I agree and want to take part** or **I do not agree**.
- With a consent text, consent comes before a name and code are created. Declining stores nothing.
- The time of the consent is in the export.
- Typical content: purpose of the study, which data are stored and for how long, that taking part is voluntary, how to withdraw, contact.

Leave the field empty for no consent step. If a participant asks for their data to be deleted, delete them in the participant list (see [Follow your study](monitoring.md)).

## Language and own texts

Buttons, hints and messages on the participant pages (the fixed texts around your own texts) are shown in the **Language of the participant pages** (step 3 "Before and after the assessment" on the study page): English, Deutsch, Español, Français, Italiano, Nederlands or Polski. Your own texts (questions, welcome text, surveys, consent) are shown as you write them.

English and German are complete. The other languages are templates: have them checked by a native speaker.

This is optional: with English or German you usually do not need to change anything. To change single texts or to use another language:

1. Choose the closest language.
2. Click **Edit participant texts (optional)**. The texts are grouped by the page they appear on (start page, consent, assessment page, end page ...); the search field finds a text quickly. Each row shows the English text and, in grey, the text in the chosen language.
3. Type your own text where you want a change. Empty fields keep the language's text. Keep words in curly brackets such as `{current}`: they are replaced by numbers.
4. Click **Done**, then **Save study settings**.

Your own texts apply to this study only. **Save texts as file** and **Load texts from file** move them to another study. **Copy Study Design** keeps them too.

## Title for participants

Optional. Participants see the study name unless you fill in **Title participants see (optional)**, next to the participant language. Use it if the study name is internal, e.g. "Pilot group B".

## Invite participants

1. Go to **Launch & Invite Participants**.
2. Click **Get Participant Invitation Link**. (If the button says **Participant Invitation Locked**, see [When participants can join](#when-participants-can-join).)
3. Click **Copy** and send the link, e.g. by e-mail or on a course page.

Participants open the link, click **Start the study** and get their name and code.

If you open your own link while signed in to RAT, you see a hint: starting there would sign you out. Use the [pretest](pretest.md) or open the link in a private browser window.

## Phones

Studies are made for a computer or tablet: on a phone neither the pages nor the questions can be shown well enough,
and answers from phones would not be comparable. RAT checks the screen when someone opens the invitation link (the
shorter side of the screen below 600 px counts as a phone; a narrow window on a laptop does not). On a phone the
page says, in the study language, that the study is made for a computer or tablet, and offers the link to copy.
Nobody is registered, so these visits do not count as participants. Results of phone searches are still possible:
participants see the phone pages phone-sized on their computer.

## Panels such as Prolific

Use the second link in the invitation dialog, under **For Prolific (or another panel)**. It adds `PROLIFIC_PID`, `STUDY_ID` and `SESSION_ID`.

1. Copy the link and use it as the study URL in Prolific.
2. Enter the Prolific completion URL as the [completion link](#completion-link).
3. Allow only desktop devices in Prolific (screening for devices), so people on phones do not take the place
   in the first place (see [Phones](#phones)).

Panel participants go straight into the study; their panel ID is saved. Opening the link again continues where they stopped. For other panels, add the participant ID as `?pid=...` to the normal invitation link.

## Completion link

Two optional fields decide what finished participants see:

- **End page text**: shown on the end page, e.g. with a reward code. Empty: a short standard thank-you.
- **Completion link of a panel (optional)**, under **Launch & Invite Participants**: e.g. `https://app.prolific.com/submissions/complete?cc=...`. Copy it from the panel; it must start with `https://`.

With a completion link, finished participants see a button such as **Return to Prolific** and are sent back after 5 seconds. "Finished" means: nothing left to assess for them (their limit is reached or no more results are open to them) and the post-survey answered.

## When participants can join

The invitation link takes participants only when:

- the study has at least one question,
- at least one result type to assess is saved, and
- there are results that can be assessed, and
- without Live Link mode: every page of the result types participants assess is saved or given up for good (100 % on the study page).

When pages could not be saved, the study page offers two ways under **Launch & Invite Participants**:

1. **Invite now.** These results are left out - or opened live, if **Also assess results whose page could not be saved** is on.
2. **Recapture them first** with the browser extension ([how](upload.md#pages-that-could-not-be-saved)), then invite.

Recapturing after the start also works: recaptured results go to new participants first, because they have the fewest ratings. Note in your methods section which pages were saved later.

Before that, participants see "This study is not open yet." and nobody is registered. The study page lists what is missing under **Launch & Invite Participants**. Unsaved settings also lock the invitation button. After [archiving](copy-archive.md), the link no longer works.

## Continue later

Participants do not have to finish in one go.

- On the page with their name and code, **Save Details** downloads a text file with both and a return link.
- To continue, they open the invitation link, click **I have taken part before** and enter name and code. Capitals and spaces are ignored.
- After 10 wrong codes, login is blocked for 15 minutes.
- Lost the code? Start again with the invitation link. The earlier answers stay saved, under the old name.
- Panel participants simply open the panel link again.

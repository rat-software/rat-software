# RAT documentation

RAT (Result Assessment Tool) helps you collect search engine results and study them. Participants can assess the results with your questions, classifiers can analyse them automatically, or both. The words used in these pages are explained in the [glossary](glossary.md).

## How RAT works

A study in RAT has four steps:

1. **Find search queries (optional).** The [Query Sampler](query-sampler.md) suggests search queries from a few seed keywords.
2. **Collect results.** The [browser extension](extension.md) enters your search queries into search engines such as Google or Bing and saves the results on your computer. You run a study session in the extension and download its results file.
3. **Upload the results to a study.** On the study page you [upload the results file](upload.md). Unless you use [Live Link mode](study-setup.md#live-link-mode), RAT then saves a copy of every result page (screenshot and HTML) in the background.
4. **Assess, classify, analyse.** Depending on the scenario, participants assess the results, classifiers analyse the saved pages, or both. You follow the progress, look at the [analysis](analysis.md) and download the [export](export.md).

The extension works without a study as well: you can collect results and only use the downloaded files.

## Which scenario fits my study

You choose the scenario on the study page in the box **Choose the scenario**.

| Scenario | In the menu | Use it when | Participants | Classifiers |
| --- | --- | --- | --- | --- |
| Human assessment | Human Assessment Studies | People should judge the results, e.g. relevance or credibility. | yes | no |
| Automatic classification | Automatic Classification of Results | You want scores for the pages, e.g. SEO score or readability, or an LLM task. | no | yes |
| Hybrid | Hybrid Research (Automated Classifiers + Human Assessment) | You want both and want to compare them. | yes | yes |

Things to know:

- Classifiers need saved pages. Live Link mode is only available in the human assessment scenario.
- In Live Link mode participants see the current web page, not the page as RAT saved it around the time of the search. The study can start at once.
- You can collect and upload results before you choose a scenario.

## Where to start

- **New to RAT:** read [How RAT works](#how-rat-works) and the [glossary](glossary.md).
- **You need search queries:** [Query Sampler](query-sampler.md).
- **You want to collect results:** [Browser extension](extension.md), then [Upload results](upload.md).
- **You prepare a human assessment:** [Set up a study](study-setup.md), [Questionnaire](questionnaire.md), [Assessment settings](assessment-settings.md), [Pretest](pretest.md), [Participants](participants.md).
- **You want automatic analysis:** [Classifiers](classifiers.md).
- **Your study is running:** [Monitoring](monitoring.md), [Analysis](analysis.md), [Export](export.md).
- **You want to reuse or close a study:** [Copy and archive](copy-archive.md).
- **You run the RAT server:** [For administrators](admin.md).

The "Ready to start?" box on every study page shows what is still missing. **Go there** next to an item opens the
place on the page where you set it (folded cards open by themselves), **help** the matching help page.

## Getting started

- **Example study.** A new account gets a ready-to-try example study: three search queries with web results and
  AI answers, a relevance question and short questionnaires. Run the pretest, take part yourself and look at the
  analysis - then delete it. **Try the example study** on the dashboard (as long as you have no study) or account menu (your e-mail address) → **Add the example study** brings it back.
  The example opens the live websites and has no saved pages, so it has no classifiers: to try
  [classifiers](classifiers.md), upload your own results from the browser extension.
- **Setup assistant.** **New study** opens a short chat: what you want to find out, what participants see, how the
  results are shared out. It sets up the scenario, result types, questions and questionnaires, and tells you the
  next step. Everything can be changed on the study page afterwards. **Start empty instead** creates a study with
  just a name; RAT remembers your choice.
- **Page tour.** The first study page you open shows a short tour. The button **Page tour** next to **Actions** at
  the top of every study page shows it again.
- **Switch it off.** Account menu → **Getting-started help: on/off** switches off the assistant, the tour and the
  tips on the study page. The small question marks stay.

# Classifiers and LLM tasks

Classifiers analyse the saved pages of your results automatically, without participants. You use them in
the scenarios **Automatic classification** and **Hybrid**. You find them on the study page in the section
**Automated Classifiers**.

Classifiers need saved pages. They cannot run in Live Link mode (see [glossary](glossary.md)).

## Built-in classifiers

Tick the classifiers you want and click **Save study settings**. The tags under each name show for
which result types it works. **Description** opens a short explanation and a link to the knowledge base.

| Classifier | What it measures | Values |
|---|---|---|
| SEO Score | How likely the page is optimized for classic search engines. It checks technical SEO (e.g. HTTPS, sitemap, structured data), content (e.g. keywords, headings, links), user experience (e.g. load time, mobile view) and meta elements (e.g. title, description). | 0-100, with a label from "most probably not optimized" to "most probably optimized" |
| GEO Score | How likely the page is optimized for AI search (generative engine optimization), e.g. for AI Overviews. It checks authority (e.g. sources, named entities, figures), readability and semantics (e.g. paragraphs, FAQ elements), structure (e.g. headings, lists, tables) and a technical baseline. | 0-100, with a label from "poorly" to "highly GEO optimized" |
| Readability Score | How easy the text is to read, with the Flesch Reading Ease formula. Higher = easier. About 60-70 is plain language; under 30 is very difficult (academic). | 0-100 |

Good to know:

- The scores are estimates from rules. They show tendencies; they do not prove that a page was optimized.
- Readability works for English and German texts with at least 100 words. Other pages are skipped.
- RAT sends you an e-mail when the classification is finished (see
  [E-mail notifications](export.md#e-mail-notifications)).
- The results are on the [analysis page](analysis.md#classifier-results) and in the
  [export](export.md).

## LLM tasks

An LLM task is your own instruction to a large language model. The model reads the text (or the HTML) of
each saved page and answers with a code, e.g. PRO, CONTRA or NEUTRAL.

1. Switch on **Use a language model (LLM) with your own prompts**.
2. Click **Add LLM Analysis Task**.
3. Fill in the fields:
   - **Display Name / Column Title**: the name of the task, e.g. `Stance`.
   - **API Base URL**, **API Key**, **Model Identifier**: see [Connection and costs](#connection-and-costs).
   - **Target Data**: all compatible result types, or only organic results, AI answers or AI sources.
   - **Input Format**: **Text** (the visible text of the page) for questions about the content; **HTML**
     for questions about links, advertising or the layout. HTML is the page with its links (including
     `rel="nofollow"` / `"sponsored"`), images and structure, without scripts, styles and the page head: about
     a tenth of the raw source code, but still several times the text. For AI answers both give the answer.
   - **Max Input Length (Chars)**: the page text or HTML is cut after this many characters (default 3000 for
     text, 15000 for HTML).
   - **Max. answer length (tokens)**: length of the answer (default 500). If the model reaches it, the
     answer is cut off and RAT asks again, which costs time and API credit. The study page then shows at the
     task how many answers were cut off: raise the value. Models that write a reason first need more.
   - **Analysis Prompt / Instructions**: your instruction. `{query}` is replaced by the search query. The
     page text is added after the prompt.
   - **System Prompt / Role Definition** (optional): the role of the model.
   - **Active (run this task)**: switch off to keep a task without running it.
4. Click **Test Connection**, then **Save Task**.
5. Click **Save study settings**. Only then is the task saved.

The model must answer with one JSON object. Each field becomes a column in the export (sheet "Classifier
Indicators", columns `Value_<field>`).

Important: if you rename or delete a task, its results in this study are deleted.

## Prompt templates

In the task window, **Start from a template (optional)** offers ready prompts:

- Stance towards the search query (pro / contra / neutral)
- Tone (positive / negative / neutral / mixed)
- Type of page (news, shop, forum, guide, ...)
- Commercial intent and advertising
- Does the page answer the search query?
- Quality indicators of health information
- Topic coding with your own categories (edit before use)
- Short summary and keywords (free text, not for statistics)
- Outgoing links: affiliate, sponsored and advertising links (HTML input)

Adapt the category definitions to your research question. Clear, short definitions give better codes.

## Connection and costs

RAT works with every service that uses the OpenAI-compatible API, in the cloud or on your own computer.
**Setup Guide (Ollama & Cloud APIs)** explains both ways.

- **API Base URL**: the address of the service, e.g. `https://openrouter.ai/api/v1` or
  `https://api.openai.com/v1`. It must end with `/v1`. The RAT server calls this address, so a local model
  needs a public tunnel (e.g. ngrok).
- **Model Identifier**: the model name exactly as the provider writes it.
- **API Key**: from your provider. Local models (Ollama) need none. RAT stores the key encrypted. Leave
  the field empty to keep a saved key.

Costs: cloud providers charge per token, and RAT does not show the costs. Each active task runs once for
every result of its target type. Longer input, longer answers and more tasks cost more. Try a task on a
small study first and check the costs in your provider account. Local models cost nothing but are slower.

Failed calls show as *Error* on the analysis page. Fix the cause (e.g. credit, model name) and click
**Retry Errors**.

## Check the LLM against people

An LLM codes fast but makes mistakes. Before you use its codes, check a sample by hand, e.g. 100 pages
coded by people, and report the agreement.

RAT can do this for you in a **Hybrid** study:

1. Create a yes/no or single choice question whose answer options use the same categories as the LLM
   field, e.g. PRO / CONTRA / NEUTRAL.
2. Let participants rate a sample of the results.
3. On the analysis page, the card [Agreement](analysis.md#agreement) shows "LLM compared with the
   participants": the share of the same code and Krippendorff's alpha.

RAT compares the LLM with the majority answer of the participants per result. Results where the
participants are tied are left out. If agreement is low, sharpen the category definitions and run the
task again.

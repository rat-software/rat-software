# Query Sampler

The Query Sampler suggests search queries for your study. You give it a few seed keywords; it asks the Google Ads API for related search queries and their average monthly search volume. It is optional: if you already have your search queries, go straight to the [browser extension](extension.md).

To start: click **New Query Sampler Study** in the top menu.

## Seed keywords

1. Enter a **Name** and, optionally, a **Description**.
2. Choose **Country** and **Language** (see below).
3. Enter your **Seed Keywords**, one per line, e.g. `coffee health`.
4. Optional: under **List of queries (csv)**, upload a CSV file with a column named `query`. **Download CSV Template** gives you an example file. RAT shows the first 10 rows as a preview. The search queries from the file are added to those in the text field.
5. Click **Create Study**.

Notes:

- The **Seed Keywords** field must contain at least one keyword, even if you also upload a CSV file.
- Duplicate keywords are removed.
- Use short, typical search queries as seed keywords. Very specific seed keywords return few ideas.
- To add seed keywords later, open the Query Sampler study, click **Edit** and use **Add New Seed Keywords**. They use the same country and language as the existing ones.

## Country and language

Country and language decide for which market the suggestions and search volumes are calculated, e.g. Germany and German.

- Each Query Sampler study has one country and one language. For another combination, create another Query Sampler study.
- These settings only affect the suggestions. When you collect results, you choose the country and language again for each search engine in the extension.

## Progress

After **Create Study**, RAT opens the Query Sampler study page.

- **Generation Progress** shows how many seed keywords have been processed, e.g. "3 of 10 seed keywords processed".
- Depending on the number of seed keywords, this takes a few minutes up to several hours. You can close the page and come back later. Your Query Sampler studies are listed on the dashboard.
- **Seed Keywords & Targeting** lists your seed keywords with country and language.
- **Keyword Ideas** shows how many search queries were found so far.

## Next step

1. Click **Download Keyword Ideas**. You get an Excel file with the columns "Seed Keyword", "Keyword Idea", "Monthly Searches (avg)" and "Competition".
2. Choose the search queries for your study, e.g. the most searched ideas per seed keyword. Write down how you chose them for your methods section.
3. In the [browser extension](extension.md#collect-search-results), click **+ New Study Session** and paste the search queries under **Queries (one per line)**, or drop a CSV or TXT file with them into the field.
4. Collect the results and [upload them](upload.md) to a RAT study.

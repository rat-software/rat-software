/*
 * Prompt templates for the LLM classifier (study page: "Add LLM Analysis Task" -> "Start from a template").
 *
 * How the classifier uses a task (rat-backend/classifier/classifiers/universal_llm):
 *   - {query} in the prompt is replaced by the search query of the result
 *   - the visible text of the page (or of the AI answer) is appended after the prompt ("Text: ..."); with
 *     input_format 'html' the cleaned HTML of the page instead ("HTML: ...": links, images, structure)
 *   - the model must answer with one JSON object; in the export (sheet of the classifier indicators,
 *     indicator LLM_<display name>) every key of the JSON format in the prompt becomes a column
 *     Value_<key>, e.g. Value_reasoning and Value_stance
 *
 * To add a template, add an object to the list: id, group, title, description, display_name,
 * prompt, system_prompt, target_type ('all' | 'organic' | 'ai_overview' | 'ai_source'), max_tokens;
 * optional input_format ('text' | 'html') and max_context (characters; default 3000, 15000 for 'html').
 */
window.RAT_LLM_TEMPLATES = [
  {
    id: 'stance',
    group: 'Position and tone',
    title: 'Stance towards the search query (pro / contra / neutral)',
    description: 'Does the page argue for or against what the search query asks about? Useful for controversial or health-related queries ("is coffee healthy").',
    display_name: 'Stance',
    target_type: 'all',
    max_tokens: 500,
    system_prompt: 'You are an expert data analyst specialized in media studies and stance detection. Your task is to analyze the provided text and determine its stance regarding the specified Target Question.',
    prompt: [
      'Target Question / Search Query: "{query}"',
      '',
      'Task: Analyze the following text and determine its stance regarding the Target Question above.',
      '',
      'Classes definition:',
      'PRO: The text supports, advocates for, or highlights positive aspects of the Target Question.',
      'CONTRA: The text opposes, criticizes, or highlights negative aspects/risks regarding the Target Question.',
      'NEUTRAL: The text is purely informative, balanced without taking a side, or unrelated.',
      '',
      'You MUST output your response ONLY as valid JSON in this exact format:',
      '{',
      '  "reasoning": "1-2 sentences explaining why this stance was chosen.",',
      '  "stance": "PRO"',
      '}'
    ].join('\n')
  },
  {
    id: 'sentiment',
    group: 'Position and tone',
    title: 'Tone (positive / negative / neutral / mixed)',
    description: 'The overall emotional tone of the text, independent of the search query.',
    display_name: 'Tone',
    target_type: 'all',
    max_tokens: 500,
    system_prompt: 'You are an expert in content analysis. You judge the overall tone of texts carefully and consistently.',
    prompt: [
      'Task: Determine the overall tone of the following text.',
      '',
      'Classes:',
      'POSITIVE: mainly favourable, optimistic or approving language.',
      'NEGATIVE: mainly critical, alarming or disapproving language.',
      'NEUTRAL: factual, descriptive language without clear evaluation.',
      'MIXED: clearly positive and clearly negative parts of similar weight.',
      '',
      'Answer ONLY with valid JSON in this format:',
      '{',
      '  "reasoning": "1-2 sentences explaining the decision.",',
      '  "tone": "NEUTRAL"',
      '}'
    ].join('\n')
  },
  {
    id: 'page_type',
    group: 'Who publishes what',
    title: 'Type of page (news, shop, forum, guide, ...)',
    description: 'What kind of website or page the result is. Useful to describe the composition of search results.',
    display_name: 'Page Type',
    target_type: 'organic',
    max_tokens: 500,
    system_prompt: 'You are an expert in web genres and information sources. You classify web pages by their type.',
    prompt: [
      'Task: Classify the type of the web page whose text follows. It was found for the search query "{query}".',
      '',
      'Classes (choose exactly one):',
      'NEWS: journalistic article of a news outlet or magazine.',
      'SHOP: online shop or product page where something can be bought.',
      'FORUM: discussion forum, Q&A site or comment thread with user posts.',
      'GUIDE: advice or how-to page, comparison or test portal.',
      'ENCYCLOPEDIA: reference work such as Wikipedia or a dictionary.',
      'GOVERNMENT: page of a public authority, ministry or public institution.',
      'SCIENCE: scientific article, university or research institute.',
      'COMPANY: company or brand page that is not mainly a shop.',
      'NGO: association, foundation, patient organisation or other non-profit.',
      'BLOG: personal or professional blog.',
      'VIDEO: video platform page.',
      'OTHER: none of the above.',
      '',
      'Answer ONLY with valid JSON in this format:',
      '{',
      '  "reasoning": "1-2 sentences naming the clues you used.",',
      '  "page_type": "NEWS"',
      '}'
    ].join('\n')
  },
  {
    id: 'commercial',
    group: 'Who publishes what',
    title: 'Commercial intent and advertising',
    description: 'Does the page sell something, earn commission (affiliate links) or present advertising as editorial content?',
    display_name: 'Commercial Intent',
    target_type: 'organic',
    max_tokens: 500,
    system_prompt: 'You are an expert in online marketing and media literacy. You recognise commercial intentions behind web content.',
    prompt: [
      'Task: Determine the main commercial intention of the following web page.',
      '',
      'Classes (choose exactly one):',
      'SELLS: the page itself sells products or services (shop, booking, offer with price).',
      'AFFILIATE: the page recommends products and links to shops, typically earning commission ("best ... 2025", tests with buy buttons).',
      'ADVERTORIAL: advertising written like an editorial article, often marked "sponsored", "advertisement" or "in cooperation with".',
      'LEAD: the page mainly collects contacts (newsletter, consultation request, download for e-mail address).',
      'NONE: no recognisable commercial intention.',
      '',
      'Answer ONLY with valid JSON in this format:',
      '{',
      '  "reasoning": "1-2 sentences naming the clues you used.",',
      '  "commercial_intent": "NONE"',
      '}'
    ].join('\n')
  },
  {
    id: 'answers_query',
    group: 'Relevance and quality',
    title: 'Does the page answer the search query?',
    description: 'A first relevance judgement: does the text answer what the searcher asked for?',
    display_name: 'Answers Query',
    target_type: 'all',
    max_tokens: 500,
    system_prompt: 'You are an experienced relevance assessor for search engine evaluation.',
    prompt: [
      'Search query: "{query}"',
      '',
      'Task: Judge whether the following text answers the search query.',
      '',
      'Classes:',
      'YES: the text answers the query directly and sufficiently.',
      'PARTLY: the text contains some relevant information but leaves important parts open.',
      'NO: the text does not answer the query (off-topic, only advertising, error page, ...).',
      '',
      'Answer ONLY with valid JSON in this format:',
      '{',
      '  "reasoning": "1-2 sentences explaining the decision.",',
      '  "answers_query": "PARTLY"',
      '}'
    ].join('\n')
  },
  {
    id: 'health_quality',
    group: 'Relevance and quality',
    title: 'Quality indicators of health information',
    description: 'Simple checks inspired by quality criteria for health information (e.g. DISCERN, HONcode): sources, risks, author, date, advice to see a professional.',
    display_name: 'Health Info Quality',
    target_type: 'organic',
    max_tokens: 500,
    system_prompt: 'You are an expert in health communication and the quality of health information on the web.',
    prompt: [
      'Task: Check the following web page text for these quality indicators. Answer each with true or false,',
      'based only on what the text shows.',
      '',
      'cites_sources: the text refers to studies, guidelines or other named sources.',
      'mentions_risks: the text mentions risks, side effects or limitations.',
      'advises_professional: the text advises consulting a doctor, pharmacist or other professional.',
      'author_named: an author or responsible expert is named.',
      'date_given: a date of publication or last update is given.',
      '',
      'Answer ONLY with valid JSON in this format:',
      '{',
      '  "cites_sources": true,',
      '  "mentions_risks": false,',
      '  "advises_professional": true,',
      '  "author_named": false,',
      '  "date_given": true',
      '}'
    ].join('\n')
  },
  {
    id: 'custom_categories',
    group: 'Your own coding scheme',
    title: 'Topic coding with your own categories (edit before use)',
    description: 'A skeleton for your own codebook: replace the example categories with yours, each with a short, clear definition.',
    display_name: 'Topic',
    target_type: 'all',
    max_tokens: 500,
    system_prompt: 'You are a careful content analyst. You apply the given codebook strictly and choose the category that fits best.',
    prompt: [
      'Search query: "{query}"',
      '',
      'Task: Assign the following text to exactly one category of this codebook.',
      '',
      'Categories (REPLACE these examples with your own codebook):',
      'HEALTH: the text is mainly about health effects.',
      'ENVIRONMENT: the text is mainly about environmental or climate aspects.',
      'ECONOMY: the text is mainly about prices, markets or companies.',
      'OTHER: none of the categories fits.',
      '',
      'Answer ONLY with valid JSON in this format:',
      '{',
      '  "reasoning": "1-2 sentences explaining the decision.",',
      '  "category": "OTHER"',
      '}'
    ].join('\n')
  },
  {
    id: 'summary',
    group: 'Describe the content',
    title: 'Short summary and keywords',
    description: 'A two-sentence summary and up to five keywords per page, e.g. to get an overview of large result sets. Free text: not suited for statistics.',
    display_name: 'Summary',
    target_type: 'all',
    max_tokens: 500,
    system_prompt: 'You summarise texts briefly, neutrally and accurately, without adding information.',
    prompt: [
      'Task: Summarise the following text in at most two sentences and give up to five keywords.',
      'Write in the language of the text.',
      '',
      'Answer ONLY with valid JSON in this format:',
      '{',
      '  "summary": "At most two sentences.",',
      '  "keywords": "keyword 1, keyword 2, keyword 3"',
      '}'
    ].join('\n')
  },
  {
    id: 'links',
    group: 'Commercial content',
    title: 'Outgoing links: affiliate, sponsored and advertising links (HTML)',
    description: 'Reads the links of the page (HTML input): how many lead to other sites, whether there are affiliate or advertising links and whether they are marked (rel="sponsored" / "nofollow", a notice in the text).',
    display_name: 'Links',
    target_type: 'organic',
    input_format: 'html',
    max_context: 15000,
    max_tokens: 500,
    system_prompt: 'You are an expert in web content analysis. You analyse the links in the HTML code of a web page.',
    prompt: [
      'Task: Analyse the links (<a href>) in the following HTML code of a web page.',
      '',
      'Definitions:',
      'OUTGOING: a link to another website (another domain than the page itself).',
      'AFFILIATE: a link through which the page earns money per click or sale, e.g. via an affiliate network',
      '(awin, tradedoubler, amazon tag=, ...), a redirect such as /go/ or /out/, or a price comparison.',
      'MARKED: the commercial links carry rel="sponsored" or rel="nofollow", or the text says that the page',
      'earns money with links (e.g. "affiliate link", "Werbung", "Anzeige").',
      '',
      'Answer ONLY with valid JSON in this format:',
      '{',
      '  "reasoning": "1-2 sentences on what you found.",',
      '  "outgoing_links": "about how many outgoing links (a number)",',
      '  "affiliate_links": "YES or NO",',
      '  "advertising_marked": "YES, NO or NOT_APPLICABLE (no affiliate or advertising links)"',
      '}'
    ].join('\n')
  }
];

/**
 * The interaction rules in the 14 languages the engines offer (en, de, fr, it, es, pt, nl, sv, no, da, fi, pl, ru, ja).
 * Checked live on Google (de, fr, pl, Nov 2026): the AI overview's "show more" button is [jsname="rPRdsc"] and the
 * sources button .N4Jf1d, both with aria-expanded, in every language. In Polish the sources button had no text, only
 * the aria-label "Pokaż wszystkie powiązane wyniki", which no keyword matched, so the sources stayed closed.
 */
const fs = require('fs');
const path = require('path');

const EXT = path.resolve(__dirname, '../rat-extension');
const read = (f) => fs.readFileSync(path.join(EXT, f), 'utf8');
const engine = (f) => JSON.parse(read(`engines/${f}`));
const content = read('content.js');
function fn(name) {
    const start = content.indexOf(`function ${name}(`);
    let depth = 0, i = content.indexOf('{', start);
    for (; i < content.length; i++) { if (content[i] === '{') depth++; else if (content[i] === '}' && --depth === 0) break; }
    return new Function(`${content.slice(start, i + 1)}; return ${name};`)();
}
const GOOGLE = ['google.json', 'google_mobile.json', 'google_not_personalized.json', 'google_not_personalized_mobile.json'];
const LANGS = ['en', 'de', 'fr', 'it', 'es', 'pt', 'nl', 'sv', 'no', 'da', 'fi', 'pl', 'ru', 'ja'];

test('the engines offer these 14 languages', () => {
    ['google.json', 'bing.json', 'youtube.json'].forEach(f => expect(engine(f).request.supportedLanguages.map(l => l.code)).toEqual(LANGS));
});

describe('Google: AI answer and sources open in every language', () => {
    test.each(GOOGLE)('%s expands by structure first', (f) => {
        expect(engine(f).behavior.aiExpandStructureSelectors).toEqual(['[jsname="rPRdsc"][aria-expanded="false"]', '.N4Jf1d[aria-expanded="false"]']);
    });

    test('structure selectors come first and need no keyword; open buttons are left alone', () => {
        const trusted = content.slice(content.indexOf('if (kind === "expand")'));
        const scripted = content.slice(content.indexOf('async function performHumanActions'));
        expect(trusted).toContain('for (const sel of [...structural, ...(b.aiExpandSelectors || [])])');
        expect(scripted).toContain('for (let sel of [...structural, ...(config.behavior.aiExpandSelectors || [])])');
        [trusted, scripted].forEach(part => {
            expect(part).toContain("getAttribute('aria-expanded') === 'true') continue");
            expect(part).toContain('!structural.includes(sel)');
        });
    });

    test('the keyword fallback knows "show more" and "show all" in every language', () => {
        const match = fn('matchesExpandKeyword');
        const kw = engine('google.json').behavior.aiExpandKeywords;
        ['Show more', 'Mehr anzeigen', 'Afficher plus', 'Mostra altro', 'Mostrar más', 'Mostrar mais', 'Meer weergeven', 'Visa mer',
         'Vis mer', 'Vis mere', 'Näytä lisää', 'Pokaż więcej', 'Показать ещё', 'もっと見る',
         'Show all', 'Alle anzeigen', 'Tout afficher', 'Visualizza tutto', 'Ver todo', 'Ver tudo', 'Alles weergeven', 'Visa alla',
         'Vis alle', 'Näytä kaikki', 'Pokaż wszystkie powiązane wyniki', 'Показать все', 'すべて表示']
            .forEach(t => expect([t, match(t, kw)]).toEqual([t, true]));
    });
});

describe('Google: pop-ups are closed in every language', () => {
    const kw = engine('google.json').behavior.popupDismissKeywords;
    test.each([['en', 'not now'], ['de', 'nicht jetzt'], ['fr', 'pas maintenant'], ['it', 'non ora'], ['es', 'ahora no'],
               ['pt', 'agora não'], ['nl', 'niet nu'], ['sv', 'inte nu'], ['no', 'ikke nå'], ['da', 'ikke nu'],
               ['fi', 'ei nyt'], ['pl', 'nie teraz'], ['ru', 'не сейчас'], ['ja', '後で']])('%s: %s', (lang, word) => {
        expect(kw).toContain(word);
        GOOGLE.slice(1).forEach(f => expect(engine(f).behavior.popupDismissKeywords).toEqual(kw));
    });
});

describe('closing offers of AI answers are removed in every language', () => {
    const drop = fn('dropFollowUpQuestion');
    const pattern = engine('google.json').selectors.ai_overview.text.followUpQuestion;
    const offers = {
        en: 'Would you like to know more about coffee?', de: 'Möchtest du mehr über Kaffee erfahren?',
        fr: 'Voulez-vous en savoir plus sur le café ?', it: 'Vuoi saperne di più sul caffè?',
        es: '¿Quieres saber más sobre el café?', pt: 'Quer saber mais sobre café?', nl: 'Wil je meer weten over koffie?',
        sv: 'Vill du veta mer om kaffe?', no: 'Vil du vite mer om kaffe?', da: 'Har du brug for flere oplysninger om kaffe?',
        fi: 'Haluatko tietää lisää kahvista?', pl: 'Czy chcesz dowiedzieć się więcej o kawie?',
        ru: 'Хотите узнать больше о кофе?', ja: 'コーヒーについてもっと詳しく説明しましょうか？',
    };
    test.each(Object.entries(offers))('%s', (lang, offer) => {
        expect(drop(`Kaffee ist ein Getränk.\n${offer}`, pattern)).toBe('Kaffee ist ein Getränk.');
    });

    test('answers that end with content stay', () => {
        ['Coffee is a drink.', 'Was ist Photosynthese?', 'Кофе — это напиток.', '光合成とは何ですか？', 'Possono bere caffè.']
            .forEach(last => expect(drop(`Intro.\n${last}`, pattern)).toBe(`Intro.\n${last}`));
        expect(engine('bing.json').selectors.ai_overview.text.followUpQuestion).toBe(pattern);
        expect(engine('bing_mobile.json').selectors.ai_overview.text.followUpQuestion).toBe(pattern);
    });
});

describe('labels in every language', () => {
    test('"About this result" is no source title', () => {
        const re = new RegExp(content.match(/const ABOUT_RESULT = \/(.*)\/i;/)[1], 'i');
        ['About this result', 'Informationen zu diesem Ergebnis', 'À propos de ce résultat', 'Informazioni su questo risultato',
         'Información sobre este resultado', 'Sobre este resultado', 'Over dit resultaat', 'Om det här resultatet', 'Om dette resultatet',
         'Om dette resultat', 'Tietoja tästä tuloksesta', 'Informacje o tym wyniku', 'Об этом результате', 'この結果について']
            .forEach(t => expect([t, re.test(t)]).toEqual([t, true]));
        ['Wikipedia', 'Planet Wissen', 'NDR'].forEach(t => expect(re.test(t)).toBe(false));
    });

    test('YouTube ads are recognised by their label in every language', () => {
        ['youtube.json', 'youtube_mobile.json'].forEach(f => {
            const s = engine(f).selectors;
            ['Gesponsert', 'Sponsored', 'Sponsorisé', 'Patrocinado', 'Sponsorizzato', 'Gesponsord', 'Sponsrad', 'Sponset',
             'Sponsoreret', 'Sponsoroitu', 'Sponsorowane', 'Реклама', 'スポンサー'].forEach(w => {
                expect(s.organic.excludeContainers.join(' ')).toContain(`[aria-label*='${w}']`);
                expect(s.ads.container).toContain(`[aria-label*='${w}']`);
            });
        });
    });
});

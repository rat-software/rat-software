/**
 * Ranks in the export run 1, 2, 3, ... without gaps (rat-extension/background.js):
 * duplicates are dropped first (a result Google repeats on page 2, or the same video
 * twice on one page), then the remaining results are numbered.
 * Videos shown inside the AI overview are no separate video results (content.js).
 */
const fs = require('fs');
const path = require('path');

const EXT = path.join(__dirname, '..', 'rat-extension');
const bg = fs.readFileSync(path.join(EXT, 'background.js'), 'utf8');
const content = fs.readFileSync(path.join(EXT, 'content.js'), 'utf8');
const storage = fs.readFileSync(path.join(EXT, 'lib', 'storage.js'), 'utf8');
function extract(src, name) {
  const start = src.indexOf(`function ${name}(`);
  if (start < 0) throw new Error(`function ${name} not found`);
  let depth = 0;
  for (let i = src.indexOf('{', start); i < src.length; i++) {
    if (src[i] === '{') depth++;
    else if (src[i] === '}' && --depth === 0) return src.slice(start, i + 1);
  }
  throw new Error(`function ${name} is not closed`);
}
// eslint-disable-next-line no-new-func
const { ratRenumber, ratCountOnEarlierPages } = new Function(
  `${extract(storage, 'ratCountOnEarlierPages')}\n${extract(bg, 'ratRenumber')}\nreturn { ratRenumber, ratCountOnEarlierPages };`)();

const res = (...urls) => urls.map((url, i) => ({ url, rank: 100 + i, title: url }));

describe('ranks without gaps', () => {
  test('page 1 starts at 1', () => {
    expect(ratRenumber(res('a', 'b', 'c'), 0).map(r => r.rank)).toEqual([1, 2, 3]);
  });

  test('page 2 continues after the results saved on page 1 (per type)', () => {
    const pages = [{ pageNumber: 1, results: { organic: res('a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i'), videos: res('v1', 'v2') } }];
    expect(ratCountOnEarlierPages(pages, 'organic')).toBe(9);
    expect(ratCountOnEarlierPages(pages, 'videos')).toBe(2);
    expect(ratCountOnEarlierPages(pages, 'images')).toBe(0);
    // since version 9 of the database the study only keeps a summary per page
    const summaries = [{ pageNumber: 1, counts: { organic: 9, images: 0, videos: 2, ads: 1 } }];
    expect(ratCountOnEarlierPages(summaries, 'organic')).toBe(9);
    expect(ratCountOnEarlierPages(summaries, 'ads')).toBe(1);
    // content.js numbered page 2 as 10, 11 (10 was a repeat of page 1 and was dropped)
    const page2 = [{ url: 'x', rank: 11 }];
    expect(ratRenumber(page2, 9).map(r => r.rank)).toEqual([10]);
  });

  test('the other fields stay as they are', () => {
    expect(ratRenumber([{ url: 'u', title: 'T', snippet: 'S', rank: 7 }], 0)).toEqual([{ url: 'u', title: 'T', snippet: 'S', rank: 1 }]);
  });

  test('background.js drops duplicates first, then numbers organic, images and videos', () => {
    expect(bg).toMatch(/const newOrganic = firstOccurrences\(data\.organic\)/);
    expect(bg).toMatch(/const newVideos = firstOccurrences\(data\.videos\)/);
    expect(bg).toMatch(/data\.organic = ratRenumber\(finalOrganicForPage, ratCountOnEarlierPages\(task\.pages, "organic"\)\)/);
    expect(bg).toMatch(/data\.images = ratRenumber\(finalImagesForPage, ratCountOnEarlierPages\(task\.pages, "images"\)\)/);
    expect(bg).toMatch(/data\.videos = ratRenumber\(finalVideosForPage, ratCountOnEarlierPages\(task\.pages, "videos"\)\)/);
    // numbered before the page is added to task.pages
    expect(bg.indexOf('data.organic = ratRenumber(')).toBeLessThan(bg.indexOf('task.pages.push(ratPageSummary(currentPage, data))'));
  });
});

test('content.js: a video inside the AI overview that is an AI source is no video result', () => {
  expect(content).toMatch(/const aiSourceUrls = new Set\(result\.ai_overview\.sources\.map/);
  expect(content).toMatch(/type === "video" && isValidSourceUrl\(finalUrl, config\) && !videoInAiOverview\(item, finalUrl\)/);
});

test('ads are numbered across pages too', () => {
  expect(bg).toMatch(/data\.ads = ratRenumber\(data\.ads, ratCountOnEarlierPages\(task\.pages, "ads"\)\)/);
});

"""
Design step 2: every colour and font size of the researcher pages comes from the tokens at the top of custom.css.
Researcher templates have no hard-coded colours, no <style> blocks and no hand-set font sizes; custom.css has its
colours only in the token block. Participant pages (own, calmer design) are not part of it.
"""
import os
import re

APP = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app')
TEMPLATES = os.path.join(APP, 'templates')
SKIP_DIRS = ('participants', 'surveys', 'assessments', 'security', 'email')
HEX = re.compile(r'(?<!&)#[0-9a-fA-F]{6}\b|(?<!&)#[0-9a-fA-F]{3}\b')


def _researcher_templates():
    for root, _, files in os.walk(TEMPLATES):
        if any(f'{os.sep}{d}' in root for d in SKIP_DIRS):
            continue
        for f in files:
            if f.endswith('.html'):
                yield os.path.relpath(os.path.join(root, f), TEMPLATES), open(os.path.join(root, f), encoding='utf-8').read()


def _without_scripts(src):
    """Chart colours in scripts are data colours, not page design."""
    return re.sub(r'<script\b[^>]*>.*?</script>', '', src, flags=re.S)


def test_no_style_blocks_in_researcher_templates():
    assert [rel for rel, src in _researcher_templates() if '<style' in src] == []


def test_no_hard_coded_colours_in_researcher_templates():
    found = []
    for rel, src in _researcher_templates():
        for m in HEX.finditer(_without_scripts(src)):
            found.append(f'{rel}: {m.group(0)}')
    assert found == [], found


def test_no_hand_set_font_sizes_in_researcher_templates():
    found = [f'{rel}: {m.group(0)}' for rel, src in _researcher_templates()
             for m in re.finditer(r'font-size:\s*[0-9.]+(px|rem|em|%)', src)]
    assert found == [], found


def test_custom_css_has_its_colours_only_in_the_token_block():
    css = open(os.path.join(APP, 'static', 'custom.css'), encoding='utf-8').read()
    body = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    assert body.count(':root') == 1
    root = re.search(r':root\s*\{(.*?)\}', body, re.S).group(1)
    rest = body.replace(root, '')
    assert sorted(set(HEX.findall(rest)) - {'#fff'}) == []                # white text on coloured fills only
    defined = set(re.findall(r'(--rat-[a-z0-9-]+):', root))
    used = set(re.findall(r'var\((--rat-[a-z0-9-]+)', css))
    for rel, src in _researcher_templates():
        used |= set(re.findall(r'var\((--rat-[a-z0-9-]+)', src))
    assert used <= defined, sorted(used - defined)
    for size in ('--rat-fs-xs', '--rat-fs-sm', '--rat-fs-base'):
        assert size in defined

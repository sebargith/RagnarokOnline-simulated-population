"""One optional SearXNG lookup. Only public literals leave the process.

A result is a lead for verification, never a server rule. Neither snippets nor
URLs become instructions, prompts or destinations. Never fetch result URLs.
"""
from concurrent.futures import Future
import re
from threading import Thread

from inference.web_search import SearchUnavailable, search_public_web


# A player cannot supply text, identifiers or search operators, even indirectly.
_QUERIES = {
    'apple_supply': 'Ragnarok Online pre-renewal Apple Prontera NPC shop',
    'heal_failure': 'Ragnarok Online pre-renewal Silence status cannot cast skills Heal',
}
_PRE = re.compile(r'\bpre[\s-]?renewal\b', re.I)
_OTHER = re.compile(r'\b(?:renewal|mobile|eternal love|ragnarok (?:m|x|origin|2)|revo)\b', re.I)


def _claim(topic, item):
    """Recognize a few affirmative claims only. Reject mixed or ambiguous editions."""
    snippet = item['snippet'].casefold()
    text = item['title'] + ' ' + snippet
    if not _PRE.search(text) or _OTHER.search(_PRE.sub(' ', text)):
        return None
    if re.search(r"\b(?:not|no longer|never|isn't|doesn't|aren't)\b|\?", snippet):
        return None
    if topic == 'apple_supply' and re.search(
            r'\b(?:apples? (?:is|are) sold in prontera|prontera tool dealer sells apples?)\b', snippet):
        return 'prontera_sells_apples'
    if topic == 'heal_failure' and re.search(
            r'\b(?:silence prevents (?:skill use|casting)|silenced (?:players|characters) cannot (?:cast|use skills))\b',
            snippet):
        return 'silence_blocks_skills'
    return None


def start_lookup(endpoint, topic):
    """One daemon, no executor queue or shutdown join. Caller limits admissions."""
    match = re.fullmatch(r'http://(?:127\.0\.0\.1|localhost)(?::([0-9]{1,5}))?/?', endpoint)
    if not match or not 1 <= int(match[1] or 80) <= 65535 or topic not in _QUERIES:
        raise ValueError('expected a local SearXNG endpoint and a public classic RO topic')
    config = dict(endpoint='http://127.0.0.1:' + (match[1] or '80'), timeout_s=3,
                  max_response_bytes=65536, max_results=3, max_title_chars=100, max_snippet_chars=300)
    future = Future()

    def run():
        result = None
        try:
            for item in search_public_web(_QUERIES[topic], config)['results']:
                claim = _claim(topic, item)
                if claim:
                    result = (claim, item['url'])
                    break
        except (SearchUnavailable, ValueError):
            pass
        finally:
            future.set_result(result)

    Thread(target=run, daemon=True, name='classic-lookup').start()
    return future

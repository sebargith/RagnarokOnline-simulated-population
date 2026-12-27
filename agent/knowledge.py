"""Optional private notebook for classic RO. Nothing here can issue a game request.

Consume only this character's observer stream and Life goal. Questions are
session-local. Retain the strongest short-lived evidence per topic, never
generated replies or raw chat. A review names what still needs checking, not
what to do. In particular a search hit cannot explain a server refusal.
"""
import json
from pathlib import Path
import re
import time

from agent.callouts import APPLE, FEW_APPLES, HEAL
from inference.classic_search import start_lookup


# (confidence, seconds). Confidence ranks provenance, not probability of success.
SOURCES = {'observed': (.95, 3600), 'policy': (.85, 600), 'party': (.45, 1800), 'web': (.2, 900)}
# topic -> category, possible evidence -> remaining check. No check is a bridge verb.
TOPICS = {
    'heal_sp': ('mechanics', {'no_sp': 'compare_sp_at_next_cast'}),
    'heal_failure': ('mechanics', {
        None: 'compare_next_skill_result', 'silence_blocks_skills': 'verify_status_at_next_cast'}),
    'novice_job': ('progress', {'job_10': 'verify_novice_job_level'}),
    'base_level': ('progress', {'target_level': 'compare_next_base_level'}),
    'gear': ('items', {'saving': 'compare_balance_with_reserve', 'funded': 'verify_shop_price_and_ownership'}),
    'apple_supply': ('items', {
        None: 'verify_next_restock', 'prontera_sells_apples': 'verify_prontera_shop_stock',
        'configured_shop': 'verify_configured_restock',
        'stock_rose_in_prontera': 'compare_next_prontera_restock'}),
    'field_risk': ('maps', {'died_here': 'compare_field_survival'}),
}
# Exact attributed reports only. No commands, questions, arbitrary slots or private messages.
REPORTS = {
    'i bought apples in prontera.': ('apple_supply', 'prontera_sells_apples'),
    'silence prevents casting.': ('heal_failure', 'silence_blocks_skills'),
}
WEB_GAP = 6 * 3600
QUESTION_TTL = 300


def _number(n):
    return type(n) in (int, float) and 0 <= n < 10**12


class Knowledge:
    def __init__(self, path, me, *, policy=None, endpoint=None, clock=time.time):
        self.path, self.me, self.endpoint, self.clock = Path(path), me, endpoint, clock
        self.records, self.questions = {}, {}
        self.sample = self.pending = None
        self.last_search = self.last_review = None
        self.dirty = self.closed = False
        self._load()
        self.restock = any((rule['do'].get('buy') or {}).get('item') == APPLE
                           for rule in (policy or {}).get('rules', ()))

    def _load(self):
        try:
            with self.path.open(encoding='utf-8') as f:
                data = json.loads(f.read(32768))
        except FileNotFoundError:
            return
        except (OSError, ValueError, RecursionError):
            data = None
        if not isinstance(data, dict) or data.get('owner') != self.me or data.get('version') != 1:
            # Fail closed for writes and network if ownership or cooldown is unknown.
            self.path = self.endpoint = None
            return
        last = data.get('last_search')
        if 'last_search' not in data or (last is not None and not _number(last)):
            # Do not turn an unknown cooldown into an unused one on the next save/restart.
            self.path = self.endpoint = None
        elif last is not None:
            self.last_search = last
        records = data.get('records')
        if not isinstance(records, dict):
            return
        now = self.clock()
        for topic in TOPICS:
            r = records.get(topic)
            if not isinstance(r, dict) or not isinstance(r.get('basis'), str) or r['basis'] not in SOURCES:
                continue
            source, t, claim = r.get('source'), r.get('t'), r.get('claim')
            if (isinstance(source, str) and len(source) <= 500 and isinstance(claim, str)
                    and claim in TOPICS[topic][1] and _number(t) and 0 <= now - t < SOURCES[r['basis']][1]
                    and (type(r.get('subject')) is int or isinstance(r.get('subject'), str))):
                self._remember(topic, r['subject'], claim, r['basis'], source, t)
        self.dirty = False

    def _save(self):
        if not self.dirty or not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix('.json.tmp')
            data = dict(version=1, owner=self.me, records=self.records, last_search=self.last_search)
            tmp.write_text(json.dumps(data, indent=1), encoding='utf-8')
            tmp.replace(self.path)
            self.dirty = False
        except OSError:
            self.path = self.endpoint = None  # Never search without a durable cooldown.

    def _remember(self, topic, subject, claim, basis, source, t):
        confidence, ttl = SOURCES[basis]
        old = self.records.get(topic)
        if old and old['subject'] == subject and old['expires_at'] > t:
            if old['confidence'] > confidence or old['t'] > t:
                return
            if (old['claim'], old['basis'], old['source']) == (claim, basis, source) and t - old['t'] < ttl / 2:
                return
        self.records[topic] = dict(subject=subject, claim=claim, basis=basis, source=source,
                                   t=t, confidence=confidence, expires_at=t + ttl)
        self.dirty = True

    def _ask(self, topic, subject, t):
        q = self.questions.get(topic)
        if not q or q['subject'] != subject or t - q['last'] > QUESTION_TTL:
            q = self.questions[topic] = dict(subject=subject, first=t, last=t, seen=0, shown=None)
        if t > q['last'] or not q['seen']:
            q.update(last=t, seen=min(3, q['seen'] + 1))

    def note(self, e):
        """A party report can supply a lead but can never open a question."""
        kind, t = e.get('type'), e.get('t')
        if self.closed or not _number(t) or not 0 <= self.clock() - t <= 60:
            return
        if kind == 'disconnected' or (kind == 'sample' and not e.get('connected')):
            self.sample = None
            self.questions.clear()
        elif kind == 'chat' and e.get('channel') == 'party':
            text, speaker = e.get('text'), e.get('speaker')
            if (isinstance(speaker, str) and 1 <= len(speaker) <= 24 and speaker != self.me
                    and speaker.isprintable() and isinstance(text, str) and len(text) <= 80):
                report = REPORTS.get(text.strip().casefold())
                if report:
                    topic, claim = report
                    self._remember(topic, APPLE if topic == 'apple_supply' else HEAL, claim, 'party', speaker, t)
        elif kind == 'died':
            field = e.get('map')
            if isinstance(field, str) and re.fullmatch('[a-z0-9_]{1,20}', field):
                self._ask('field_risk', field, t)
                self._remember('field_risk', field, 'died_here', 'observed', 'died', t)
        elif kind in ('skill', 'skill_fail') and e.get('skill_id') == HEAL:
            topic = 'heal_sp' if e.get('cause') == 1 else 'heal_failure'
            for key in ('heal_sp', 'heal_failure'):
                if kind == 'skill' or key != topic:
                    self.questions.pop(key, None)
            if kind == 'skill_fail':
                self._ask(topic, HEAL, t)
                if topic == 'heal_sp':
                    self._remember(topic, HEAL, 'no_sp', 'observed', 'skill_fail.cause=1', t)
        elif kind == 'sample':
            self._observe_sample(e, t)

    def _observe_sample(self, e, t):
        prior, self.sample = self.sample, e
        if e.get('job_id') == 0 and (e.get('level') or {}).get('job') == 10:
            self._job(t)
        elif e.get('job_id') != 0:
            self.questions.pop('novice_job', None)
        apples = str(APPLE)
        if not isinstance(e.get('inventory'), dict) or e.get('dead'):
            return
        count = e['inventory'].get(apples, 0)
        if not _number(count):
            return
        previous = prior.get('inventory') if prior else None
        before = previous.get(apples, 0) if isinstance(previous, dict) else None
        if count <= FEW_APPLES and (count or 'apple_supply' in self.questions or before):
            self._ask('apple_supply', APPLE, t)
            if self.restock:
                self._remember('apple_supply', APPLE, 'configured_shop', 'policy', 'rules.buy', t)
        elif count > FEW_APPLES:
            self.questions.pop('apple_supply', None)
            if (_number(before) and count > before and prior.get('map') == e.get('map') == 'prontera'
                    and 0 <= t - prior['t'] <= 15 and 'buyAuto' in (prior.get('ai') or ())):
                self._remember('apple_supply', APPLE, 'stock_rose_in_prontera', 'observed', 'sample.inventory', t)

    def _job(self, t):
        self._ask('novice_job', 10, t)
        self._remember('novice_job', 10, 'job_10', 'policy', 'novice.job_threshold', t)

    def consider(self, goal):
        """Use Life's selected goal and observed state, never item names or chat."""
        s = self.sample
        if self.closed or not s or self.clock() - s['t'] > 30:
            return
        g = goal if isinstance(goal, dict) else {}
        level, t = s.get('level') or {}, s['t']
        if g.get('kind') == 'job' and g.get('n') == 10 and s.get('job_id') == 0:
            self._job(t)
        elif level.get('job') != 10:
            self.questions.pop('novice_job', None)
        n = g.get('n')
        if (g.get('kind') == 'level' and type(n) is int and _number(level.get('base'))
                and 0 < level['base'] < n <= 99):
            self._ask('base_level', n, t)
            self._remember('base_level', n, 'target_level', 'policy', 'life.goal', t)
        else:
            self.questions.pop('base_level', None)
        item, price, reserve = g.get('id'), g.get('price'), g.get('reserve', 0)
        if (g.get('kind') == 'gear' and type(item) is int and 0 < item <= 65535 and _number(price) and price
                and _number(reserve) and _number(s.get('zeny')) and isinstance(s.get('inventory'), dict)
                and not s['inventory'].get(str(item)) and item not in (s.get('equipped') or ())):
            self._ask('gear', item, t)
            claim = 'funded' if s['zeny'] >= price + reserve else 'saving'
            self._remember('gear', item, claim, 'policy', 'life.goal+sample.zeny', t)
        else:
            self.questions.pop('gear', None)

    def _lookup(self, now):
        if self.pending:
            future, topic, question, started = self.pending
            if not future.done():
                return
            self.pending = None
            result = future.result()
            if result and self.questions.get(topic) is question and 0 <= now - started <= 30:
                claim, url = result
                self._remember(topic, question['subject'], claim, 'web', url, now)
        if (not self.endpoint or not self.sample or self.sample.get('dead') or now - self.sample['t'] > 30
                or (self.last_search is not None and now - self.last_search < WEB_GAP)):
            return
        for topic in ('heal_failure', 'apple_supply'):
            q = self.questions.get(topic)
            if (q and topic not in self.records and q['seen'] >= 3 and q['last'] - q['first'] >= 120
                    and now - q['last'] <= 30):
                self.last_search, self.dirty = now, True
                self._save()  # Charge the attempt even on failure or restart.
                if self.endpoint:
                    try:
                        self.pending = (start_lookup(self.endpoint, topic), topic, q, now)
                    except (TypeError, ValueError, RuntimeError):
                        self.endpoint = None
                return

    def _review(self, topic, now):
        q, record = self.questions.get(topic), self.records.get(topic)
        if not q or not 0 <= now - q['last'] < QUESTION_TTL:
            return None
        if record and (record['subject'] != q['subject'] or not record['t'] <= now < record['expires_at']):
            record = None
        category, checks = TOPICS[topic]
        check = checks.get(record['claim'] if record else None)
        if not check:
            return None
        return dict(kind='knowledge_review', category=category, topic=topic, subject=q['subject'],
                    check=check, basis=record['basis'] if record else 'unknown',
                    confidence=record['confidence'] if record else 0,
                    expires_at=min(now + 60, q['last'] + QUESTION_TTL, record['expires_at'] if record else now + 60))

    def valid(self, review):
        """Recheck a previously issued review against the active question and evidence."""
        now = self.clock()
        if self.closed or not isinstance(review, dict) or not isinstance(review.get('topic'), str):
            return False
        if self.questions.get(review['topic'], {}).get('shown') != review:
            return False
        current = self._review(review['topic'], now)
        until = review.get('expires_at')
        return bool(current and _number(until) and now < until <= current['expires_at']
                    and review == dict(current, expires_at=until))

    def poll(self):
        """At most one private review per minute, and only on a changed lead."""
        if self.closed:
            return None
        now = self.clock()
        for topic, record in list(self.records.items()):
            if not record['t'] <= now < record['expires_at']:
                del self.records[topic]
                self.dirty = True
        for topic, q in list(self.questions.items()):
            if not 0 <= now - q['last'] < QUESTION_TTL:
                del self.questions[topic]
        self._lookup(now)
        self._save()
        if self.last_review is not None and now - self.last_review < 60:
            return None
        for topic, q in self.questions.items():
            review = self._review(topic, now)
            shown = q['shown'] or {}
            if review and (shown.get('basis'), shown.get('check')) != (review['basis'], review['check']):
                q['shown'] = review.copy()
                self.last_review = now
                return review
        return None

    def close(self):
        """Discard pending leads. The daemon has no notebook or client references."""
        self.closed = True
        self.pending = None
        self._save()

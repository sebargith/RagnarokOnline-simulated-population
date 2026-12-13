"""R3 social controller, one per bot inside its supervisor (docs/R3_DESIGN.md, piece 3).

Deterministic rules decide whether, to whom and when to speak; the chat model (agent/conversation.py)
only drafts the text of replies. It reads only this bot's own events (r1_social, r1_act, r1_observer)
and hands at most one request at a time to r1_act.

- Greeting (S2): when another project bot comes into view and stays, greet it once per GREET_COOLDOWN_S
  with a fixed template. The bot whose name sorts later waits GREET_DEFER_S, so the other one opens and
  both do not talk at once; a bot that was greeted answers instead of greeting.
- Conversation (S3): every line heard from a peer may get one drafted reply. A conversation closes after
  MAX_TURNS lines (both sides; the last own line says goodbye) or IDLE_S without a line; after closing,
  that peer's lines are ignored for REOPEN_S. Lines older than STALE_S are never answered.
- Party (S4): the bot whose name sorts first leads. Once a peer in view has spoken to it, the leader creates
  '<leader> group' if it has no party and invites that peer (again at most every INVITE_RETRY_S). The other
  bot accepts only an invite whose party is '<peer> group' for a known peer; any other invite is declined.
  Party membership is read only from r1_social's party_state (the server's view); parties persist on the server.
- Limits, here and again in r1_act: MAX_PER_HOUR messages; nothing while dead or below half HP;
  public lines only when the peer is close enough to hear (r1_act 'near'), retried for RETRY_WINDOW_S.
- Humans and the graphical observer are never addressed or answered.
"""
import json
import time
from pathlib import Path

GREETING = 'Hi {name}!'
GREET_COOLDOWN_S = 30 * 60
GREET_DEFER_S = 5
MAX_PER_HOUR = 30
STALE_S = 60      # greet a peer at most this long after it came into view; answer lines at most this old
RETRY_S = 6       # between attempts while the peer is still too far (r1_act checks the distance)
RETRY_WINDOW_S = 30
CONFIRM_S = 20
MAX_TURNS = 6
IDLE_S = 90
REOPEN_S = 5 * 60
CHANNELS = ('public', 'whisper')
INVITE_RETRY_S = 60
CREATE_RETRY_S = 120
INVITE_REPLY_S = 50   # r1_act drops a pending invite after 60 s


def party_name(leader):
    return f'{leader} group'


class SocialController:
    def __init__(self, me, peers, state_path, ignore=(), clock=time.time, talker=None, relations=None):
        self.me, self.clock, self.talker, self.relations = me, clock, talker, relations
        self.peers = {p for p in peers if p != me}
        self.ignore = set(ignore)
        self.path = Path(state_path)
        self.state = self._load()
        self.inflight = None   # the request handed to r1_act and not answered yet
        self.outbox = None     # a drafted line waiting for the peer to come close enough
        self.present = {}      # name -> time it came into view (own seen events)
        self.tried = {}        # name -> time of the last attempt to speak to it
        self.conv = {}         # peer -> {'lines', 'turns', 'last', 'closed', 'due'}
        self.sample, self.kills = None, {}
        self.party = None      # last party_state: None until the plugin reports one
        self.invite = None     # pending invite {'party', 't'}
        self.party_tried = {}  # 'create' or peer -> time of the last party request

    # -- persistence of what must survive a restart (cooldowns, hourly count)
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        return {'greeted': dict(data.get('greeted', {})), 'sent': list(data.get('sent', []))}

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.state, indent=1), encoding='utf-8')
        tmp.replace(self.path)

    def _bump(self, peer, counter):
        if self.relations:
            self.relations.bump(peer, counter)

    # -- conversations
    def _open(self, peer, now):
        """The open conversation with peer, a new one, or None while it cools down after closing."""
        c = self.conv.get(peer)
        if c and c['closed'] is None:
            return c
        if c and now - c['closed'] < REOPEN_S:
            return None
        self.conv[peer] = c = {'lines': [], 'turns': 0, 'last': now, 'closed': None, 'due': None}
        return c

    def _line(self, peer, speaker, text, t):
        c = self._open(peer, t)
        if c is None:
            return None
        c['lines'].append({'speaker': speaker, 'text': text})
        c['turns'] += 1
        c['last'] = t
        if c['turns'] >= MAX_TURNS:
            self._close(peer)
        return c

    def _close(self, peer):
        c = self.conv.get(peer)
        if c and c['closed'] is None:
            c['closed'], c['due'] = self.clock(), None
            if c['turns'] >= 2:
                self._bump(peer, 'conversations')

    def open_conversation(self, peer):
        c = self.conv.get(peer)
        return c if c and c['closed'] is None else None

    # -- facts the model may state: only this bot's own observations
    def facts(self):
        s = self.sample or {}
        out = {'my_name': self.me}
        if s:
            lv = s.get('level') or {}
            out.update(map=s.get('map'), base_level=lv.get('base'), job_level=lv.get('job'),
                       hp_percent=round(100 * s['hp'] / s['hp_max']) if s.get('hp_max') else None)
        if self.kills:
            top = sorted(self.kills.items(), key=lambda kv: -kv[1])[:3]
            out['monsters_i_killed_this_session'] = dict(top)
        return out

    def _fit(self):
        s = self.sample
        return not s or (not s.get('dead') and (not s.get('hp_max') or s.get('hp', 0) * 2 >= s['hp_max']))

    def _party_act(self, action, key, now, **fields):
        request = {'id': f'{action}-{key.lower()}-{int(now * 1000) % 10**9}', 'action': action, **fields}
        self.inflight = {'id': request['id'], 'sent': now, 'peer': key, 'kind': action, 'text': ''}
        self.party_tried[key] = now
        return request

    def in_party(self, name=None):
        p = self.party or {}
        return bool(p.get('joined')) and (name is None or name in p.get('members', ()))

    def _party_step(self, now):
        """Answer a pending invite, or (as leader) create the party and invite a friendly peer."""
        if self.invite:
            inv, self.invite = self.invite, None
            if now - inv['t'] <= INVITE_REPLY_S:
                leaders = {party_name(p): p for p in self.peers if p not in self.ignore and p < self.me}
                accept = inv['party'] in leaders and not self.in_party()
                return self._party_act('party_reply', 'invite', now, party=inv['party'], accept=accept)
        if self.party is None:
            return None  # membership unknown yet
        for peer in sorted(self.peers):
            if self.me > peer or peer in self.ignore or peer not in self.present or self.in_party(peer):
                continue
            c = self.conv.get(peer)
            if not c or not any(line['speaker'] == peer for line in c['lines']):
                continue  # invite only a peer that has talked to this bot
            if not self.in_party():
                if now - self.party_tried.get('create', -CREATE_RETRY_S) >= CREATE_RETRY_S:
                    return self._party_act('party_create', 'create', now, name=party_name(self.me))
            elif self.party.get('leader') == self.me and now - self.party_tried.get(peer, -INVITE_RETRY_S) >= INVITE_RETRY_S:
                return self._party_act('party_invite', peer, now, to=peer)
        return None

    def _say(self, kind, peer, text, now):
        request = {'id': f'{kind}-{peer.lower()}-{int(now * 1000) % 10**9}', 'action': 'say', 'channel': 'public',
                   'near': peer, 'text': text}
        self.inflight = {'id': request['id'], 'sent': now, 'peer': peer, 'kind': kind, 'text': text}
        self.tried[peer] = now
        return request

    def step(self, events):
        """New own events since the last call -> at most one act request (dict) or None."""
        now = self.clock()
        for e in events:
            kind = e.get('type')
            if kind == 'sample' and e.get('connected'):
                self.sample = e
            elif kind == 'kill' and e.get('name'):
                self.kills[e['name']] = self.kills.get(e['name'], 0) + 1
            elif kind == 'seen':
                name = e.get('name')
                if e.get('event') == 'appear':
                    self.present[name] = e['t']
                    if name in self.peers:
                        self._bump(name, 'seen')
                else:
                    self.present.pop(name, None)
            elif kind in ('map', 'disconnected', 'in_game'):
                self.present.clear()
            elif kind == 'party_state':
                self.party = e
            elif kind == 'party_invite':
                self.invite = {'party': e.get('party', ''), 't': e['t']}
            elif kind == 'chat':
                peer = e.get('speaker')
                if peer in self.peers and peer not in self.ignore and e.get('channel') in CHANNELS:
                    if self.relations:
                        self.relations.heard(peer, e.get('text', ''), e['channel'])
                    self._bump(peer, 'messages_in')
                    c = self._line(peer, peer, e.get('text', ''), e['t'])
                    if c and c['closed'] is None:
                        c['due'] = e['t']
            elif self.inflight and kind in ('act_done', 'act_failed') and e.get('id') == self.inflight['id']:
                f, self.inflight = self.inflight, None
                if f['kind'].startswith('party_'):
                    error = str(e.get('error', ''))
                    if kind == 'act_failed' and (error.startswith('peer ') or error == 'rate limit: too soon'):
                        # retry soon: the peer may come near, r1_act's gap passes in seconds
                        retry = INVITE_RETRY_S if f['kind'] == 'party_invite' else CREATE_RETRY_S
                        self.party_tried[f['peer']] = now - retry + RETRY_S
                    # otherwise the outcome shows up in party_state
                elif kind == 'act_done':
                    self.state['sent'].append(e['t'])
                    if f['kind'] == 'greet':
                        self.state['greeted'][f['peer']] = e['t']
                    self._save()
                    self._bump(f['peer'], 'messages_out')
                    self._line(f['peer'], self.me, f['text'], e['t'])
                    self.outbox = None
                elif str(e.get('error', '')).startswith('peer ') and f['kind'] == 'say':
                    self.outbox = self.outbox or {'peer': f['peer'], 'text': f['text'], 'since': now}
        for peer, c in list(self.conv.items()):
            if c['closed'] is None and now - c['last'] > IDLE_S:
                self._close(peer)
        if self.inflight and now - self.inflight['sent'] > CONFIRM_S:
            self.inflight = None  # r1_act never answered (not in game): give up this attempt
        if self.inflight:
            return None
        party = self._party_step(now)
        if party:
            return party
        self.state['sent'] = [t for t in self.state['sent'] if now - t < 3600]
        capped = len(self.state['sent']) >= MAX_PER_HOUR
        # 1. A drafted line still waiting for the peer to come close.
        if self.outbox:
            o = self.outbox
            if now - o['since'] > RETRY_WINDOW_S or not self.open_conversation(o['peer']) or capped:
                self.outbox = None
            elif now - self.tried.get(o['peer'], 0) >= RETRY_S and self._fit():
                return self._say('say', o['peer'], o['text'], now)
        # 2. A drafted reply that just arrived.
        if self.talker:
            drafted = self.talker.poll()
            if drafted and drafted.get('text') and self.open_conversation(drafted['peer']) and not capped \
                    and self._fit():
                return self._say('say', drafted['peer'], drafted['text'], now)
        if capped or not self._fit():
            return None
        # 3. A line to answer: ask the model for a draft (sent on a later step).
        if self.talker and not self.talker.busy():
            for peer, c in self.conv.items():
                if c['closed'] is None and c['due'] is not None:
                    due, c['due'] = c['due'], None
                    if now - due > STALE_S or peer in self.ignore:
                        continue
                    relation = self.relations.summary(peer) if self.relations else {}
                    try:
                        self.talker.request(peer, self.facts(), relation, c['lines'], last=c['turns'] + 1 >= MAX_TURNS)
                    except (RuntimeError, ValueError, BufferError):
                        pass  # the model is unavailable: this line stays unanswered
                    return None
        # 4. Greet a peer that came into view.
        for name, since in sorted(self.present.items(), key=lambda kv: kv[1]):
            if name not in self.peers or name in self.ignore or now - since > STALE_S:
                continue
            c = self.conv.get(name)
            if c and (c['closed'] is None or now - c['closed'] < REOPEN_S):
                continue  # already talking (or just talked): no greeting on top
            last = self.state['greeted'].get(name)
            if last is not None and now - last < GREET_COOLDOWN_S:
                continue
            if self.me > name and now - since < GREET_DEFER_S:
                continue  # let the other bot open first
            if now - self.tried.get(name, -RETRY_S) < RETRY_S:
                continue
            return self._say('greet', name, GREETING.format(name=name), now)
        return None

    def close(self):
        if self.relations:
            self.relations.close()


def write_request(observer_dir, request):
    """Atomic hand-off to r1_act: write aside, then rename into place."""
    target = Path(observer_dir)/'act.request'
    tmp = target.with_suffix('.writing')
    tmp.write_text(json.dumps(request), encoding='utf-8')
    tmp.replace(target)

"""Talking with people: anyone who is not one of the project's own bots (the user's characters, a visitor).

A person is answered on the channel it used (public, party, whisper), for as long as it keeps talking. Of the bots that
hear a line only one answers: the one it names, else the one already talking with it, else one of them by lot; the next
one steps in only if that one stays silent. A greeting to everybody may get two answers. The chat model words the reply
from this bot's own facts and memories; without the model there is still a short one. A person who comes into view is
greeted by one bot, and one who heals or blesses a bot is thanked. Chat is data: a person can ask, the bot's own rules
decide. What a bot can do on request: let the person into its party, when it leads one."""
import re
import zlib

INVITE_S = 60
FORGET_S = 300        # a line not answered by then (fighting, away) is dropped
TALK_S = 120          # the bot already talking with a person keeps the turn this long
STEP_IN_S = 15        # the next bot answers if the one before has not by then
LINES_KEPT = 12
GREET_AFTER_S = 30 * 60
GREET_WAIT_S = 4
THANKS_AFTER_S = 600
BUFFS = {28, 29, 34}  # Heal, Increase AGI, Blessing
ALL_RE = re.compile(r'\b(all|everyone|everybody|guys|folks|anyone|todos|chicos|gente|alguien)\b', re.I)
HI_RE = re.compile(r'^\W*(hi|hey|hello|yo|hola|holi|buenas|wenas|ola|que tal|sup)\b', re.I)
BYE_RE = re.compile(r'\b(bye|cya|see you|good night|gn|adios|chao|nos vemos|hasta luego)\b', re.I)
THANKS_RE = re.compile(r'\b(thx|thanks|thank you|ty|gracias)\b', re.I)
PARTY_RE = re.compile(r'\b(invite me|inv me|inv pls|party\?|(join|enter).{0,20}(party|group)|(party|group).{0,12}(with|join)'
                      r'|invitame|me invitas|me invitan|(unirme|unir|entrar|meterme|puedo).{0,25}(grupo|party)|grupo\?)', re.I)
SPANISH_RE = re.compile(r'[ñ¿¡áéíóú]|\b(hola|que|como|donde|estas|estan|eres|soy|gracias|por|para|bien|vamos|quien|cuando|'
                        r'tienes|puedo|grupo|buenas|adios|chao|si|jaja\w*|quieres|algo|muy|esta|tu|yo)\b', re.I)
PLAIN = {  # without the model: (English, Spanish)
    'hi': (['Hey {who}!', 'Hi {who}!'], ['Hola {who}!', 'Buenas {who}!']),
    'bye': (['Bye {who}!', 'See you!'], ['Chao {who}!', 'Nos vemos!']),
    'thanks': (["You're welcome!", 'No problem!'], ['De nada!', 'Cuando quieras!']),
    'party': (['Sure, inviting you.'], ['Claro, te invito.']),
    'question': (['Hmm, not sure.', 'Good question, no idea.'], ['Mmm, no se.', 'Buena pregunta, ni idea.']),
    'other': (['Haha, yeah.', 'I see.'], ['Jaja, si.', 'Ya veo.']),
}


def plain_reply(who, text, inviting=False):
    kind = ('party' if inviting else 'thanks' if THANKS_RE.search(text) else 'bye' if BYE_RE.search(text)
            else 'hi' if HI_RE.search(text) else 'question' if '?' in text else 'other')
    options = PLAIN[kind][1 if SPANISH_RE.search(text) else 0]
    return options[zlib.crc32(text.encode()) % len(options)].format(who=who)


class People:
    def __init__(self, social):
        self.s = social
        self.talks = {}     # name -> {'lines', 'due', 't', 'channel', 'named', 'turn': (bot, t), 'all'}
        self.last = {}      # channel -> time of the last line by a person
        self.greet = {}     # name -> when to greet
        self.thank = {}     # name -> when to thank
        self.thanked = {}
        self.invite = {}    # name -> time it asked to join this bot's party
        self.draft = None   # the person the model is answering now

    def is_person(self, name):
        s = self.s
        return bool(name and name != '?' and name != s.me and name not in s.peers and name not in s.ignore)

    def talking(self, channel, t):
        """A person has just spoken here: the bots do not take each other's answers for an opener."""
        return t - self.last.get(channel, float('-inf')) < 45

    def meant(self, text):
        """The person in view or in the party that another bot's line names, or None."""
        around = set(self.s.present) | set((self.s.party or {}).get('online') or ())
        return next((n for n in sorted(around) if self.is_person(n) and re.search(rf'\b{re.escape(n)}\b', text)), None)

    def _order(self, key, bots):
        return sorted(bots, key=lambda b: zlib.crc32(f'{key}|{b}'.encode()))

    # -- events
    def hear(self, who, text, channel, t):
        s, text = self.s, text.strip()
        if not text:
            return
        self.last[channel] = t
        self.greet.pop(who, None)
        c = self.talks.setdefault(who, {'lines': [], 'turn': (None, 0)})
        c['lines'] = c['lines'][-LINES_KEPT:] + [{'speaker': who, 'text': text}]
        c.update(t=t, channel=channel, due=None, named=False, all=False)
        if s.relations:
            s.relations.heard(who, text, channel)
        s._bump(who, 'messages_in')
        if s.memories:
            s.memories.meet(who, t)
        bots = {s.me} if channel == 'whisper' else {s.me} | (
            s._battle_party() & s.peers if channel == 'party' else set(s.present) & s.peers)
        named = {b for b in s.peers | {s.me} if re.search(rf'\b{re.escape(b)}\b', text, re.I)}
        asks = bool(PARTY_RE.search(text)) and not s.in_party(who)
        if asks and self._leads():
            self.invite[who] = t
        if channel == 'whisper' or s.me in named:
            c.update(due=t + 2, named=True)
            return
        if named & bots:
            return  # said to another one
        order = self._order(f'{who}|{text}', bots)
        speaker, since = c['turn']
        first = (s.party or {}).get('leader') if asks else speaker if t - since < TALK_S else None
        if first in order:
            order.remove(first)
            order.insert(0, first)
        c['all'] = bool(ALL_RE.search(text)) or (channel == 'party' and bool(HI_RE.search(text)))
        c['due'] = t + 2 + (12 if c['all'] and order.index(s.me) == 1 else STEP_IN_S * order.index(s.me))
        c['second'] = c['all'] and order.index(s.me) == 1

    def bot_spoke(self, bot, channel, t, text=''):
        """Another bot answered: this one need not, unless it was named or everybody was greeted."""
        who = self.meant(text)
        if who:
            self.s.state['greeted'][who] = t
        for c in self.talks.values():
            if c['channel'] == channel and 0 <= t - c['t'] < 60:
                c['turn'] = (bot, t)
                if text:  # it heard that answer too
                    c['lines'] = c['lines'][-LINES_KEPT:] + [{'speaker': bot, 'text': text}]
                if not c['named'] and not c.get('second'):
                    c['due'] = None
                    if self.draft and self.talks.get(self.draft['who']) is c:
                        self.draft['late'] = True  # somebody was quicker: keep it to itself
        self.greet.clear()

    def appeared(self, who, t):
        s = self.s
        if t - s.state['greeted'].get(who, float('-inf')) < GREET_AFTER_S:
            return
        order = self._order(f'greet|{who}', {s.me} | (set(s.present) & s.peers))
        self.greet[who] = t + GREET_WAIT_S + STEP_IN_S * order.index(s.me)

    def helped(self, who, t):
        if t - self.thanked.get(who, float('-inf')) >= THANKS_AFTER_S:
            self.thanked[who] = t
            self.thank[who] = t + 2

    def _leads(self):
        p = self.s.party or {}
        return bool(p.get('joined')) and p.get('leader') == self.s.me

    # -- requests
    def _say(self, who, text, channel, now, kind='person'):
        request = {'id': f'{kind}-{int(now * 1000) % 10**9}', 'action': 'say', 'channel': channel, 'text': text}
        if channel == 'whisper':
            request['to'] = who
        self.s.inflight = {'id': request['id'], 'sent': now, 'peer': who, 'kind': kind, 'text': text, 'channel': channel}
        return request

    def result(self, f, ok, error, now):
        who, c = f['peer'], self.talks.get(f['peer'])
        if f['kind'] == 'person_invite':
            if not ok:  # too soon after a line: again shortly
                self.invite[who], self.invite_at = f['asked'], now + 4
            return
        if not ok:
            if 'rate limit: too soon' in error:
                self.retry = {'peer': who, 'text': f['text'], 'channel': f['channel'], 'kind': f['kind'], 'at': now + 2,
                              'until': now + 30}
            return
        self.s._bump(who, 'messages_out')
        if f['kind'] == 'person_greet':
            self.s.state['greeted'][who] = now
            self.s._save()
        c = self.talks.setdefault(who, {'lines': [], 'due': None, 't': now, 'channel': f['channel'], 'named': False, 'all': False})
        c['turn'] = (self.s.me, now)
        c['lines'] = c['lines'][-LINES_KEPT:] + [{'speaker': self.s.me, 'text': f['text']}]

    retry, invite_at = None, 0

    def busy(self):
        return bool(self.draft)

    def step(self, now):
        """The next thing to say or do for a person, or None."""
        s = self.s
        if self.retry:
            r = self.retry
            if now >= r['at']:
                self.retry = None
                if now < r['until']:
                    return self._say(r['peer'], r['text'], r['channel'], now, r['kind'])
            return None
        if self.draft:
            got = s.talker.poll()
            if not got:
                return None
            who, self.draft = self.draft, None
            c = self.talks[who['who']]
            if who.get('late'):
                return None
            s.stats['person_model' if got.get('text') else 'person_plain'] = \
                s.stats.get('person_model' if got.get('text') else 'person_plain', 0) + 1
            return self._say(who['who'], got.get('text') or plain_reply(who['who'], who['text'], who['invite']), c['channel'], now)
        for who, t in list(self.invite.items()):
            if now - t > INVITE_S or s.in_party(who):
                del self.invite[who]
            elif now - t > 8 and now >= self.invite_at and not (self.talks[who]['due']):
                del self.invite[who]
                request = {'id': f'person_invite-{int(now * 1000) % 10**9}', 'action': 'party_invite', 'to': who}
                s.inflight = {'id': request['id'], 'sent': now, 'peer': who, 'kind': 'person_invite', 'text': '', 'asked': t}
                return request
        for who, c in self.talks.items():
            if c['due'] is None or now < c['due']:
                continue
            if now - c['t'] > FORGET_S:
                c['due'] = None
                continue
            text = next(x['text'] for x in reversed(c['lines']) if x['speaker'] == who)
            if s.talker and not s.gpu_busy:
                if s.talker.busy():
                    continue  # one draft at a time
                relation = {**(s.relations.summary(who) if s.relations else {}), **(s.memories.about(who) if s.memories else {})}
                relation.pop('recently_said_by_them', None)
                try:
                    s.talker.request(who, self.facts(who, now, text), relation, c['lines'], last=False, person=True)
                    c['due'] = None
                    self.draft = {'who': who, 'text': text, 'invite': who in self.invite}
                    return None
                except (RuntimeError, ValueError, BufferError):
                    pass  # the model is unavailable: a plain answer
            c['due'] = None
            s.stats['person_plain'] = s.stats.get('person_plain', 0) + 1
            return self._say(who, plain_reply(who, text, who in self.invite), c['channel'], now)
        for who, at in list(self.thank.items()):
            if now >= at:
                del self.thank[who]
                return self._say(who, f'Thanks, {who}!', 'party' if s._party_peer(who) else 'public', now)
        for who, at in list(self.greet.items()):
            if who not in s.present or now - at > 20:
                del self.greet[who]
            elif now >= at:
                del self.greet[who]
                known = s.relations and (s.relations.summary(who).get('messages_in') or 0) > 0
                text = (s.memories and s.memories.greeting(who)) or (f'Hey {who}!' if known else f'Hi {who}!')
                return self._say(who, text, 'public', now, 'person_greet')
        return None

    def facts(self, who, now, text=''):
        """What this bot may tell a person: its own state, plans and experience."""
        s = self.s
        out = s.facts()
        life = s.life
        if life:
            out['i_am_doing'] = ('sitting in Prontera, taking a break' if life.sitting() else 'walking to Prontera for a break'
                                 if life.out else 'hunting' if (s.sample or {}).get('map') == s.own_field() else 'on my way')
            goal = life.state.get('goal')
            if goal:
                out['my_goal'] = f"reach base level {goal['n']}" if goal['kind'] == 'level' else \
                    f"save {goal['price']} zeny to buy {goal['item']}"
        out['zeny'] = (s.sample or {}).get('zeny')
        party = s.party or {}
        if party.get('joined'):
            out['my_party'] = {'leader': party.get('leader'), 'members': [m for m in party.get('members', ()) if m != s.me],
                               'online': [m for m in party.get('online', ()) if m != s.me], 'they_are_in_it': s.in_party(who)}
            if who in self.invite:
                out['i_am_sending_them_a_party_invite_now'] = True
        if s.memories:
            out['my_companions'] = {p: s.memories.about(p) if re.search(rf'\b{re.escape(p)}\b', text, re.I) else s.memories.opinion(p)
                                    for p in sorted(s.peers) if s.memories.state['peers'].get(p, {}).get('met')}
            out['my_experience'] = s.memories.experience()
        return out

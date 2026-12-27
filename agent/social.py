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
- Need and gift (S5), only between members of the same party, over party chat with fixed lines that the other
  controller parses (no model): a bot below its own stock of a consumable (STOCK) asks a party member in view
  ('Could you spare 1 Fly Wing?', once per item per ASK_COOLDOWN_S). The asked bot gives only surplus over its
  own stock, stops offering after RECIPROCITY_MAX more gifts given than received, and answers 'Sure, sending
  1 Fly Wing.' or 'Sorry, I can't spare Fly Wing now.'. Then r1_act runs the exchange (deal_give/deal_expect)
  and the per-bot ledger (agent/deals.py) reconciles it with the server's saved inventory; an unreconciled
  deal blocks every new one.
- Market (E5, docs/E5_DESIGN.md): when the reciprocity cap stops a gift, the asked bot offers to sell the surplus
  at PRICE (midway between the NPC's sell and buy price) with 'I can sell 2 Red Herb for 28 zeny.'; the asker
  answers 'Deal.' only if that is at most the NPC price and it keeps RESERVE_ZENY, else 'No thanks.'. The exchange
  then carries exactly that zeny, and each ledger reconciles items and zeny with the server.
- Party chat (R3 improvement, docs/R3_PARTY_CHAT.md): any other party line from a party member opens or continues
  a conversation like public chat, answered on the party channel at any distance. A bot opens one with a fixed line
  on its own facts (base level up, back on its feet after dying, back from restocking) or, as leader, asks
  'How is the hunt going?' after CHECKIN_S without a conversation; at most one opener per OPEN_COOLDOWN_S.
  Drafts that would read as a fixed trade line are dropped. A public conversation whose reply fails because the
  peer is too far moves to party chat when the peer is an online party member.
- Shared plans (R4, docs/R4_SHARED_PLANS.md): when its own field decision moves it to another map, a bot proposes
  it to an online party member ('I'm moving to prt_fild06. Hunt there with me?', once per PLAN_COOLDOWN_S). The
  other accepts only a field among its own validated options, while fit and with no deal open, and the supervisor
  then applies it as its own 'party_plan' field decision. The plan holds (own level-up decisions keep it while it
  stays valid) until either bot dies there, the party breaks, or the peer is offline for PLAN_OFFLINE_S.
- Three or more bots (R5, docs/R5_THREE_AGENTS.md): the leader is the first project bot name. Party chat has one
  floor: a conversation line opens it between its speaker and the member it names ('Sela, ...' / 'Hey Sela') or
  else the speaker's turn partner (the next online member by name, cyclically); only those two talk until it
  closes (MAX_TURNS lines or IDLE_S). A request is answered only by the asker's turn partner. With two bots this
  is the same as before.
- Test fixture (r3_pair only, declared in its report): {'stock': {item: wanted}, 'reciprocity_full': [peers],
  'propose': field (propose it once at the start, and move there too if accepted)}.
- Limits, here and again in r1_act: MAX_PER_HOUR messages; nothing while dead or below half HP;
  public lines only when the peer is close enough to hear (r1_act 'near'), retried for RETRY_WINDOW_S.
- People (anyone who is not a project bot) are greeted, answered, remembered and let into the party: agent/people.py.
- Audience (scale plan, docs/research/SCALE_PLAN.md): the chat model drafts a reply only when someone could read it:
  a non-bot character in view for a public line (a human player or the graphical observer), or a non-bot member
  online in the party for a party line, or the user watching this bot (agent/observed.py: the panel shows its
  chat, and the hidden observer is never in view). Otherwise bots still talk, with one short fixed reply chosen from the line
  it answers (QUIET), and that conversation closes after two lines; relations, groups, plans and trades are the same.
"""
import json
import math
import re
import time
import zlib
from pathlib import Path

from agent.callouts import Callouts, PATTERNS, heard_town, is_callout
from agent.conversation import TEXT_MAX
from agent.life import is_life_line
from agent.people import HI_RE, People

GREETING = 'Hi {name}!'
GREET_COOLDOWN_S = 30 * 60
GREET_DEFER_S = 5
MAX_PER_HOUR = 30
STALE_S = 60      # greet a peer at most this long after it came into view; answer lines at most this old
PARTY_SAY_TRIES = 3  # resends of a fixed party line refused by r1_act's 5 s gap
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


DEAL_CONFIRM_S = 100  # r1_act ends a deal within 75 s
STOCK = {601: ('Fly Wing', 3), 512: ('Apple', 10), 507: ('Red Herb', 10)}  # item -> (name, own wanted stock)
ASK_MAX = 3
ASK_COOLDOWN_S = 30 * 60
ASK_WAIT_S = 120
GIVE_DELAY_S = 3      # after the offer line: the asker arms its side first
VERIFY_S = 30         # rAthena saves on trade commit; allow the char-server a few seconds
RECIPROCITY_MAX = 3
REQUEST = 'Could you spare {n} {name}?'
OFFER = 'Sure, sending {n} {name}.'
DECLINE = "Sorry, I can't spare {name} now."
NAMES = {name: item for item, (name, _) in STOCK.items()}
RESERVE_ZENY = 300    # a buyer never pays below this (consumables for one outing)
SALE = 'I can sell {n} {name} for {z} zeny.'
ACCEPT, REFUSE = 'Deal.', 'No thanks.'
SALE_RE = re.compile(r'^I can sell ([1-9]) (.+) for (\d{1,4}) zeny\.$')


OPEN_COOLDOWN_S = 15 * 60   # at most one party-chat opener per bot
CHECKIN_S = 30 * 60         # the leader asks after this long without a conversation in the party
TOPIC_TTL_S = 300           # an own fact not said by then is dropped (a revived bot rests first)
LEVEL_UP = 'Base level {n} now.'
REVIVED = 'Back on my feet.'
RESTOCKED = 'Back from town, restocked.'
CHECKIN = 'How is the hunt going?'
SITTING_COOLDOWN_S = 60     # sitting together, the talk flows easier
SUPPLY_AI = {'sellAuto', 'buyAuto', 'storageAuto'}  # run_r1.SUPPLY_AI

MID_SENTENCE = re.compile(r'^(That|You|Thanks|Glad|Saving|Next|Want|Finally|Still|Base)\b')  # not a name: 'Lia, that heal...'
SITTING_HI = ['Hey {peer}, sit down.', 'Hey {peer}!', 'Hi {peer}, tired too?']  # to a greeting, while sitting in town

# Replies without an audience: no model, by the line they answer; picked per bot, peer and line.
QUIET = [
    (re.compile(r'(Saving up for|Next thing I buy:) ', re.I), ['Expensive?', 'Nice choice.', 'Good one, {peer}.', 'I want one too.']),
    (re.compile(r'(Want to reach base|Base \d+, that)', re.I), ['You will get there.', 'Not far now.', 'Race you.']),
    (re.compile(r'(Finally got |Base \d+ at last)', re.I), ['Grats!', 'Nice one, {peer}!', 'About time, heh.']),
    (re.compile(r'(nearly killed me|Still shaking)', re.I), ['I saw, ouch.', 'Same, I hate those.', 'Glad you made it.']),
    (re.compile(r'(enough of those|when I close my eyes)'), ['Haha, same.', 'New map soon?', 'Lol.']),
    (re.compile(r'^Base level \d+ now\.$'), ['Congrats, {peer}!', 'Nice, well done!', 'Grats! Keep it up.']),
    (re.compile(r'^Back on my feet\.$'), ["Glad you're okay.", 'Careful out there, {peer}.']),
    (re.compile(r'^Back from town, restocked\.$'), ['Welcome back!', 'Good, see you out there.']),
    (re.compile(r'^How is the hunt going\?$'), ['Going well, thanks.', 'Slow but steady.']),
    (re.compile(r'^(hi|hey|hello)\b', re.I), ['Hi {peer}!', 'Hey {peer}, good hunting!']),
    (re.compile(r''), ['Sounds good.', 'Got it, {peer}.', 'Ha, true.']),
]


PLAN_COOLDOWN_S = 30 * 60
PLAN_OFFLINE_S = 10 * 60
PROPOSE = "I'm moving to {field}. Hunt there with me?"
AGREE = 'Sure, see you at {field}.'
STAY = "I'll stay where I am for now."
HERE = "I'm hunting at {field}. Come join me there?"
PROPOSE_RE = re.compile(r"^I'm (?:moving to|hunting at) ([a-z0-9_]{3,16})\. (?:Hunt there with me|Come join me there)\?$")
AGREE_RE = re.compile(r'^Sure, see you at ([a-z0-9_]{3,16})\.$')


# The party moves as one (R5): the guide is the member whose follow rule names nobody, or the first of them online.
GUIDE_HEARD_S = 90    # a follower still logging in or dead answers the guide within this
HERE_S = 20           # on the guide's field this long: it hunts there already
COMPANY_S = 20        # a member who just came online is told the field after this, once it can answer
TOWN_HEARD_S = 40     # to finish the current fight before joining a trip
TOWN_GAP_S = 300      # after an own trip, none is joined for this long
TOWN_WEIGHT = .20     # joining a member other than the guide only pays with this much to sell


def npc_prices(path=Path(__file__).resolve().parent.parent/'config/p5-loot.json'):
    """item -> (NPC sell, NPC buy) for the STOCK consumables, from the pinned item table."""
    try:
        items = json.loads(Path(path).read_text(encoding='utf-8'))['items']
    except (OSError, ValueError, KeyError):
        return {}
    return {i: (items[str(i)]['sell'], items[str(i)]['buy']) for i in STOCK if str(i) in items}


NPC = npc_prices()
PRICE = {i: math.ceil((sell + buy) / 2) for i, (sell, buy) in NPC.items()}  # per unit
REQUEST_RE = re.compile(r'^Could you spare ([1-9]) (.+)\?$')
OFFER_RE = re.compile(r'^Sure, sending ([1-9]) (.+)\.$')
DECLINE_RE = re.compile(r"^Sorry, I can't spare (.+) now\.$")


def trade_line(text):
    """A fixed line of the party protocol, trade or battle callout (never conversation, never a draft)."""
    text = text.strip()
    return bool(is_callout(text) or is_life_line(text) or text in (ACCEPT, REFUSE, STAY) or any(r.match(text) for r in (REQUEST_RE, OFFER_RE, SALE_RE, DECLINE_RE,
                                                                               PROPOSE_RE, AGREE_RE)))


def party_name(leader):
    return f'{leader} group'


class SocialController:
    AUDIENCE_ONLY = True  # False: the model drafts every reply, read or not (R3-R5 behaviour, demos and old tests)

    def __init__(self, me, peers, state_path, ignore=(), clock=time.time, talker=None, relations=None, observed=None,
                 ledger=None, server_count=None, fixture=None, field_ids=None,
                 follows=None, own_field=None, life=None, memories=None, favors=None):
        self.me, self.clock, self.talker, self.relations = me, clock, talker, relations
        self.observed = observed  # () -> the user is watching this bot now (agent/observed.py)
        self.gpu_busy = False  # the GPU is over the shared limit: no model drafts meanwhile (supervisor sets it)
        self.stats = {'drafts': 0, 'drafts_observed': 0, 'quiet': 0}  # model requests vs fixed replies (Result 1)
        self.fixture = fixture or {}  # declared test adjustments (r3_pair), never game facts
        self.ledger, self.server_count = ledger, server_count  # deals: own journal and own saved-count reader
        self.field_ids = field_ids  # sample -> own validated field options (ids), for shared plans
        self.follows, self.own_field = follows, own_field or (lambda: None)  # names; () -> current hunt field
        self.memories = memories  # moments and opinions (agent/memories.py)
        self.favors = favors
        self.life = life  # needs, goals and pauses (agent/life.py)
        self.here = {}  # as guide: member -> on this field since
        self.company, self.told = {}, set()  # as guide: member -> online since; members told the current field
        self.town, self.trip_t, self.trip_shared = None, None, False  # trip to join; last own supply sample
        self.peers = {p for p in peers if p != me}
        self.ignore = set(ignore)
        self.path = Path(state_path)
        self.state = self._load()
        self.people = People(self)
        self.callouts = Callouts(me, self._battle_party)  # R5: party lines about own battle events
        self.inflight = None   # the request handed to r1_act and not answered yet
        self.outbox = None     # a drafted line waiting for the peer to come close enough
        self.present = {}      # name -> time it came into view (own seen events)
        self.tried = {}        # name -> time of the last attempt to speak to it
        self.conv = {}         # last non-private thread per peer, for greetings and invitations
        self.threads = {}      # (peer, channel) -> independent conversation
        self.reply_to = None   # immutable destination and original thread of the pending model answer
        self.sample, self.kills = None, {}
        self.party = None      # last party_state: None until the plugin reports one
        self.invite = None     # pending invite {'party', 't'}
        self.party_tried = {}  # 'create' or peer -> time of the last party request
        self.ask = None        # own open request {'peer', 'item', 'amount', 't'}
        self.asked = {}        # item -> time of the last request
        self.request = None    # a peer's request to answer {'peer', 'item', 'amount', 't'}
        self.offer = None      # a peer's offer to receive {'peer', 'item', 'amount', 't'}
        self.give = None       # own gift to start {'peer', 'item', 'amount', 'at'}
        self.verify = None     # a completed deal waiting for the server's saved count {'id', 'item', 'until', 'next'}
        self.deal_log = []     # reconciled outcomes, for reports
        self.sale = None       # own sale offer waiting for 'Deal.' {'peer', 'item', 'amount', 'zeny', 't'}
        self.resay = None      # a party line r1_act refused for its gap: {'kind', 'peer', 'text', 'about', 'at', 'tries'}
        self.sale_heard = None # a peer's sale offer {'peer', 'item', 'amount', 'zeny', 't'}
        self.topic = None      # an own fact to open a party conversation with {'text', 't'}
        self.floor = None      # the party-chat conversation now open {'a', 'b', 'lines', 'last'} (R5)
        self.started = self.clock()
        self.was = {}          # previous own sample facts: 'base', 'dead', 'supply', 'map'
        self.proposal = None   # own field proposal waiting for an answer {'field', 'move', 't', 'said'}
        self.proposed = None   # time of the last proposal said
        self.heard_plan = None # a peer's proposal to answer {'peer', 'field', 't'}
        self.plan = None       # agreed plan {'field', 'with', 't', 'offline'}
        self.plan_apply = None # an agreed field the supervisor must apply as its own decision {'field', 'with'}
        if self.fixture.get('propose'):
            self.proposal = {'field': self.fixture['propose'], 'move': True, 't': self.clock(), 'said': False}

    # -- persistence of what must survive a restart (cooldowns, hourly count)
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        return {'greeted': dict(data.get('greeted', {})), 'sent': list(data.get('sent', [])),
                'opened': data.get('opened')}

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.state, indent=1), encoding='utf-8')
        tmp.replace(self.path)

    def _bump(self, peer, counter):
        if self.relations:
            self.relations.bump(peer, counter)

    # -- conversations
    def _reopen_s(self):
        """Sitting down the talk flows easier."""
        return SITTING_COOLDOWN_S if self.life and self.life.sitting() else REOPEN_S

    def _open(self, peer, now, channel='public'):
        """The open conversation with peer, a new one, or None while it cools down after closing."""
        c = self.threads.get((peer, channel))
        if c and c['closed'] is None:
            return c
        if c and now - c['closed'] < self._reopen_s():
            return None
        self.threads[peer, channel] = c = {'lines': [], 'turns': 0, 'last': now, 'closed': None, 'due': None,
                                          'channel': channel}
        if channel != 'whisper':
            self.conv[peer] = c
        return c

    def _line(self, peer, speaker, text, t, channel='public'):
        c = self._open(peer, t, channel)
        if c is None:
            return None
        c['lines'].append({'speaker': speaker, 'text': text})
        c['turns'] += 1
        c['last'] = t
        if c['turns'] >= MAX_TURNS:
            self._close(peer, channel)
        return c

    def _close(self, peer, channel):
        c = self.threads.get((peer, channel))
        if c and c['closed'] is None:
            c['closed'], c['due'] = self.clock(), None
            if c['turns'] >= 2:
                self._bump(peer, 'conversations')

    def audience(self, channel='public'):
        """Someone who could read a line on this channel: a non-bot character in view (public), or a non-bot
        member online in the party (party); or the user watching this bot (panel or hidden observer), who reads
        both channels."""
        if self.observed and self.observed():
            return True
        if channel == 'party':
            return any(n not in self.peers and n != self.me for n in (self.party or {}).get('online') or ())
        return any(n not in self.peers and n != self.me for n in self.present)

    def quiet_reply(self, peer, c):
        """A short fixed answer to the last line of a conversation nobody else reads; None once it had one."""
        if c['turns'] >= 2 or not c['lines']:
            return None
        last = c['lines'][-1]['text'].strip()
        own = self.memories and self.memories.reply(peer, last)
        if own:
            return own
        for pattern, options in QUIET:
            if pattern.search(last):
                if options[0] == 'Hi {peer}!' and self.life and self.life.sitting():
                    options = SITTING_HI
                pick = zlib.crc32(f'{self.me}|{peer}|{last}'.encode()) % len(options)
                return options[pick].format(peer=peer)
        return None

    def open_conversation(self, peer, channel=None):
        c = self.threads.get((peer, channel)) if channel else self.conv.get(peer)
        return c if c and c['closed'] is None else None

    def _leave_party_chat(self):
        self.floor = None
        self.people.leave_party_chat()
        if self.inflight and self.inflight.get('channel') == 'party':
            self.inflight['obsolete'] = True
        if self.outbox and self.outbox.get('channel') == 'party':
            self.outbox = None
        for (peer, channel), c in list(self.threads.items()):
            if channel == 'party':
                del self.threads[peer, channel]
                if self.conv.get(peer) is c:
                    self.conv.pop(peer)

    # -- facts the model may state: only this bot's own observations
    def facts(self):
        s = self.sample or {}
        out = {'my_name': self.me}
        plan = self.life and self.life.plan()
        if plan:
            out.update(my_goal=plan['goal'], intended_step=plan['step'])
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

    # -- shared plans (R4)
    def propose(self, field):
        """The supervisor's own field decision moved this bot to field: offer it to the party."""
        if self.plan and self.plan['field'] == field:
            return
        self.plan = None  # an own move ends the previous agreement
        self.proposal = {'field': field, 'move': False, 't': self.clock(), 'said': False}

    def plan_field(self):
        """The agreed field own decisions should keep, or None."""
        return self.plan and self.plan['field']

    def take_plan(self):
        """An agreed field to apply as this bot's own decision (once), or None."""
        out, self.plan_apply = self.plan_apply, None
        return out

    def guide(self):
        """The online member whose field and town trips this bot shares, or None: it decides itself."""
        return next((n for n in self.follows or () if n not in self.ignore and self._party_peer(n)), None)

    def guiding(self):
        return self.follows is not None and not self.guide() and bool(self._battle_party())

    def together(self):
        """Members expected beside this bot on its field, seen there or still on the way."""
        with_guide = self.plan and self.plan['with'] == self.guide()
        return len(self._battle_party()) if self.guiding() or with_guide else 0

    def _guide_step(self, now):
        """As guide: tell the members who came online where the hunt is."""
        if not self.guiding():
            self.company, self.told = {}, set()
            return
        party = self._battle_party()
        self.company = {n: self.company.get(n, now) for n in party}
        self.told &= party
        field = self.own_field()
        s = self.sample or {}
        here = party & set(s.get('party_names') or ()) if field and s.get('map') == field else set()
        self.here = {n: self.here.get(n, now) for n in here}
        self.told |= {n for n, t in self.here.items() if now - t >= HERE_S}  # hunting here already: nothing to say
        if self.life and self.life.out:
            return  # on a pause: nobody is called to a field the guide is not on
        new = party - self.told - here  # said once for those who come online close together
        if field and not self.proposal and new and now - max(self.company[n] for n in new) >= COMPANY_S:
            self.proposal = {'field': field, 'move': False, 't': now, 'said': False, 'here': True}

    def _hear_guide(self, now):
        """Answer a field announced by another member: follow the guide wherever this bot can hunt at all."""
        h, guide = self.heard_plan, self.guide()
        if now - h['t'] > GUIDE_HEARD_S or (guide and h['peer'] != guide):
            self.heard_plan = None
            return None
        if not self._stocked() or self.sample.get('dead'):
            return None
        self.heard_plan = None
        if not guide:
            return self._party_say('stay', h['peer'], STAY, now, h) if self._party_peer(h['peer']) else None
        if h['field'] in (self.own_field(), self.plan and self.plan['with'] == guide and self.plan['field']):
            # already hunting there, or on the way: nothing to say
            self.plan = {'field': h['field'], 'with': guide, 't': now, 'offline': None}
            return None
        ids = self.field_ids(self.sample) if self.field_ids else ()
        if h['field'] in ids:
            return self._party_say('agree', guide, AGREE.format(field=h['field']), now, h)
        return self._party_say('stay', guide, STAY, now, h)

    def _town_step(self, now):
        """Go to town with the guide, or with another member when this bot has something to do there."""
        h, s = self.town, self.sample or {}
        if not h or now < h['at']:
            return None
        self.town = None
        field = self.own_field()
        worth = h['peer'] == self.guide() or s.get('weight', 0) >= TOWN_WEIGHT * (s.get('weight_max') or 1e9) \
            or self.have(601) == 0
        if now - h['t'] > TOWN_HEARD_S or not worth or s.get('dead') or s.get('map') != field or not self._stocked() \
                or (self.trip_t is not None and now - self.trip_t < TOWN_GAP_S):
            return None
        request = {'id': f'town-{int(now * 1000) % 10**9}', 'action': 'town'}
        self.inflight = {'id': request['id'], 'sent': now, 'peer': h['peer'], 'kind': 'town', 'text': '', 'about': h}
        return request

    def _plan_step(self, now, blocked):
        self._guide_step(now)
        p = self.plan
        if p:
            if not self.in_party(p['with']):
                self.plan = None
            elif self._party_peer(p['with']):
                p['offline'] = None
            elif p['offline'] is None:
                p['offline'] = now
            elif now - p['offline'] > PLAN_OFFLINE_S:
                self.plan = None
        if self.heard_plan and self.follows is not None:
            answer = self._hear_guide(now)
            if answer:
                return answer
        elif self.heard_plan:
            h, self.heard_plan = self.heard_plan, None
            if now - h['t'] <= 30 and self._party_peer(h['peer']) and self._stocked():
                ids = set(self.field_ids(self.sample) or ()) if self.field_ids else set()
                if h['field'] in ids and self._fit() and not blocked and not self.verify:
                    return self._party_say('agree', h['peer'], AGREE.format(field=h['field']), now, h)
                return self._party_say('stay', h['peer'], STAY, now, h)
        q = self.proposal
        if q and now - q['t'] > (120 if q['said'] else 600):
            self.proposal = q = None  # no answer, or no party member to tell: the move (if own) stands, alone
        if q and not q['said'] and self._stocked() and self._fit() \
                and (self.guiding() or self.proposed is None or now - self.proposed >= PLAN_COOLDOWN_S):
            peer = next((n for n in sorted(self.peers) if n not in self.ignore and self._party_peer(n)), None)
            if peer:
                return self._party_say('propose', peer, (HERE if q.get('here') else PROPOSE).format(field=q['field']), now, q)
        return None

    def leader(self):
        """The party leader: the first project bot name (the same for every bot)."""
        return min({self.me} | (self.peers - self.ignore))

    def turn_partner(self, who):
        """The next online party member after who, by name and cyclically (R5); None alone."""
        online = sorted({n for n in ((self.party or {}).get('online') or ()) if n not in self.ignore} | {who})
        if len(online) < 2:
            return None
        return online[(online.index(who) + 1) % len(online)]

    def _addressed(self, speaker, text, names=None):
        """The member a line names at its start ('Sela, ...', 'Hey Sela!'), if any; by default the
        online party members, for public chat every known bot."""
        head = re.sub(r'^(hey|hi|hello)\s+', '', text.strip(), flags=re.I)
        for name in sorted(((self.party or {}).get('online') or ()) if names is None else names):
            if name != speaker and name not in self.ignore and re.match(rf'{re.escape(name)}\b', head):
                return name
        return None

    def _floor_line(self, speaker, text, t):
        """Track the single party-chat conversation every member derives from the same lines."""
        f = self.floor
        if f and t - f['last'] <= IDLE_S and f['lines'] < MAX_TURNS:
            if speaker in (f['a'], f['b']):
                f['lines'] += 1
                f['last'] = t
            return
        partner = self._addressed(speaker, text) or self.turn_partner(speaker)
        self.floor = {'a': speaker, 'b': partner, 'lines': 1, 'last': t} if partner else None

    def floor_open(self, now):
        f = self.floor
        return bool(f and now - f['last'] <= IDLE_S and f['lines'] < MAX_TURNS)

    def _battle_party(self):
        """The other members of this bot's party who are online now."""
        return {n for n in ((self.party or {}).get('online') or ()) if self.in_party()} - self.ignore - {self.me}

    def _beside(self):
        """Party members in view, the best friend first."""
        bond = self.memories.bond if self.memories else lambda n: 0
        return sorted(self._battle_party() & set(self.present), key=lambda n: (-round(bond(n), 1), self.present[n]))

    def _party_peer(self, name):
        """A member of this bot's party, online now: reachable over party chat at any distance."""
        return self.in_party(name) and name in ((self.party or {}).get('online') or ())

    def _party_step(self, now):
        """Answer a pending invite, or (as leader) create the party and invite a friendly peer."""
        if self.invite:
            inv, self.invite = self.invite, None
            if now - inv['t'] <= INVITE_REPLY_S:
                leader = self.leader()
                own = inv['party'] in {party_name(n) for n in self.peers | {self.me}}
                accept = not self.in_party() and (not own or leader != self.me and inv['party'] == party_name(leader))
                return self._party_act('party_reply', 'invite', now, party=inv['party'], accept=accept)
        if self.party is None:
            return None  # membership unknown yet
        if (self.in_party() and self.party.get('members') == [self.me] and self.party.get('party') != party_name(self.leader())
                and now - self.party_tried.get('leave', -CREATE_RETRY_S) >= CREATE_RETRY_S):
            return self._party_act('party_leave', 'leave', now)  # alone in an old party: it would block the leader's invite
        for peer in sorted(self.peers):
            if self.me != self.leader() or peer in self.ignore or peer not in self.present or self.in_party(peer):
                continue
            c = self.conv.get(peer)
            talked = c and any(line['speaker'] == peer for line in c['lines'])
            known = self.relations and (self.relations.summary(peer).get('messages_in') or 0) > 0
            if not (talked or known):
                continue  # invite only a peer that has talked to this bot (now, or before: relationship memory)
            if not self.in_party():
                if now - self.party_tried.get('create', -CREATE_RETRY_S) >= CREATE_RETRY_S:
                    return self._party_act('party_create', 'create', now, name=party_name(self.me))
            elif self.party.get('leader') == self.me and now - self.party_tried.get(peer, -INVITE_RETRY_S) >= INVITE_RETRY_S:
                return self._party_act('party_invite', peer, now, to=peer)
        return None

    # -- need and gift
    def have(self, item):
        return int(((self.sample or {}).get('inventory') or {}).get(str(item), 0))

    def want(self, item):
        return int((self.fixture.get('stock') or {}).get(str(item), STOCK[item][1]))

    def _deal_act(self, action, peer, item, amount, now, zeny=0):
        key = f'{action}-{peer.lower()}-{int(now * 1000) % 10**9}'
        role = 'give' if action == 'deal_give' else 'receive'
        if self.ledger:
            try:
                self.ledger.begin(key, peer, role, item, amount, zeny)
            except RuntimeError:
                return None  # an unreconciled deal: no new one
        request = {'id': key, 'action': action, ('to' if role == 'give' else 'from'): peer, 'item': item,
                   'amount': amount, 'zeny': zeny}
        self.inflight = {'id': key, 'sent': now, 'peer': peer, 'kind': action, 'text': '', 'item': item,
                         'amount': amount, 'zeny': zeny}
        return request

    def _deal_result(self, f, e, now):
        role = 'give' if f['kind'] == 'deal_give' else 'receive'
        ok = e['type'] == 'act_done' and e.get('result') == 'complete'
        status = None
        if self.ledger:
            status = (self.ledger.completed(f['id'], e.get('before'), e.get('after'), e.get('zeny_before'),
                                            e.get('zeny_after')) if ok
                      else self.ledger.failed(f['id'], e.get('before'), e.get('after'), e.get('error', ''),
                                              started='before' in e or e['type'] != 'act_failed',
                                              commit_attempted=e.get('commit_attempted'),
                                              zeny_before=e.get('zeny_before'), zeny_after=e.get('zeny_after')))
        if ok and status == 'pending':
            self.verify = {'id': f['id'], 'item': f['item'], 'peer': f['peer'], 'role': role, 'amount': f.get('amount'),
                           'zeny': f.get('zeny', 0), 'until': now + VERIFY_S, 'next': now}
        elif ok and not self.ledger:
            self._deal_done(f['peer'], role, 'completed', item=f['item'], amount=f.get('amount'), zeny=f.get('zeny', 0))
        else:
            self._deal_done(f['peer'], role, status or 'failed', e.get('error'))

    def _deal_done(self, peer, role, status, error=None, item=None, amount=None, zeny=0):
        entry = {'peer': peer, 'role': role, 'status': status, 'error': error, 'kind': 'sale' if zeny else 'gift'}
        if zeny and item in NPC and amount:
            sell, buy = NPC[item]
            # value against the NPC: what the seller earns over selling to the shop, what the buyer saves
            entry.update(zeny=zeny, value=zeny - amount * sell if role == 'give' else amount * buy - zeny)
        self.deal_log.append(entry)
        if status == 'completed':
            if not zeny:
                self._bump(peer, 'helps_given' if role == 'give' else 'helps_received')
            self._bump(peer, 'deals_ok')
        elif status != 'not_applied':
            self._bump(peer, 'deals_failed')

    def _verify_step(self, now):
        v = self.verify
        if not v or now < v['next']:
            return
        v['next'] = now + 3
        try:
            count, zeny = self.server_count(v['item'])
            status = self.ledger.check_server(v['id'], count, zeny)
        except Exception:  # the database may be briefly unavailable: retry until the deadline
            status = 'pending'
        if status == 'pending' and now < v['until']:
            return
        if status == 'pending':
            self.ledger.give_up(v['id'], 'server count never matched the client')
            status = 'ambiguous'
        self.verify = None
        self._deal_done(v['peer'], v['role'], status, item=v['item'], amount=v.get('amount'), zeny=v.get('zeny', 0))

    def _stocked(self):
        """A connected sample with its inventory loaded (the first ones after login carry an empty one)."""
        return bool(self.sample and self.sample.get('inventory'))

    def _surplus(self, item):
        return self.have(item) - self.want(item) if item in STOCK and self.sample else 0

    def _reciprocity_ok(self, peer):
        if peer in (self.fixture.get('reciprocity_full') or ()):
            return False
        r = self.relations.summary(peer) if self.relations else {}
        return (r.get('helps_given') or 0) - (r.get('helps_received') or 0) < RECIPROCITY_MAX

    def _trade_step(self, now):
        """Reconcile, receive an offered gift, start an agreed gift, answer a request, or ask for a need."""
        if self.verify:
            self._verify_step(now)
        if self.verify:
            return None  # one deal at a time, reconciled before anything else
        blocked = bool(self.ledger and self.ledger.blocked())
        if self.resay and now >= self.resay['at']:
            r, self.resay = self.resay, None
            request = self._party_say(r['kind'], r['peer'], r['text'], now, r['about'])
            self.inflight['tries'] = r['tries']
            return request
        plan = self._plan_step(now, blocked)
        if plan:
            return plan
        trip = self._town_step(now)
        if trip:
            return trip
        if self.offer:
            o, self.offer = self.offer, None
            a = self.ask
            if a and a['peer'] == o['peer'] and a['item'] == o['item'] and o['amount'] == a['amount'] \
                    and now - o['t'] <= 30 and not blocked:
                self.ask = None
                return self._deal_act('deal_expect', o['peer'], o['item'], o['amount'], now, o.get('zeny', 0))
        if self.sale_heard:
            h, self.sale_heard = self.sale_heard, None
            a = self.ask
            if a and a['peer'] == h['peer'] and a['item'] == h['item'] and a['amount'] == h['amount'] \
                    and now - h['t'] <= 30:
                sell_buy = NPC.get(h['item'])
                zeny = int((self.sample or {}).get('zeny') or 0)
                fair = sell_buy and h['zeny'] <= h['amount'] * sell_buy[1]
                accept = bool(fair and zeny - h['zeny'] >= RESERVE_ZENY and not blocked)
                if not accept:
                    self.ask = None
                return self._party_say('accept' if accept else 'refuse', h['peer'], ACCEPT if accept else REFUSE, now, h)
        if self.give and now >= self.give['at']:
            g, self.give = self.give, None
            if not blocked and self._surplus(g['item']) >= g['amount'] and g['peer'] in self.present:
                return self._deal_act('deal_give', g['peer'], g['item'], g['amount'], now, g.get('zeny', 0))
        if self.sale and now - self.sale['t'] > 60:
            self.sale = None
        if self.request:
            r, self.request = self.request, None
            if now - r['t'] > 30 or not self.in_party(r['peer']):
                return None
            if not self._stocked():
                self.request = r  # the inventory arrives a few seconds after login: answer once it is known
                return None
            name = STOCK[r['item']][0] if r['item'] in STOCK else None
            can = (name and not blocked and self._fit() and self._surplus(r['item']) >= r['amount']
                   and r['amount'] <= ASK_MAX)
            if can and self._reciprocity_ok(r['peer']):
                return self._party_say('offer', r['peer'], OFFER.format(n=r['amount'], name=name), now, r)
            if can and r['item'] in PRICE:  # no more gifts to this peer for now: sell instead (E5)
                zeny = r['amount'] * PRICE[r['item']]
                self.sale = {**r, 'zeny': zeny, 't': now}
                return self._party_say('sell', r['peer'], SALE.format(n=r['amount'], name=name, z=zeny), now, self.sale)
            return self._party_say('decline', r['peer'], DECLINE.format(name=name or 'that'), now, r)
        if self.ask and now - self.ask['t'] > ASK_WAIT_S:
            self.ask = None
        if self.ask or blocked or not self._stocked() or not self._fit():
            return None
        for peer in [self.turn_partner(self.me)]:  # R5: only the turn partner answers a request
            if peer is None or peer in self.ignore or peer not in self.present or not self.in_party(peer):
                continue
            for item, (name, _) in sorted(STOCK.items()):
                have, want = self.have(item), self.want(item)
                if have < want and now - self.asked.get(item, -ASK_COOLDOWN_S) >= ASK_COOLDOWN_S:
                    amount = min(want - have, ASK_MAX)
                    self.asked[item] = now
                    self.ask = {'peer': peer, 'item': item, 'amount': amount, 't': now}
                    return self._party_say('ask', peer, REQUEST.format(n=amount, name=name), now, self.ask)
        return None

    def free_for_trip(self):
        """Optional solo errands may not displace an interaction, emergency or commitment."""
        return not (self.in_party() or self.inflight or self.plan or self.plan_apply or self.town
                    or self.give or self.offer or self.verify or self.request or self.people.busy()
                    or (self.favors and (self.favors.active or self.favors.pending
                        or abs((self.favors.data.get('meeting') or {}).get('due', 0) - self.clock()) < 900))
                    or set((self.sample or {}).get('ai') or ()) & {'attack', 'skill_use', 'NPC', 'buyAuto',
                                                                   'sellAuto', 'storageAuto', 'deal'})

    def _life_step(self, now):
        """A pause, its announcement or an emote; while sitting together, something to talk about."""
        life = self.life
        if not life:
            return None
        people = set((self.party or {}).get('online') or ()) - self.peers - self.ignore - {self.me}
        busy = bool(self.give or self.offer or self.request or self.verify or self.heard_plan or self.town
                    or self.plan_apply or (self.favors and self.favors.reserved(now)))
        r = life.next(now, self.own_field(), human=bool(people), busy=busy)
        if r and r['kind'] == 'shopping':
            if (not self.free_for_trip() or not self._fit() or r['item'] != (life.state.get('goal') or {}).get('id')
                    or life.progress() < 1 or not life.s or not 0 <= now - life.s['t'] <= 10):
                life.todo.remove(r)
                return None
        if not r:
            beside = self._beside()
            c = beside and self.conv.get(beside[0])
            if beside and not self.topic and not self.floor_open(now) and not (c and (c['closed'] is None or now - c['closed'] < SITTING_COOLDOWN_S)):
                text = life.talk(now, self.callouts.monsters,
                                 self.memories and (lambda: self.memories.recall(beside[0], now)))
                self.topic = text and {'text': text, 't': now, 'peer': beside[0]}
            return None
        if 'say' in r:
            if not self._battle_party():
                life.result(r, True, '', now)  # nobody to tell
                return None
            request = self._party_say('life', self.me, r['say'], now, r)
        else:
            request = {'id': f"{r['kind']}-{int(now * 1000) % 10**9}", 'action': r['action']}
            request.update({'stops': r['stops'], 'sell': r['sell']} if r['action'] == 'outing' else
                           {'emote': r['id_emote']} if r['action'] == 'emote' else {})
            self.inflight = {'id': request['id'], 'sent': now, 'peer': self.me, 'kind': 'life', 'text': '', 'about': r}
            if r['action'] == 'outing':
                self.callouts.trip_t = now  # already said where it goes
        return request

    def _party_say(self, kind, peer, text, now, about=None):
        request = {'id': f'{kind}-{peer.lower()}-{int(now * 1000) % 10**9}', 'action': 'say', 'channel': 'party',
                   'text': text}
        request['party'] = (self.party or {}).get('party', '')
        self.inflight = {'id': request['id'], 'sent': now, 'peer': peer, 'kind': kind, 'text': text,
                         'channel': 'party', 'about': about}
        return request

    def _say(self, kind, peer, text, now, channel='public'):
        request = {'id': f'{kind}-{peer.lower()}-{int(now * 1000) % 10**9}', 'action': 'say', 'channel': channel,
                   'text': text}
        if channel == 'public':
            request['near'] = peer  # public chat reaches only nearby players; party chat reaches the party
        elif channel == 'whisper':
            request['to'] = peer
        elif channel == 'party':
            request['party'] = (self.party or {}).get('party', '')
        self.inflight = {'id': request['id'], 'sent': now, 'peer': peer, 'kind': kind, 'text': text,
                         'channel': channel}
        self.tried[peer] = now
        return request

    def step(self, events):
        """New own events since the last call -> at most one act request (dict) or None."""
        now = self.clock()
        for e in events:
            if (self.inflight and self.inflight.get('obsolete') and e.get('id') == self.inflight['id']
                    and e.get('type') in ('act_done', 'act_failed')):
                self.inflight = None
                continue
            self.callouts.note(e)
            if self.favors:
                self.favors.note(e, now)
            if self.life:
                self.life.note(e)
            if self.memories:
                self.memories.note(e)
            kind = e.get('type')
            if kind == 'act_done' and e.get('action') == 'say' and e.get('channel') == 'party' \
                    and not trade_line(e.get('text') or ''):
                self._floor_line(self.me, e['text'].strip(), e['t'])  # own party line: the floor counts it too
            if kind == 'sample' and e.get('connected'):
                self._facts_changed(e)
                self.sample = e
                if self.life and self.life.activities:
                    self.life.activity(now, self.own_field(), accompanying='follow' in (e.get('ai') or ()))
            elif kind == 'kill' and e.get('name'):
                self.kills[e['name']] = self.kills.get(e['name'], 0) + 1
            elif kind == 'seen':
                name = e.get('name')
                if e.get('event') == 'appear':
                    self.present[name] = e['t']
                    if name in self.peers:
                        self._bump(name, 'seen')
                    elif self.people.is_person(name):
                        self.people.appeared(name, e['t'])
                else:
                    self.present.pop(name, None)
            elif kind in ('map', 'disconnected', 'in_game'):
                self.present.clear()
            elif kind == 'died' and self.plan and e.get('map') == self.plan['field'] \
                    and self.plan['with'] != self.guide():  # with the guide it goes back, unless the map is refused
                self.plan = None  # the map is now dangerous for this bot: decide alone again
            elif kind == 'party_state':
                if (self.party or {}).get('party') != e.get('party') or not e.get('joined'):
                    self._leave_party_chat()
                self.party = e
            elif kind == 'party_invite':
                self.invite = {'party': e.get('party', ''), 't': e['t']}
            elif kind == 'healed' and self.people.is_person(e.get('by')):
                self.people.helped(e['by'], e['t'])
            elif kind == 'chat' and self.people.is_person(e.get('speaker')):
                self.people.hear(e['speaker'], e.get('text') or '', e.get('channel'), e['t'])
            elif kind == 'chat' and e.get('speaker') in self.peers and e.get('channel') != 'whisper' \
                    and not trade_line(e.get('text') or '') \
                    and (self.people.talking(e.get('channel'), e['t']) or self.people.meant(e.get('text') or '')):
                self.people.bot_spoke(e['speaker'], e['channel'], e['t'], e.get('text') or '')  # an answer to that person, not an opener
            elif kind == 'chat' and e.get('channel') == 'party':
                text = (e.get('text') or '').strip()
                if e.get('speaker') in self.peers and text and not trade_line(text):  # own lines: from act_done
                    self._floor_line(e['speaker'], text, e['t'])
                self._party_line(e)
            elif kind == 'chat':
                peer = e.get('speaker')
                if peer in self.peers and peer not in self.ignore and e.get('channel') in CHANNELS:
                    if self.relations:
                        self.relations.heard(peer, e.get('text', ''), e['channel'])
                    self._bump(peer, 'messages_in')
                    if e['channel'] == 'public' and self._addressed(
                            peer, e.get('text', ''), self.peers | {self.me}) not in (None, self.me):
                        continue  # 'Hello Nilo...' heard by Sela is not said to Sela (R5)
                    if e['channel'] == 'public' and HI_RE.search(e.get('text', '')):
                        self.state['greeted'][peer] = e['t']
                        self._save()
                    c = self._line(peer, peer, e.get('text', ''), e['t'], e['channel'])
                    if c and c['closed'] is None:
                        c['due'] = e['t']
            elif self.inflight and kind in ('act_done', 'act_failed') and e.get('id') == self.inflight['id']:
                f, self.inflight = self.inflight, None
                if f['kind'] == 'favor_control':
                    self.favors.result(f['about'], kind == 'act_done', now)
                elif f['kind'].startswith('person'):
                    self.people.result(f, kind == 'act_done', str(e.get('error', '')), now)
                elif f['kind'] == 'life':
                    self.life.result(f['about'], kind == 'act_done', str(e.get('error', '')), now)
                elif f['kind'] == 'town':
                    if kind == 'act_done':
                        self.callouts.join(f['peer'], now)
                        self.trip_shared = True
                    elif 'busy' in str(e.get('error', '')) or 'rate limit: too soon' in str(e.get('error', '')):
                        self.town = {**f['about'], 'at': now + 3}  # after this fight
                elif f['kind'] == 'callout':
                    if kind == 'act_done':
                        self.callouts.sent(*f['about'], now)
                elif f['kind'] in ('deal_give', 'deal_expect'):
                    self._deal_result(f, e, now)
                elif f['kind'] in ('ask', 'offer', 'decline', 'sell', 'accept', 'refuse', 'propose', 'agree', 'stay'):
                    if kind == 'act_done':
                        self.state['sent'].append(e['t'])
                        self._save()
                        self._bump(f['peer'], 'messages_out')
                        if f['kind'] == 'offer':
                            a = f['about']
                            self.give = {'peer': a['peer'], 'item': a['item'], 'amount': a['amount'],
                                         'at': e['t'] + GIVE_DELAY_S}
                        elif f['kind'] == 'propose':
                            self.proposed = e['t']
                            if self.guiding():  # an announcement: nobody's answer changes it
                                self.proposal, self.told = None, {n for n, t in self.company.items() if now - t >= COMPANY_S}
                            if self.proposal:
                                self.proposal['said'], self.proposal['t'] = True, e['t']
                        elif f['kind'] == 'agree':  # the plan is agreed: the supervisor applies the field
                            self.plan = {'field': f['about']['field'], 'with': f['peer'], 't': e['t'], 'offline': None}
                            self.plan_apply = {'field': f['about']['field'], 'with': f['peer']}
                        elif f['kind'] == 'accept':  # agreed to buy: arm the paying side now
                            h = f['about']
                            self.ask = None
                            self.offer = {'peer': h['peer'], 'item': h['item'], 'amount': h['amount'],
                                          'zeny': h['zeny'], 't': e['t']}
                            self.ask = {'peer': h['peer'], 'item': h['item'], 'amount': h['amount'], 't': e['t']}
                    elif f['kind'] != 'ask':
                        # an answer refused by r1_act's gap between lines: say it again once the gap has passed
                        tries = f.get('tries', 0) + 1
                        if tries <= PARTY_SAY_TRIES and str(e.get('error', '')).startswith('rate limit'):
                            self.resay = {'kind': f['kind'], 'peer': f['peer'], 'text': f['text'],
                                          'about': f['about'], 'at': now + RETRY_S, 'tries': tries}
                    else:
                        # not sent (e.g. r1_act's gap after a chat line): ask again in a few seconds
                        self.ask = None
                        self.asked[f['about']['item']] = now - ASK_COOLDOWN_S + RETRY_S
                elif f['kind'].startswith('party_'):
                    error = str(e.get('error', ''))
                    if kind == 'act_failed' and (error.startswith('peer ') or error == 'rate limit: too soon'):
                        # retry soon: the peer may come near, r1_act's gap passes in seconds
                        retry = INVITE_RETRY_S if f['kind'] == 'party_invite' else CREATE_RETRY_S
                        self.party_tried[f['peer']] = now - retry + RETRY_S
                    # otherwise the outcome shows up in party_state
                elif kind == 'act_done':
                    self.state['sent'].append(e['t'])
                    if f['kind'] == 'greet' or (f.get('channel') == 'public' and HI_RE.search(f['text'])):
                        self.state['greeted'][f['peer']] = e['t']
                    self._save()
                    self._bump(f['peer'], 'messages_out')
                    self._line(f['peer'], self.me, f['text'], e['t'], f.get('channel', 'public'))
                    if f['kind'] == 'open':
                        self.state['opened'] = e['t']
                        self._save()
                    self.outbox = None
                elif f['kind'] == 'open' and str(e.get('error', '')).startswith('rate limit: too soon'):
                    self.topic = {'text': f['text'], 't': now, 'at': now + RETRY_S}  # after r1_act's gap between lines
                elif (str(e.get('error', '')).startswith('peer ') and f['kind'] == 'say'
                      and f.get('channel') == 'public'):
                    c = self.open_conversation(f['peer'], 'public')
                    if c and self._party_peer(f['peer']):
                        # too far for public chat, but in the party: carry the conversation over party chat
                        c = self._open(f['peer'], now, 'party')
                        if not c:
                            continue
                        # name the peer, so a third member knows who this line is for (R5 floor)
                        named = f"{f['peer']}, {f['text']}"
                        text = f['text'] if self._addressed(self.me, f['text']) == f['peer'] or len(named) > TEXT_MAX \
                            else named
                        self.outbox = {'peer': f['peer'], 'text': text, 'since': now, 'channel': 'party'}
                    else:
                        self.outbox = self.outbox or {'peer': f['peer'], 'text': f['text'], 'since': now}
        for (peer, channel), c in list(self.threads.items()):
            if c['closed'] is None and now - c['last'] > IDLE_S:
                self._close(peer, channel)
        limit = DEAL_CONFIRM_S if self.inflight and self.inflight['kind'] in ('deal_give', 'deal_expect') else CONFIRM_S
        if self.inflight and now - self.inflight['sent'] > limit:
            self.inflight = None  # r1_act never answered (not in game): give up this attempt
        if self.inflight:
            return None
        if self.favors:
            request = self.favors.step(self, now)
            if request:
                return request
        if self.life and self.life.away():
            return self._life_step(now)
        person = self.people.step(now)
        if person:
            return person
        if self.favors and self.favors.active:
            return None  # do not start another outing, deal or social activity during a favor
        if self.favors:
            invitation = self.favors.offer(self, now)
            if invitation:
                return invitation
        party = self._party_step(now) or self._trade_step(now)
        if party:
            return party
        call = self.callouts.next(now)
        if call:
            return self._party_say('callout', self.me, call[2], now, call[:2])
        pause = self._life_step(now)
        if pause:
            return pause
        self.state['sent'] = [t for t in self.state['sent'] if now - t < 3600]
        capped = len(self.state['sent']) >= MAX_PER_HOUR
        # 1. A drafted line still waiting for the peer to come close.
        if self.outbox:
            o = self.outbox
            if (now - o['since'] > RETRY_WINDOW_S or capped
                    or not self.open_conversation(o['peer'], o.get('channel', 'public'))):
                self.outbox = None
            elif now - self.tried.get(o['peer'], 0) >= RETRY_S and self._fit():
                return self._say('say', o['peer'], o['text'], now, o.get('channel', 'public'))
        # 2. A drafted reply that just arrived.
        if self.talker and not self.people.busy():
            drafted = self.talker.poll()
            if drafted and self.reply_to:
                (peer, channel, original, turns), self.reply_to = self.reply_to, None
                if (drafted.get('peer') == peer and drafted.get('text') and not capped and self._fit()
                        and self.open_conversation(peer, channel) is original and original['turns'] == turns
                        and not trade_line(drafted['text'])):
                    return self._say('say', peer, drafted['text'], now, channel)
        if capped or not self._fit():
            return None
        # 3. A line to answer: with an audience, ask the model for a draft (sent on a later step); else a quiet reply.
        if (self.talker or self.AUDIENCE_ONLY) and not (self.talker and self.talker.busy()):
            for (peer, channel), c in list(self.threads.items()):
                if c['closed'] is None and c['due'] is not None:
                    due, c['due'] = c['due'], None
                    if now - due > STALE_S or peer in self.ignore:
                        continue
                    if not (self.talker and not self.gpu_busy and (self.audience(channel) or not self.AUDIENCE_ONLY)):
                        text = self.quiet_reply(peer, c)
                        if text is None:
                            self._close(peer, channel)
                            continue
                        self.stats['quiet'] += 1
                        return self._say('say', peer, text, now, channel)
                    self.stats['drafts'] += 1
                    if self.observed and self.observed():
                        self.stats['drafts_observed'] += 1
                    relation = dict(self.relations.summary(peer)) if self.relations else {}
                    relation.pop('recently_said_by_them', None)  # only this thread supplies quotations
                    if self.memories:
                        relation = {**relation, **self.memories.about(peer)}
                    try:
                        self.talker.request(peer, self.facts(), relation, c['lines'], last=c['turns'] + 1 >= MAX_TURNS)
                        self.reply_to = (peer, channel, c, c['turns'])
                    except (RuntimeError, ValueError, BufferError):
                        pass  # the model is unavailable: this line stays unanswered
                    return None
        # 4. Greet a peer that came into view.
        for name, since in sorted(self.present.items(), key=lambda kv: kv[1]):
            if name not in self.peers or name in self.ignore or now - since > STALE_S or self.in_party(name):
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
            return self._say('greet', name, (self.memories and self.memories.greeting(name))
                             or GREETING.format(name=name), now)
        # 5. Open a party conversation with an own fact, or (leader) ask how the hunt goes.
        return self._opener(now)

    def _facts_changed(self, e):
        """Own facts worth a party-chat opener, from consecutive own samples."""
        was, base = self.was, (e.get('level') or {}).get('base')
        supply = bool(SUPPLY_AI & set(e.get('ai') or ()))
        if was:
            if base and was.get('base') and base > was['base']:
                self.topic = {'text': LEVEL_UP.format(n=base), 't': e['t']}
            elif was.get('dead') and not e.get('dead'):
                self.topic = {'text': REVIVED, 't': e['t']}
            elif was.get('supply_map') and not supply and e.get('map') != was['supply_map']:
                if not self.trip_shared and not (self.life and self.life.out):  # those who came along know
                    self.topic = {'text': RESTOCKED, 't': e['t']}
                self.trip_shared = False
        if not supply and was.get('supply_map') and e.get('map') != was['supply_map']:
            was.pop('supply_map')
        if supply:
            self.trip_t = e['t']
            was['supply_map'] = e.get('map')
        was.update(base=base or was.get('base'), dead=e.get('dead'))

    def _opener(self, now):
        if self.topic and now - self.topic['t'] > TOPIC_TTL_S:
            self.topic = None
        opened = self.state.get('opened')
        sitting = self.life and self.life.sitting()
        if opened is not None and now - opened < (SITTING_COOLDOWN_S if sitting else OPEN_COOLDOWN_S):
            return None
        online = set((self.party or {}).get('online') or ())
        if self.floor_open(now):
            return None  # one party conversation at a time (R5)
        partner = self.turn_partner(self.me)
        beside = ([self.topic['peer']] if self.topic.get('peer') else self._beside()) if sitting and self.topic else []
        for peer in beside or [partner]:  # sitting together it talks to the one beside it, by name
            if peer is None or peer in self.ignore or not self.in_party(peer) or peer not in online:
                continue
            c = self.conv.get(peer)
            if c and (c['closed'] is None or now - c['closed'] < self._reopen_s()):
                continue
            if self.topic:
                if now < self.topic.get('at', 0):
                    return None  # r1_act's gap after a refused opener
                text, self.topic = self.topic['text'], None
                if peer != partner:
                    text = f'{peer}, {MID_SENTENCE.sub(lambda m: m[0].lower(), text)}'
                return self._say('open', peer, text, now, 'party')
            last = max([self.started, opened or 0] + [x['last'] for x in self.conv.values()])
            if self.party.get('leader') == self.me and now - last >= CHECKIN_S:
                return self._say('open', peer, CHECKIN, now, 'party')
        return None

    def _party_line(self, e):
        """Party chat from a peer: only the fixed request/offer/decline lines mean anything."""
        peer, text = e.get('speaker'), (e.get('text') or '').strip()
        if peer not in self.peers or peer in self.ignore:
            return
        self._bump(peer, 'messages_in')
        m = REQUEST_RE.match(text)
        if m and m.group(2) in NAMES and self.turn_partner(peer) == self.me:
            self.request = {'peer': peer, 'item': NAMES[m.group(2)], 'amount': int(m.group(1)), 't': e['t']}
            return
        m = OFFER_RE.match(text)
        if m and m.group(2) in NAMES:
            self.offer = {'peer': peer, 'item': NAMES[m.group(2)], 'amount': int(m.group(1)), 't': e['t']}
            return
        m = SALE_RE.match(text)
        if m and m.group(2) in NAMES:
            self.sale_heard = {'peer': peer, 'item': NAMES[m.group(2)], 'amount': int(m.group(1)),
                               'zeny': int(m.group(3)), 't': e['t']}
            return
        s = self.sale
        if s and s['peer'] == peer and text in (ACCEPT, REFUSE):
            self.sale = None
            if text == ACCEPT:
                self.give = {'peer': peer, 'item': s['item'], 'amount': s['amount'], 'zeny': s['zeny'],
                             'at': e['t'] + GIVE_DELAY_S}
            return
        m = DECLINE_RE.match(text)
        if m and self.ask and self.ask['peer'] == peer and m.group(1) == STOCK[self.ask['item']][0]:
            self.ask = None
        if self.life:
            self.life.heard(peer, text, e['t'], self.memories.bond(peer) if self.memories else 0)
        if heard_town(text):  # not everyone turns around in the same second
            self.town = {'peer': peer, 't': e['t'], 'at': e['t'] + 1 + zlib.crc32(self.me.encode()) % 5}
        if any(m.group(1) == self.me for p in PATTERNS['join'] if (m := p.match(text))):
            self.trip_shared = True
        m = PROPOSE_RE.match(text)
        if m:
            self.heard_plan = {'peer': peer, 'field': m.group(1), 't': e['t']}
        q = self.proposal
        m = AGREE_RE.match(text)
        if m and q and q['said'] and m.group(1) == q['field']:
            self.proposal = None
            self.plan = {'field': q['field'], 'with': peer, 't': e['t'], 'offline': None}
            if q['move']:
                self.plan_apply = {'field': q['field'], 'with': peer}
        if text == STAY and q and q['said']:
            self.proposal = None
        if trade_line(text) or not text or not self.in_party(peer):
            return
        f = self.floor
        if not f or {f['a'], f['b']} != {peer, self.me}:
            return  # the floor belongs to two other members (R5): listen, do not answer
        # any other line from a party member: conversation over party chat, at any distance
        if self.relations:
            self.relations.heard(peer, text, 'party')
        c = self._line(peer, peer, text, e['t'], 'party')
        if c and c['closed'] is None:
            c['due'] = e['t']

    def close(self):
        if self.relations:
            self.relations.close()
        if self.ledger:
            self.ledger.close()


def write_request(observer_dir, request):
    """Atomic hand-off to r1_act: write aside, then rename into place."""
    target = Path(observer_dir)/'act.request'
    tmp = target.with_suffix('.writing')
    tmp.write_text(json.dumps(request), encoding='utf-8')
    tmp.replace(target)

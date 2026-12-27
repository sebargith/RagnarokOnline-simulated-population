"""Voluntary, short local favors for players. Chat never supplies a route, skill or target ID."""
import json
import re
import secrets
import unicodedata
from pathlib import Path

# The bridge checks these constraints again with live actors. Only the requester can replace a task.
DURATION = {'come': 45, 'follow': 180, 'wait': 60, 'heal': 12}
DANGER = {'attack', 'buyAuto', 'sellAuto', 'storageAuto', 'NPC', 'skill_use', 'deal'}
INTENTS = {
    'stop': r'(?:stop(?: following(?: me)?)?|cancel|leave me alone|para|basta|deja de seguirme|no me sigas|cancela)',
    'wait': r'(?:wait(?: here| for me)?|stay here|espera(?: aqui)?|esperame|quedate aqui)',
    'follow': r'(?:follow me|come with me|sigueme|ven conmigo|acompaname)',
    'come': r'(?:come(?: here| to me)?|ven(?: aqui| a mi)?|acercate)',
    'heal': r'(?:heal me|heal|curame|saname)',
}
ACCEPT = {'come': 'Coming over.', 'follow': "I'll follow you on this field for a bit.",
          'wait': "I'll wait here for a minute.", 'heal': "I'll try to heal you."}
REFUSAL = {'busy': "I'm busy right now.", 'unsafe': 'I need to recover first.',
           'unseen': "I can't see you. Come closer?", 'unknown': "I need a moment to get my bearings.",
           'goal': "I'm close to my goal. Maybe later?", 'trust': "I'd rather go on my own right now.",
           'skill': "I can't cast Heal right now.", 'ally': 'I can only check your HP in my party.',
           'healthy': "You seem fine right now.", 'stopped': "I'm not following you.",
           'expired': 'I missed that. Ask me again?', 'rejected': "I can't do that here right now."}


def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text.casefold())
                   if unicodedata.category(c) != 'Mn').strip(' ,.?!¡¿')


def intent(text, me, direct=False):
    """Full phrases only. An unaddressed broadcast must never mobilize the whole party."""
    clean = normalize(' '.join(text.split()))
    name = re.escape(normalize(me))
    head = re.match(rf'^(?:(?:hey|hi|hola)[, ]+)?@?{name}[,: ]+', clean)
    tail = re.search(rf'[, ]+@?{name}$', clean)
    if not direct and not (head or tail):
        return None
    if head:
        clean = clean[head.end():]
    elif tail:
        clean = clean[:tail.start()]
    clean = re.sub(r'^(?:(?:can|could|would) you |puedes |podrias )?(?:(?:please|pls|por favor) )?', '', clean)
    clean = re.sub(r'[, ]+(?:please|pls|por favor)$', '', clean)
    return next((kind for kind, pattern in INTENTS.items() if re.fullmatch(pattern, clean)), None)


def refusal(social, peer, kind, now):
    """Use facts and opinions this character knows. A stop does not require sight, trust or HP."""
    s = social.sample or {}
    if not s.get('connected') or not 0 <= now - s['t'] <= 10:
        return 'unknown'
    if s.get('dead') or s.get('sitting') or s.get('hp', 0) < .6 * (s.get('hp_max') or 1):
        return 'unsafe'
    if (s.get('map') != social.own_field() or DANGER.intersection(s.get('ai') or ())
            or (social.life and (social.life.out or social.life.todo))
            or social.verify or social.give or social.offer or social.request or social.town or social.plan_apply):
        return 'busy'
    if peer not in social.present or peer not in (s.get('nearby') or {}):
        return 'unseen'
    if kind == 'heal':
        if not (s.get('skills') or {}).get('AL_HEAL') or s.get('sp', 0) <= .3 * (s.get('sp_max') or 1):
            return 'skill'
        hp = (s.get('party_hp') or {}).get(peer)
        if not social.in_party(peer) or not hp or not hp[1] or hp[0] <= 0:
            return 'ally'
        if hp[0] >= .9 * hp[1]:
            return 'healthy'
    bond = social.memories.bond(peer) if social.memories else 0
    if bond < -.15:
        return 'trust'
    if social.life and kind in ('follow', 'wait') and bond < .2:
        if social.life.ambition > social.life.social and .9 <= social.life.progress() < 1:
            return 'goal'
    return None


class Favors:
    """Per-character journal. Written before dispatch. An uncertain action is never replayed."""
    def __init__(self, path, owner, now, initiative=False):
        self.path, self.owner, self.initiative = Path(path), owner, initiative
        self.pending = self.reply = self.replacing = None
        self.last = {}
        self.data = {'owner': owner, 'history': [], 'active': None}
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding='utf-8'))
            if self.data['owner'] != owner:
                raise ValueError('favor journal owner mismatch')
        if self.active:
            self.finish('interrupted', now)  # no inference about what happened while offline

    @property
    def active(self):
        return self.data['active']

    def save(self):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding='utf-8')
        tmp.replace(self.path)

    def record(self, task, outcome, now):
        row = {k: task.get(k) for k in ('peer', 'channel', 'kind', 'started', 'map', 'party')}
        self.data['history'] = (self.data['history'] + [dict(row, outcome=outcome, t=now)])[-24:]
        self.save()

    def finish(self, reason, now):
        task, self.data['active'] = self.active, None
        self.reply = None
        self.replacing = None
        if task:
            self.record(task, reason, now)

    def say(self, task, text, now):
        self.reply = (task, text, now + 15)

    def hear(self, social, who, text, channel, t):
        same = self.active and self.active['peer'] == who and self.active['channel'] == channel
        queued = self.pending and self.pending['peer'] == who and self.pending['channel'] == channel
        kind = intent(text, social.me, channel == 'whisper' or bool(same or queued))
        if not kind:
            return False
        now = social.clock()
        if not 0 <= now - t <= 12:
            return True
        task = dict(peer=who, channel=channel, kind=kind, started=t, map=(social.sample or {}).get('map'),
                    party=(social.party or {}).get('party') if channel == 'party' else None)
        if kind == 'stop':
            if same or (channel == 'whisper' and self.active and self.active['peer'] == who):
                self.pending, self.reply = task, None
            elif queued or (channel == 'whisper' and self.pending and self.pending['peer'] == who):
                self.pending = None
                self.say(task, 'Okay, cancelled.', now)
            elif channel == 'whisper':
                self.say(task, REFUSAL['stopped'], now)
            return True
        if self.pending or now - self.last.get(who, float('-inf')) < 5:
            return True
        self.last = {p: at for p, at in self.last.items() if now - at < 30}
        self.last[who] = now
        if self.active and not same:
            self.say(task, REFUSAL['busy'], now)
        elif not self.active or kind != self.active['kind']:
            self.pending = task
        return True

    def note(self, e, now):
        kind, task = e.get('type'), self.active
        if kind in ('map', 'disconnected', 'died', 'in_game'):
            self.pending = self.reply = None
            if task:
                self.finish('interrupted', now)
        elif kind == 'party_state':
            for item in (self.pending, self.reply and self.reply[0], task):
                if item and item['channel'] == 'party' and (not e.get('joined') or item['party'] != e.get('party')
                                                          or item['peer'] not in e.get('members', ())):
                    if item is task:
                        self.finish('party_changed', now)
                    elif item is self.pending:
                        self.pending = None
                    else:
                        self.reply = None
        elif task and kind == 'favor' and task['id'] == e.get('ticket') and task['peer'] == e.get('peer'):
            if e.get('phase') == 'ended':
                why = e.get('reason', 'unknown')
                self.finish(why, now)
                if why == 'in_range':
                    self.say(task, "We're close now.", now)
                elif why == 'heal_observed':
                    self.say(task, 'I cast Heal on you.', now)
                elif why in ('stalled', 'lost'):
                    self.say(task, "I lost you. I'll go back to hunting.", now)
            elif e.get('phase') in ('started', 'paused', 'resumed', 'arrived'):
                task.update(phase=e['phase'], changed=e['t'])
                self.save()
                if e['phase'] == 'started':
                    self.say(task, ACCEPT[task['kind']], now)

    def result(self, task, ok, now):
        if task['kind'] == 'stop':
            if ok:
                self.say(task, 'Okay, stopping.', now)
        elif not ok and self.active and self.active['id'] == task['id']:
            self.data['active'], self.replacing = self.replacing, None
            self.record(task, 'rejected', now)
            self.say(task, REFUSAL['rejected'], now)
        elif ok and self.replacing:
            old, self.replacing = self.replacing, None
            self.record(old, 'replaced', now)

    def step(self, social, now):
        if self.active and now > self.active['until'] + 5:
            self.finish('unconfirmed', now)
        if self.pending:
            task, self.pending = self.pending, None
            peer, kind = task['peer'], task['kind']
            if kind == 'stop':
                if not self.active or peer != self.active['peer']:
                    return None
            else:
                reason = 'expired' if now - task['started'] > 15 else refusal(social, peer, kind, now)
                if reason:
                    self.record(task, reason, now)
                    self.say(task, REFUSAL[reason], now)
                    return None
            ticket = 'favor-' + secrets.token_hex(8)
            prior = self.active
            task.update(id=ticket, until=now + DURATION.get(kind, 5), phase='requested')
            if kind != 'stop':
                self.replacing, self.reply = prior, None
                self.data['active'] = task
                self.save()
            social.inflight = {'id': ticket, 'sent': now, 'peer': peer, 'kind': 'favor_control',
                               'channel': task['channel'], 'about': task}
            return {'id': ticket, 'action': 'favor', 'kind': kind, 'peer': peer, 'channel': task['channel'],
                    'map': task['map'], 'expires': now + 5, 'party': task['party'],
                    'previous': prior['id'] if prior else ''}
        if self.reply:
            task, text, expires = self.reply
            self.reply = None
            if task['channel'] == 'party' and (task['party'] != (social.party or {}).get('party')
                                                or not social.in_party(task['peer'])):
                return None
            if now <= expires and (task['channel'] != 'public' or task['peer'] in social.present):
                return social.people._say(task['peer'], text, task['channel'], now, 'person_favor')
        return None

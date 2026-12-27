"""Voluntary, short local favors for players. Chat never supplies a route, skill or target ID."""
import json
import re
import secrets
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

# The bridge checks these constraints again with live actors. Only the requester can replace a task.
DURATION = {'come': 45, 'follow': 180, 'wait': 60, 'heal': 12}
DANGER = {'attack', 'buyAuto', 'sellAuto', 'storageAuto', 'NPC', 'skill_use', 'deal'}
MEET = re.compile(r'(?:meet here tomorrow at|nos vemos aqui manana a las) ([01]?\d|2[0-3]):([0-5]\d)')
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
        self.check_after = 0
        self.last = {}
        self.data = {'owner': owner, 'history': [], 'active': None}
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding='utf-8'))
            if self.data['owner'] != owner:
                raise ValueError('favor journal owner mismatch')
            if not isinstance(self.data['history'], list) or any(not isinstance(row, dict)
                    or not {'peer', 'channel', 'outcome', 't'} <= row.keys()
                    or type(row['t']) not in (float, int) for row in self.data['history']):
                raise ValueError('invalid favor history')
            for key, stamp in (('meeting', 'due'), ('offer', 'until')):
                item = self.data.get(key)
                if item is not None and (not isinstance(item, dict) or not isinstance(item.get('peer'), str)
                                         or type(item.get(stamp)) not in (float, int)):
                    raise ValueError('invalid commitment')
            if self.data.get('meeting') and not isinstance(self.data['meeting'].get('map'), str):
                raise ValueError('missing meeting field')
            if self.active is not None and not isinstance(self.active, dict):
                raise ValueError('invalid favor')
            if type(self.data.get('last_offer', 0)) not in (float, int):
                raise ValueError('invalid invitation time')
        if self.active:
            self.finish('interrupted', now)  # no inference about what happened while offline
        self.started = now

    @property
    def active(self):
        return self.data['active']

    def save(self):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding='utf-8')
        tmp.replace(self.path)

    def record(self, task, outcome, now):
        row = {k: task.get(k) for k in ('peer', 'channel', 'kind', 'started', 'map', 'party')}
        if task['kind'] == 'meeting':
            row['due'] = task['due']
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

    def recollection(self, peer, channel, now, party=None):
        """Only the original addressee and channel can recall a favor."""
        for row in reversed(self.data['history']):
            if (row['peer'] != peer or row['channel'] != channel or now - row['t'] > 14 * 86400
                    or (channel == 'party' and row['party'] != party)):
                continue
            return {'in_range': 'We met up on the field.', 'heal_observed': 'I cast Heal on you.',
                    'cancelled': 'You asked me to stop, so I stopped.', 'stalled': 'I had trouble finding a way to you.',
                    'lost': 'I lost sight of you.', 'interrupted': 'We got interrupted.',
                    'met': 'We met up like we planned.', 'missed': 'I missed our meeting. Same time tomorrow?',
                    'waited': 'I waited for you for a while.', 'together': 'We were close while I followed you.',
                    'cancelled_meeting': 'We called off our meeting.',
                    'invited': 'I offered to follow you.'}.get(row['outcome'])
        return None

    def appointment(self, social, task, text, now):
        """Agree only in private about this known field. Never parse a user-supplied destination."""
        meeting = self.data.get('meeting')
        peer = task['peer']
        if text in ('cancel meeting', 'cancelar cita') and meeting and meeting['peer'] == peer:
            del self.data['meeting']
            self.record(meeting, 'cancelled_meeting', now)
            self.say(task, 'Okay, meeting cancelled.', now)
            return True
        match = MEET.fullmatch(text)
        retry = text in ('same time tomorrow', 'manana a la misma hora')
        if not match and not retry:
            return False
        sending = (social.inflight or {}).get('commitment') or {}
        if sending.get('kind') == 'meeting' or (self.reply and self.reply[0]['kind'] == 'meeting'):
            return True  # preserve the original reply until it is acknowledged or expires
        if (meeting or self.active or self.pending or refusal(social, peer, 'follow', now) or not social.memories
                or social.memories.bond(peer) < .1 or social.in_party()):
            self.say(task, "I can't make plans right now.", now)
            return True
        if retry:
            last = next((r for r in reversed(self.data['history']) if r['peer'] == peer
                         and r['channel'] == 'whisper' and r.get('kind') == 'meeting'), None)
            if (not last or last['outcome'] != 'missed' or last.get('map') != task['map']
                    or type(last.get('due')) not in (float, int) or not 0 <= now - last['due'] <= 14 * 86400):
                self.say(task, "I don't have a missed meeting here. What time tomorrow?", now)
                return True
            prior = datetime.fromtimestamp(last['due'])
            hour, minute = prior.hour, prior.minute
        else:
            hour, minute = int(match[1]), int(match[2])
        day = datetime.fromtimestamp(now) + timedelta(days=1)
        when = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if datetime.fromtimestamp(when.timestamp()) != when:
            self.say(task, "That time doesn't work for me.", now)
            return True
        task.update(kind='meeting', due=when.timestamp())
        self.say(task, f"I'll try to meet you in {task['map']} tomorrow at {when:%H:%M}.", now)
        return True

    def reserved(self, now):
        meeting = self.data.get('meeting')
        return bool(meeting and meeting['due'] - 600 <= now <= meeting['due'] + 600)

    def route_due(self, social, now):
        """Offer one local field choice, only while solo and available. Expiry never costs trust."""
        meeting = self.data.get('meeting')
        if (not meeting or meeting.get('attempted') or now < self.check_after
                or not meeting['due'] - 300 <= now <= meeting['due'] + 600):
            return None
        s = social.sample or {}
        if (social.in_party() or self.active or self.pending or social.inflight or social.verify or social.give
                or not s.get('connected') or not 0 <= now - s['t'] <= 10 or s.get('dead') or s.get('sitting')
                or s.get('hp', 0) < .6 * (s.get('hp_max') or 1) or DANGER.intersection(s.get('ai') or ())
                or (social.life and social.life.out) or s.get('map') == meeting['map']):
            return None
        self.check_after = now + 60  # limit revalidation of a temporarily unavailable field
        return meeting['map']

    def route_loaded(self, meeting, field, now):
        if meeting and meeting is self.data.get('meeting') and field == meeting['map']:
            meeting['attempted'] = now
            self.save()

    def message_result(self, task, ok, now):
        if not ok:
            return
        if task['kind'] == 'meeting' and not self.data.get('meeting'):
            self.data['meeting'] = task
            self.save()
        elif task['kind'] == 'invite':
            self.data['offer'] = dict(peer=task['peer'], until=now + 60)
            self.record(task, 'invited', now)

    def offer(self, social, now):
        if (not self.initiative or self.active or self.pending or self.reply or not social.memories
                or now - self.started < 60 or now - self.data.get('last_offer', -3600) < 1800
                or social.people.busy() or social.people.talking('public', now) or self.data.get('meeting')):
            return None
        candidates = [p for p, t in social.present.items() if social.people.is_person(p) and 15 <= now - t <= 90
                      and social.memories.bond(p) >= .2 and not refusal(social, p, 'follow', now)]
        if not candidates:
            return None
        peer = max(candidates, key=social.memories.bond)
        bots = {social.me} | (set(social.present) & social.peers)
        if social.people._order('offer|' + peer, bots)[0] != social.me:
            return None
        self.data['last_offer'] = now
        self.save()
        request = social.people._say(peer, 'Want me to follow you for a bit?', 'whisper', now, 'person_favor')
        social.inflight['commitment'] = dict(peer=peer, channel='whisper', kind='invite',
                                            started=now, map=social.sample['map'])
        return request

    def hear(self, social, who, text, channel, t):
        same = self.active and self.active['peer'] == who and self.active['channel'] == channel
        queued = self.pending and self.pending['peer'] == who and self.pending['channel'] == channel
        kind = intent(text, social.me, channel == 'whisper' or bool(same or queued))
        now = social.clock()
        if not 0 <= now - t <= 12:
            return bool(kind)
        task = dict(peer=who, channel=channel, kind=kind, started=t, map=(social.sample or {}).get('map'),
                    party=(social.party or {}).get('party') if channel == 'party' else None)
        if channel == 'whisper':
            clean = normalize(text)
            offer = self.data.get('offer')
            if offer and offer['peer'] == who:
                # Consent is a direct reply to the invitation, never a later unrelated "yes".
                del self.data['offer']
                self.save()
                if now <= offer['until'] and clean in ('yes', 'sure', 'si', 'no'):
                    if clean == 'no':
                        return True
                    task['kind'] = kind = 'follow'
            if self.appointment(social, task, clean, now):
                return True
            if clean in ('remember me', 'te acuerdas de mi'):
                self.say(task, self.recollection(who, channel, now) or "I don't recall a favor between us.", now)
                return True
        if not kind:
            return False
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
        meeting = self.data.get('meeting')
        if meeting and kind == 'sample' and e.get('connected') and not e.get('dead') and 0 <= now - e['t'] <= 10:
            met = (meeting['due'] - 300 <= e['t'] <= meeting['due'] + 600 and e.get('map') == meeting['map']
                   and meeting['peer'] in (e.get('nearby') or {}))
            if met or now > meeting['due'] + 600:
                del self.data['meeting']
                self.record(meeting, 'met' if met else 'missed', now)
        if kind in ('map', 'disconnected', 'died', 'in_game'):
            if self.data.pop('offer', None):
                self.save()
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
                if why == 'expired' and task['kind'] == 'follow' and task.get('arrived'):
                    why = 'together'
                elif why == 'expired' and task['kind'] == 'wait' and task.get('wait_started'):
                    why = 'waited'
                self.finish(why, now)
                if why == 'in_range':
                    self.say(task, "We're close now.", now)
                elif why == 'heal_observed':
                    self.say(task, 'I cast Heal on you.', now)
                elif why in ('stalled', 'lost'):
                    self.say(task, "I lost you. I'll go back to hunting.", now)
            elif e.get('phase') in ('started', 'paused', 'resumed', 'arrived'):
                task.update(phase=e['phase'], changed=e['t'])
                if e['phase'] == 'arrived':
                    task['arrived'] = True
                if task['kind'] == 'wait' and e['phase'] == 'started':
                    task['wait_started'] = True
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
                request = social.people._say(task['peer'], text, task['channel'], now, 'person_favor')
                if task['kind'] == 'meeting':
                    social.inflight['commitment'] = task
                return request
        return None

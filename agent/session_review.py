"""Post-session evidence only. Never feed another character's observations back to a controller."""
from bisect import bisect_right
from collections import Counter
import re

MAX_GAP_S = 12  # samples normally arrive every 5 s
STILL_S = 90
NEAR = 14
BREAKS = {'map', 'in_game', 'disconnected', 'died'}
BUSY = {'buyAuto', 'sellAuto', 'storageAuto', 'NPC', 'deal', 'sitAuto'}
GREETING = re.compile(r'^(?:hi|hey|hello|hola)[,\s]+[\w -]{1,24}[!.?]*$', re.I)


def _position(e):
    if e.get('type') != 'sample' or not e.get('connected') or e.get('dead') or not e.get('map'):
        return None
    x, y = e.get('origin_x', e.get('x')), e.get('origin_y', e.get('y'))
    return (e['map'], x, y) if x is not None and y is not None else None


def _distance(a, b):
    return max(abs(a[1] - b[1]), abs(a[2] - b[2]))


def _timeline(events):
    rows = [(e['t'], _position(e)) for e in events if e['type'] == 'sample' or e['type'] in BREAKS]
    return [t for t, _ in rows], [p for _, p in rows]


def _at(timeline, now):
    if timeline:
        times, positions = timeline
        i = bisect_right(times, now) - 1
        if i >= 0 and now - times[i] <= MAX_GAP_S:
            return positions[i]
    return None


def review_session(events, timelines=None, hunt_field=None):
    """Flag long unexplained stops, excluding known rest, conversation and service windows.

    Old observers only reported destinations. Their stationary spans are candidates for
    inspection. A retry, a release and a return to range are separate observations.
    """
    timelines = timelines or {}
    spans, signals, sources, phrases = [], Counter(), Counter(), Counter()
    target, last, start, previous, span = '', None, None, None, None
    sighting = None
    explained_until, resting = 0, False
    greetings = sent = near = far = unknown = 0
    separated = False
    fields = {e['map'] for e in events if e.get('map') and e.get('target') and e['type'] in ('follow', 'follow_status')}
    fields.update(e['lockMap'] for e in events if e['type'] == 'reloaded' and e.get('ok') and e.get('lockMap'))
    if hunt_field:
        fields.add(hunt_field)
    current_map = None
    for e in events:
        kind, now = e['type'], e['t']
        if kind in BREAKS:
            target, resting, previous, last, explained_until = '', False, None, None, 0
            sighting, current_map = None, None
        elif kind == 'life':
            resting = e.get('phase') == 'arrived'
            previous = None
        elif kind in ('follow', 'follow_status'):
            if target != (e.get('target') or ''):
                sighting = None
            target = e.get('target') or ''
            if kind == 'follow_status':
                sighting = e
                if (e.get('source') in ('visible', 'party') and e.get('distance') is not None
                        and e['distance'] > NEAR):
                    separated = True
                signals[e.get('reason', 'unknown')] += 1
                sources[e.get('source', 'unknown')] += 1
        elif kind in ('kill', 'skill', 'hurt', 'npc_talk'):
            previous = None
            if kind == 'kill' and current_map:
                fields.add(current_map)
        elif kind == 'act_done' and e.get('action') == 'say':
            explained_until = now + 15
            previous = None
            if e.get('channel') in ('public', 'party'):
                text = ' '.join((e.get('text') or '').casefold().split())
                if text:
                    sent += 1
                    greetings += int(bool(GREETING.fullmatch(text)))
                    phrases[e['channel'], text] += 1
        elif kind == 'sample':
            pos = _position(e)
            current_map = e.get('map')
            ai = set(e.get('ai') or ())
            following = bool(target or 'follow' in ai)
            if (not pos or resting or e.get('sitting') or ai & BUSY or now < explained_until
                    or not (following or pos[0] in fields)):
                previous = None
                continue
            guide = _at(timelines.get(target.casefold()), now) if target else None
            distance = _distance(pos, guide) if guide and guide[0] == pos[0] else None
            if (sighting and sighting.get('map') == pos[0] and 0 <= now - sighting['t'] <= MAX_GAP_S
                    and (sighting.get('source') == 'visible' or
                         (distance is None and sighting.get('source') == 'party'
                          and now - sighting['t'] + (sighting.get('age_s') or 0) < 15))):
                distance = sighting.get('distance')
            if following:
                if distance is None:
                    unknown += 1
                elif distance <= NEAR:
                    near += 1
                else:
                    far += 1
            if following and distance is not None and distance <= NEAR:
                previous = None  # waiting beside a stationary guide is expected
                continue
            # Giving up or choosing another guide does not break a stationary span.
            if previous != pos or last is None or not 0 <= now - last <= MAX_GAP_S:
                start, span = now, None
                first_target, was_following = target, following
            previous, last = pos, now
            if now - start > STILL_S:
                if span is None:
                    span = {'start': start, 'map': pos[0], 'target': first_target or None, 'following': was_following,
                            'position_source': 'origin' if 'origin_x' in e else 'legacy_destination'}
                    spans.append(span)
                span.update(end=now, seconds=round(now - start, 1))
    repeated = sum(count - 1 for count in phrases.values())
    alerts = []
    if spans:
        alerts.append('stationary_over_90s')
    if separated or far:
        alerts.append('separation_observed')
    if repeated:
        alerts.append('repeated_lines')
    return {'alerts': alerts, 'stationary': spans, 'follow_signals': dict(signals), 'position_sources': dict(sources),
            'follow_samples': {'near': near, 'far': far, 'unknown': unknown,
                               'near_share': round(near / (near + far), 3) if near + far else None},
            'separation': 'observed' if separated or far else 'inconclusive',
            'speech': {'public_and_party': sent, 'greetings': greetings, 'exact_repeats': repeated,
                       'repeated_greetings': sum(n - 1 for (_, line), n in phrases.items() if GREETING.fullmatch(line))}}


def review_fleet(by_bot, names):
    """Compare each follower only with its own guide at the time, using no future samples."""
    timelines = {names.get(bot, bot).casefold(): _timeline(ev) for bot, ev in by_bot.items()}
    return {bot: review_session(events, timelines) for bot, events in by_bot.items()}

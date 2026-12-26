# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
"""Conservative evidence-based rhythm candidates and source-rest matching."""
from fractions import Fraction

def duration_options(event, length):
    yield event['duration'], length, 0
    flags=event.get('_flags', [])
    source=event.get('_source_duration', [])
    if not flags or len(set(flags))!=1 or flags[0] not in (1,2,3):
        return
    f=flags[0]
    if not source or any(d not in ('1/4','1/8','1/16','1/32') for d in source):
        return
    name={1:'eighth',2:'16th',3:'32nd'}[f]
    candidate=Fraction(1,2**f)
    if candidate!=length:
        yield name,candidate,4

def attach_source_rests(voices, aligned, staffs, number, index, candidates, durations, xs):
    """Match only exact-duration gaps bracketed by source notes in one voice.

    Never assign ambiguous voice or onset; preserve event indices and lyrics.
    """
    lengths={name:length for name,length in durations.values()}
    matches=[]
    for rid,r in candidates:
        if r.get('staff') not in staffs or r.get('measure')!=number: continue
        d=durations.get(r.get('effective_duration') or r.get('duration'))
        if not d: continue
        options=[]
        for v in range(staffs.index(r['staff'])*2,staffs.index(r['staff'])*2+2):
            anchors=[(Fraction(t,8),Fraction(t,8)+length,e) for t,w,e,ids,length in aligned if w==v]
            if not anchors: continue
            t=Fraction(0)
            for k,e in enumerate(voices[v]):
                length=lengths[e['duration']]
                if e['type']=='rest' and length==d[1]:
                    options.append((v,k,t))
                t+=length
        # A unique duration gap is not enough: require geometry via source x.
        valid=[]
        for v,k,t in options:
            before=[xs[tuple(ids)] for tick,w,e,ids,length in aligned if w==v and Fraction(tick,8)+length<=t]
            after=[xs[tuple(ids)] for tick,w,e,ids,length in aligned if w==v and Fraction(tick,8)>=t+d[1]]
            if (before or after) and (not before or max(before)<r['x']) and (not after or min(after)>r['x']): valid.append((v,k,t))
        if len(valid)==1:
            v,k,t=valid[0];matches.append({'id':rid,'measure':index,'voice':v,'event':k,'onset':str(t),'review_required':True})
    return [a for a in matches if sum((b['voice'],b['event'])==(a['voice'],a['event']) for b in matches)==1]

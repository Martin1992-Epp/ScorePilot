# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
"""Conservative full-page draft. Recognition is not musical verification."""
import argparse
import json
from collections import defaultdict, Counter
from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree as ET
from automatic_score_adapter import DURATIONS, voice_index
from reviewed_score_adapter import parse_pitch, make_rests
from musicxml_export import export_musicxml
from measure_rhythm import attach_source_rests, duration_options

DURATIONS = {**DURATIONS, '1/2.': DURATIONS['3/4'], '1/4.': DURATIONS['3/8'], '1/8.': DURATIONS['3/16'], '1/16.': DURATIONS['3/32']}

def identity(n):
    return tuple(n[k] for k in ('staff','x','y','pitch'))

def align_events(events, rest_context=None):
    """Bounded search on a common 32nd-note grid; retain source durations."""
    for _, voice, length, _, _ in events:
        if type(voice) is not int or not 0 <= voice < 4:
            raise ValueError("Invalid voice index")
        if length <= 0 or length * 8 != int(length * 8):
            raise ValueError("Invalid rhythmic grid duration")
    clusters=[]
    for item in sorted(events,key=lambda e:e[0]):
        if clusters and item[0]-clusters[-1][0][0]<=14:
            clusters[-1].append(item)
        else: clusters.append([item])
    # State: previous onset, end of each voice. Cost prioritizes retained heads.
    states={(-1,(0,0,0,0)):(0,0,[])}
    for cluster in clusters:
        nxt={}
        for (prev,ends),(lost,cost,path) in states.items():
            for tick in range(prev+1,32):
                partial=[(list(ends),[],0,cost)]
                for x,v,length,event,ids in cluster:
                    expanded=[]
                    for available,accepted,dropped,penalty in partial:
                        expanded.append((available,accepted,dropped+len(ids),penalty))
                        for name,new_length,change_cost in duration_options(event,length):
                            end=tick+int(new_length*8)
                            if tick<available[v] or end>32: continue
                            updated=list(available);updated[v]=end
                            out={k:val for k,val in event.items() if not k.startswith('_')}
                            out['duration']=name
                            expanded.append((updated,accepted+[(tick,v,out,ids,new_length)],dropped,penalty+tick-available[v]+change_cost))
                    partial=sorted(expanded,key=lambda p:(p[2],p[3]))[:32]
                for available,accepted,dropped,penalty in partial:
                    if not accepted: continue
                    key=(tick,tuple(available));value=(lost+dropped,penalty,path+accepted)
                    if key not in nxt or value[:2]<nxt[key][:2]: nxt[key]=value
            key=(prev,ends);value=(lost+sum(len(e[4]) for e in cluster),cost,path)
            if key not in nxt or value[:2]<nxt[key][:2]: nxt[key]=value
        states=dict(sorted(nxt.items(),key=lambda kv:kv[1][:2])[:256])
    def rank(state):
        lost,cost,path=state
        if rest_context is None: return lost,cost
        staffs,number,index,candidates=rest_context
        voices=[[],[],[],[]]; cursors=[Fraction(0)]*4
        for tick,v,event,ids,length in path:
            onset=Fraction(tick,8)
            voices[v].extend(make_rests(onset-cursors[v]))
            voices[v].append(event);cursors[v]=onset+length
        for v in range(4): voices[v].extend(make_rests(4-cursors[v]))
        matched=attach_source_rests(voices,path,staffs,number,index,candidates,DURATIONS,{tuple(ids):x for x,v,length,event,ids in events})
        return lost,cost-2*len(matched)
    return min(states.values(),key=rank)[2]


def build(snapshot, review, reference, confirmed=None, *, rhythm=True):
    if list(snapshot['time_signature']) != [4,4]:
        raise ValueError('Only 4/4 supported in this draft')
    score = {**reference, 'title':reference.get('title') or 'ScorePilot export', 'measures':[]}
    notes = snapshot['structured_notes']
    approved = [n for n in (confirmed or {}).get('notes', []) if n.get('review_required') is False]
    protected = {identity(n): n for n in approved}
    if len(protected) != len(approved): raise ValueError('Duplicate confirmed notes')
    reviewed_lyrics = {l['candidate_id']: l for l in (confirmed or {}).get('lyrics', []) if l.get('review_required') is False}
    review = {**review, 'lyrics': [reviewed_lyrics.get(l['candidate_id'], l) for l in review['lyrics']]}
    by_id = {i: n for i,n in enumerate(notes,1)}
    lookup = defaultdict(list)
    for i,n in by_id.items(): lookup[identity(n)].append(i)
    old = {n['source_note_id']:n for n in review['notes']}
    positions = {}
    meta = {}
    mapping = []
    omitted = {}
    rest_assignments = []
    rest_candidates = list(enumerate(snapshot['structured_rests'], 1))
    duration_changes = []
    for system in sorted({m['system'] for m in snapshot['measures']}):
        measures = [m for m in snapshot['measures'] if m['system']==system]
        staffs = sorted({m['staff'] for m in measures})
        for number in sorted({m['number'] for m in measures}):
            ms = [m for m in measures if m['number']==number]
            span = max(m.get('measure_span',1) for m in ms)
            for offset in range(span):
                index = len(score['measures'])+1
                mapping.append({'number':index,'source_number':number+offset,'system':system,'solo':len(staffs)==1,'span':span if offset==0 else 0})
                voices = [[],[],[],[]]
                groups = defaultdict(list)
                for i,n in by_id.items():
                    if n['staff'] not in staffs or n.get('measure')!=number or offset: continue
                    if n.get('suppressed_duplicate') is True:
                        if identity(n) in protected:
                            raise ValueError('Suppression conflicts with confirmed note')
                        target_id = n.get('duplicate_of')
                        target = by_id.get(target_id)
                        if (
                            target is None
                            or target_id == i
                            or target.get('suppressed_duplicate')
                            or identity(target) != identity(n)
                            or target.get('measure') != n.get('measure')
                            or target.get('voice') != n.get('original_voice')
                        ):
                            raise ValueError('Invalid duplicate resolution')
                        omitted[i] = 'suppressed competing detection'
                        continue
                    v=voice_index(n,staffs)
                    duration=DURATIONS.get(protected[identity(n)]['duration'] if identity(n) in protected else n.get('effective_duration') or n.get('duration'))
                    if v is None or duration is None or span>1:
                        omitted[i]='unknown voice/duration or multirest conflict';continue
                    groups[v].append((i,n,duration))
                events=[]
                for v in range(4):
                    clusters=[]
                    for item in sorted(groups[v],key=lambda t:(t[1]['x'],t[1]['y'])):
                        stem = item[1].get('stem_id')
                        shared = [c for c in clusters if stem and c[0][1].get('stem_id') == stem]
                        if shared:
                            shared[0].append(item)
                        elif clusters and item[1]['x']-clusters[-1][0][1]['x']<=14:
                            clusters[-1].append(item)
                        else: clusters.append([item])
                    for cluster in clusters:
                        i,n,(name,length)=cluster[0]
                        ids=[t[0] for t in cluster]
                        try: pitches=[parse_pitch(t[1]['pitch']) for t in cluster]
                        except ValueError:
                            omitted.update({j:'invalid pitch' for j in ids});continue
                        if len(cluster)>1 and (not n.get('stem_id') or any(t[1].get('stem_id')!=n['stem_id'] or t[2]!=(name,length) for t in cluster) or len({tuple(sorted(p.items())) for p in pitches})!=len(pitches)):
                            omitted.update({j:'ambiguous simultaneous notes' for j in ids});continue
                        event={'type':'note','duration':name,'pitch':pitches[0]}
                        if rhythm and not any(identity(t[1]) in protected for t in cluster):
                            event['_flags'] = [t[1].get('flags') for t in cluster]
                            event['_source_duration'] = [t[1].get('duration') for t in cluster]
                        if len(pitches)>1: event['chord_pitches']=pitches[1:]
                        # Opposite-side chord heads share the physical stem axis.
                        x = n['x']
                        if len(cluster)>1:
                            x = n['stem_id'][0] + n['stem_id'][2]/2
                        events.append((x,v,length,event,ids))
                aligned=align_events(events, (staffs,number,index,rest_candidates) if rhythm and not offset and span==1 and not any(identity(by_id[j]) in protected for _,_,_,_,ids in events for j in ids) and any(r.get("staff") in staffs and r.get("measure")==number for _,r in rest_candidates) else None)
                cursors=[Fraction(0)]*4
                for tick,v,event,ids,length in aligned:
                    onset=Fraction(tick,8)
                    voices[v].extend(make_rests(onset-cursors[v]))
                    pos=(index,v,len(voices[v]))
                    meta[pos]=ids
                    for j in ids: positions[j]=pos
                    voices[v].append(event)
                    cursors[v]=onset+length
                for _,_,_,_,ids in events:
                    for j in ids:
                        if j not in positions: omitted[j]='no feasible shared onset'
                for v in range(4):
                    voices[v].extend(make_rests(4-cursors[v]))
                if rhythm and not offset and span==1:
                    rest_assignments.extend(attach_source_rests(voices, aligned, staffs, number, index, rest_candidates, DURATIONS, {tuple(ids):x for x,v,length,event,ids in events}))
                for tick,v,event,ids,length in aligned:
                    for j in ids:
                        original=DURATIONS.get(by_id[j].get('effective_duration') or by_id[j].get('duration'))
                        if original and original[0]!=event['duration'] and identity(by_id[j]) not in protected:
                            duration_changes.append({'id':j,'before':original[0],'after':event['duration']})
                score['measures'].append({'number':index,'voice_staves':[1,1,2,2],'voices':voices})
    for i in by_id:
        if i not in positions: omitted.setdefault(i,'outside recognized measures')
    assert not set(omitted)&set(positions)
    lyrics={}; missing=[]
    onsets = {}
    lengths = {name: length for name,length in DURATIONS.values()}
    for m in score['measures']:
        for v, events in enumerate(m['voices']):
            t = Fraction(0)
            for k,e in enumerate(events):
                onsets[(m['number'],v,k)] = t
                t += lengths[e['duration']]
    for n in approved:
        matches = lookup[identity(n)]
        if len(matches)!=1 or matches[0] not in positions: raise ValueError('Confirmed note lost')
        pos=positions[matches[0]]
        e=score['measures'][pos[0]-1]['voices'][pos[1]][pos[2]]
        if e['duration'] != DURATIONS[n['duration']][0]: raise ValueError('Confirmed duration changed')
    for l in sorted(review['lyrics'], key=lambda l: l.get('review_required') is not False):
        ids=[l['selected_note_id']] if l.get('review_required') is False else l.get('candidate_note_ids',[])
        candidates=set()
        for oid in ids:
            if oid in old:
                matches=lookup[identity(old[oid])]
                if len(matches)==1 and matches[0] in positions: candidates.add(positions[matches[0]])
        # Shared lyrics belong to one staff and one musical onset, not one head.
        if candidates and len({(p[0],p[1]//2,onsets[p]) for p in candidates})==1:
            pos=min(candidates,key=lambda p:p[1])
            if pos not in lyrics:
                lyrics[pos]=l;continue
        if l.get('review_required') is False: raise ValueError('Confirmed lyric lost')
        missing.append(l.get('candidate_id'))
    # Keep lyric data in the editable score as well as the XML export.
    for pos,l in lyrics.items():
        approved_lyric=l.get('review_required') is False
        syll=l.get('reviewed_syllabic') if approved_lyric else l.get('syllabic_candidate')
        score['measures'][pos[0]-1]['voices'][pos[1]][pos[2]]['lyrics']=[{
            'text':l['reviewed_text'] if approved_lyric else l['text'],
            'number':l['reviewed_verse'] if approved_lyric else 1,
            'syllabic':syll if syll in ('single','begin','middle','end') else 'single',
            'review_required':not approved_lyric}]
    import copy
    export_score=copy.deepcopy(score)
    for m in export_score['measures']:
        for voice in m['voices']:
            for e in voice:
                if any(l['review_required'] for l in e.get('lyrics',[])): e.pop('lyrics')
    root=ET.fromstring(export_musicxml(export_score))
    work=ET.Element('work');ET.SubElement(work,'work-title').text=score['title'];root.insert(0,work)
    root.find('part-list/score-part/part-name').text='Chor'
    previous=None
    for m,info in zip(root.findall('part/measure'),mapping):
        index=info['number'];system=info['system']
        if system!=previous:
            if previous is not None: m.insert(0,ET.Element('print',{'new-system':'yes'}))
            if previous is None or system==4:
                attr=m.find('attributes')
                if attr is None: attr=ET.Element('attributes');m.insert(1,attr)
                ET.SubElement(attr,'staff-details',{'number':'2','print-object':'no' if info['solo'] else 'yes'})
            previous=system
        if info['span']>1:
            attr=m.find('attributes')
            if attr is None: attr=ET.Element('attributes');m.insert(0,attr)
            ET.SubElement(ET.SubElement(attr,'measure-style'),'multiple-rest').text=str(info['span'])
        counts=Counter()
        for n in m.findall('note'):
            v=int(n.findtext('voice'))-1
            chord=n.find('chord') is not None
            if not chord: counts[v]+=1
            pos=(index,v,counts[v]-1)
            if n.find('rest') is not None:
                n.set('color','#B45309' if any((a['measure'],a['voice'],a['event'])==pos for a in rest_assignments) else '#D97706')
                if info['solo'] and v>=2: n.set('print-object','no')
            else:
                if not all(identity(by_id[j]) in protected for j in meta.get(pos, [])): n.set('color','#CC2222')
            if not chord and pos in lyrics:
                l=lyrics[pos]
                el=n.find('lyric')
                if el is None:
                    el=ET.SubElement(n,'lyric',{'number':'1'})
                    syll=l.get('syllabic_candidate')
                    ET.SubElement(el,'syllabic').text=syll if syll in ('single','begin','middle','end') else 'single'
                    ET.SubElement(el,'text').text=l['text']
                el.set('color','#000000' if l.get('review_required') is False else '#CC2222')
    report={'status':'UNVERIFIED_DRAFT','source_notes':len(notes),'exported_notes':len(positions),'omitted_notes':[{ 'id':i,'reason':reason,'note':by_id[i]} for i,reason in sorted(omitted.items())],'chords':sum(len(ids)>1 for ids in meta.values()),'confirmed_notes_preserved':len(approved),'confirmed_lyrics_preserved':sum(l.get('review_required') is False for l in lyrics.values()),'lyrics_exported':len(lyrics),'lyrics_omitted':missing,'source_rest_assignments':rest_assignments,'duration_changes':duration_changes,'source_rests_not_assigned':[r for i,r in rest_candidates if i not in {a['id'] for a in rest_assignments}],'measure_mapping':mapping,'limitations':['Shared onset grid with bounded search; flag-supported duration alternatives; musical onsets not verified','Unconfirmed notes and lyrics provisional','Source rest assignments provisional; unmatched gaps are placeholders','Recognized measure numbering not printed numbering']}
    return score, ET.tostring(root,encoding='unicode'),report

def main():
    p=argparse.ArgumentParser();p.add_argument('snapshot',type=Path);p.add_argument('review',type=Path);p.add_argument('reference',type=Path);p.add_argument('output',type=Path);p.add_argument('--confirmed',type=Path);a=p.parse_args()
    score,xml,report=build(*(json.loads(x.read_text()) for x in (a.snapshot,a.review,a.reference)), confirmed=json.loads(a.confirmed.read_text()) if a.confirmed else None)
    a.output.mkdir(parents=True,exist_ok=True)
    (a.output/'score.json').write_text(json.dumps(score,ensure_ascii=False,indent=2));(a.output/'page.musicxml').write_text(xml);(a.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print({k:report[k] for k in ('source_notes','exported_notes','chords','lyrics_exported')});print('Measures:',len(score['measures']),'Omitted:',len(report['omitted_notes']))
if __name__=='__main__': main()

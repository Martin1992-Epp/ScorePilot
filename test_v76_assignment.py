# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Martin Epp
from fractions import Fraction
import pytest
from automatic_score_adapter import voice_index
from page_score_adapter import align_events, build

@pytest.mark.parametrize('stem', ['up', 1, [], [1,'up']])
def test_invalid_stem(stem):
    assert voice_index({'staff':1,'stem_id':stem},[1,2]) is None

def test_third_staff_not_a_four_voice_index():
    assert voice_index({'staff':3,'stem_id':[1,2,3,4,'up']},[1,2,3]) is None

@pytest.mark.parametrize('voice',[-1,4,True,0.5])
def test_invalid_alignment_index(voice):
    with pytest.raises(ValueError):
        align_events([(100,voice,Fraction(1),{'duration':'quarter'},[1])])

def test_offset_heads_share_stem():
    ref={'time_signature':{'beats':4,'beat_type':4},'staves':2,'key_fifths':0,'clefs':[{'sign':'G','line':2},{'sign':'F','line':4}]}
    notes=[dict(staff=1,x=x,y=y,pitch=p,measure=1,duration='1/2',stem_id=[110,50,4,70,'up']) for x,y,p in [(100,100,'C4'),(124,110,'D4')]]
    snap={'time_signature':[4,4],'structured_notes':notes,'structured_rests':[],'measures':[dict(system=1,staff=1,number=1)]}
    score,xml,report=build(snap,{'notes':[],'lyrics':[]},ref)
    assert report['exported_notes']==2 and report['chords']==1

"""R5.2 coordinate, review and pairing controls. No network or printer access."""
import json
from copy import deepcopy
from collections import Counter
from PIL import Image
import pytest
from barcode_label_automation import (ai_vision as vision, ai_geometry as geo,
    ai_connection as link, ai_import as imp, ai_gemini as api, ai_review as review,
    ai_compare as pairing, label_designer_app as host)
from barcode_label_automation.template_output import validate_rows
from scripts.make_ai_demo import sample

LABEL={'width_mm':100,'height_mm':100}

def doc(unit='mm'):
    data=sample()[1]
    data.update(label=LABEL.copy(),version=1,coordinate_unit=unit)
    if unit=='px':
        data.update(image_width_px=1600,image_height_px=1600)
    for e in data['elements']:
        for k in geo.XYWH:
            e[k]*={'mm':1,'normalized_1000':10,'px':16}[unit]
    return data


def codes(items):
    return [e for e in items if e['type'] in ('barcode','qr')]


@pytest.mark.parametrize('unit',geo.UNITS)
def test_identical_sources_in_3_units_and_no_private_data(unit,monkeypatch):
    data=doc(unit)
    image=link.test_sheet()
    monkeypatch.setattr(api,'call_gemini',lambda *a,**kw:deepcopy(data))
    session=link.Session("test-only-value")
    result=link.probe(session,approved=True)
    actual=imp.analyze(image,LABEL,connection=session,allow_cloud=True)
    assert result['paired']==7 and result['matched']==6 and result['pending']==0
    assert result['geometry']==actual.geometry
    assert result['geometry']['reasons']=={'matched':6,'corrected':1}
    assert result['detected']==7 and result['verified']==7
    assert result['geometry']['coordinate_unit']==unit
    first=actual.geometry['claims'][0]
    assert first['mm'][:2]==[32,9] and first['paired_with']==1
    text=geo.report(actual.geometry)+json.dumps(result)
    assert all(s not in text for s in ['test-only-value','P-0072','R4-100','4006381333931','raw_hex'])
    assert not any(e.get('review_confirmed') for e in actual.elements)
    assert len({e['group_id'] for e in codes(actual.elements)})==7


@pytest.mark.parametrize('unit,extra',[
    ('normalized_1000',{}),('px',{'image_width_px':1200,'image_height_px':400})])
def test_rectangular_scaling_per_axis(unit,extra):
    x,y,w,h=(100,250,400,100) if unit!='px' else (120,100,480,40)
    response=dict(coordinate_unit=unit,elements=[dict(type='text',x=x,y=y,width=w,height=h,text='t')],**extra)
    items,_=imp.parse_draft(response,90,40,image_size=(1200,400))
    assert geo.coords(items[0])==[9,10,36,4]


def test_pixel_reference_uses_sent_thumbnail():
    image=Image.new('RGB',(4000,1700),'white')
    assert api.sent_size(image)==(3200,1360)
    response=dict(coordinate_unit='px',image_width_px=3200,image_height_px=1360,
        elements=[dict(type='text',text='t',x=1600,y=680,width=320,height=136)])
    item=imp.analyze(image,{'width_mm':80,'height_mm':40},mock_response=response).elements[0]
    assert geo.coords(item)==[40,20,8,4]


@pytest.mark.parametrize('changes',[
    {'coordinate_unit':'normalized'}, {'coordinate_unit':None},
    {'coordinate_unit':'px'}, {'coordinate_unit':'px','image_width_px':999,'image_height_px':1600},
    {'unit':'cm'}, {'bbox_format':'yxyx'}, {'coordinate_system':'unknown'}])
def test_invalid_frames_do_not_guess(changes):
    data=doc()
    data.update(changes)
    with pytest.raises(geo.CoordinateError):
        imp.parse_draft(data,100,100,image_size=(1600,1600))


def test_missing_legacy_unit_not_guessed_as_normalized(monkeypatch):
    data=doc('normalized_1000')
    data.pop('coordinate_unit')
    monkeypatch.setattr(api,'call_gemini',lambda *a,**kw:data)
    with pytest.raises(api.GeminiUnavailable,match='좌표'):
        link.probe(link.Session('fake-key'),approved=True)
    result=imp.analyze(link.test_sheet(),LABEL,connection=link.Session('fake-key'),
                       allow_cloud=True,local_ocr=lambda *_:[])
    assert result.source=='로컬 OCR' and len(result.elements)==7
    assert result.geometry['claims']==[]
    assert '좌표' in result.notices[0]


def test_mixed_units_and_nan_are_rejected():
    for invalid in [{'x':float('nan')},{'width':-2},{'coordinate_unit':'px'},{'x':200}]:
        data=doc()
        codes(data['elements'])[0].update(invalid)
        with pytest.raises(ValueError):imp.parse_draft(data,100,100)


@pytest.mark.parametrize('case,expect',[
    ('off','disjoint'),('edge','clipped'),('sliver','weak_overlap'),
    ('small','ratio'),('many','multiple_reads'),('duplicate','competing_claims')])
def test_diagnostics_explain_a_rejection(case,expect):
    box=dict(type="barcode",text="x",barcode_type='code128',x=32,y=9,width=57,height=7)
    changes=dict(off=dict(x=1,width=5),edge=dict(x=-1,width=93),sliver=dict(x=16,width=18),
                 small=dict(width=6),many=dict(height=23),duplicate={})
    box.update(changes[case])
    items=[box,dict(box)] if case=='duplicate' else [box]
    result=imp.analyze(link.test_sheet(),LABEL,mock_response={'elements':items})
    assert result.geometry['claims'][0]['reason']==expect
    assert all(r['reason']==expect for r in result.geometry['claims'])
    assert not any(c.get('ai_code_status') in ('matched','corrected') for c in result.elements)
    assert geo.REASONS[expect] in geo.report(result.geometry)


def test_no_read_diagnostic():
    info={}
    vision.reconcile(Image.new('L',(200,200),255),[dict(type='barcode',x=2,y=5,width=4,height=6)],50,50,trace=info)
    assert info['reasons']=={'no_reads':1}


def unmatched():
    data=doc()
    for i,bar in enumerate(codes(data['elements'])):
        bar.update(x=3,y=10+12*i,width=11,height=5,text='000123')
    draft=imp.analyze(link.test_sheet(),LABEL,mock_response=data)
    assert draft.geometry['reasons']=={'disjoint':7}
    return [host._normalize_element(e) for e in draft.elements]


def test_manual_pairs_keep_seven_readings_and_separate_review(tmp_path):
    before=unmatched()
    pairs,local=pairing.pending(before)
    assert len(pairs)==len(local)==7
    actual=deepcopy(before)
    for a,b in zip(pairs,local):
        actual=pairing.attach(actual,a['id'],b['id'])
    assert len(codes(before))==14 and len(codes(actual))==7
    assert pairing.pending(actual)==([],[])
    assert Counter(c['text'] for c in codes(actual))==Counter(c['text'] for c in local)
    assert len({c['group_id'] for c in codes(actual)})==7
    final=host.normalize_template(dict(label=LABEL,elements=actual))
    assert validate_rows(final,[{}],tmp_path,dpi=203)
    for b in local:
        e=next(c for c in final['elements'] if c['id']==b['id'])
        assert (geo.coords(e),e['text'],e['barcode_type'])==(geo.coords(b),b['text'],b['barcode_type'])
        assert e['ai_code_status']=='manual' and review.state_label(e)=='개별 확인'
        assert not review.confirmed(e)
        with pytest.raises(ValueError):review.check_confirmation(e,e['text'],individual=False)
        review.check_confirmation(e,e['text'],individual=True)
    with pytest.raises(ValueError):pairing.attach(actual,pairs[0]['id'],local[0]['id'])


def test_manual_pairing_rejects_tampering_or_reuse_and_flags_conflicts():
    before=unmatched()
    claims,local=pairing.pending(before)
    linked=pairing.attach(before,claims[0]['id'],local[1]['id'])
    assert any(e.get('ai_hri_conflict') and e.get('group_id')==claims[0]['group_id'] for e in linked)
    with pytest.raises(ValueError):pairing.attach(linked,claims[1]['id'],local[1]['id'])
    with pytest.raises(ValueError):pairing.attach(linked,claims[0]['id'],local[0]['id'])
    local[0]['text']='changed'
    with pytest.raises(ValueError):pairing.attach(before,claims[0]['id'],local[0]['id'])


def test_schema_explicit_coordinates():
    s=api.build_response_schema()
    assert 'coordinate_unit' in s['required']
    assert set(s['properties']['coordinate_unit']['enum'])==set(geo.UNITS)
    assert set(s['properties'])==set(s['propertyOrdering'])
    assert 'normalized_1000' in api.build_prompt(100,100)


def test_practice_no_network_and_no_approval(monkeypatch):
    monkeypatch.setattr(api,'call_gemini',lambda *a,**k:pytest.fail('external call'))
    _,_,d=pairing.practice_data()
    (a,),(b,)=pairing.pending(d.elements)
    assert len(codes(d.elements))==8
    after=pairing.attach(d.elements,a['id'],b['id'])
    assert len(codes(after))==7 and not any(e.get('review_confirmed') for e in after)
    assert pairing.pending(after)==([],[])

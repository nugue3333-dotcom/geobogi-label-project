"""A rule ends at the same grid coordinate as the physical paper edge."""
import pytest
from barcode_label_automation.label_designer_app import LabelDesignerApp
from barcode_label_automation.templates import mm_to_dots


@pytest.mark.parametrize('dpi', [203, 300, 600])
@pytest.mark.parametrize('axis,origin,length,page', [('x',209,1,210.007),('y',76,29,105.004)])
def test_rule_ends_inside_page(dpi,axis,origin,length,page):
    app = LabelDesignerApp.__new__(LabelDesignerApp)
    e = dict(type="line",x=0,y=0,width=1,height=1)
    key = 'width' if axis=='x' else 'height'
    e[axis],e[key] = origin,length
    limit = mm_to_dots(page,dpi)
    bounds = app._element_dot_box(e,dpi,limit,limit)
    j = int(axis=='y')
    assert bounds[j]+bounds[j+2] == mm_to_dots(origin+length,dpi) <= limit
    for method in (app._render_tspl_element,app._render_slcs_element,app._render_zpl_element):
        assert method(e,{},dpi,limit,limit,None)
    e[key] += 0.5
    with pytest.raises(ValueError):
        app._element_dot_box(e,dpi,limit,limit)


@pytest.mark.parametrize('kind',['barcode','qr'])
def test_never_crop_a_symbol_to_paper(kind):
    app = LabelDesignerApp.__new__(LabelDesignerApp)
    item = dict(type=kind,x=209,y=0,width=1,height=1)
    assert app._element_dot_box(item,300,2481,200)==(2469,0,12,12)
    with pytest.raises(ValueError):
        app._element_dot_box(item,300,2480,200)

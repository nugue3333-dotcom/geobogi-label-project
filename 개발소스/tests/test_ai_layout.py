"""No Tk root, network request, scanner or printer is needed."""
from copy import deepcopy
import json

import pytest

from barcode_label_automation.ai_layout import (
    approve_layout_issue, layout_issues, validate_layout,
)


def _label():
    return [
        dict(id="serial", type="barcode", text="000025", x=8, y=60, width=84, height=16,
             review_source="code_read", review_confirmed=False),
        dict(id="ce", type="text", text="CE", x=8, y=73, width=12, height=6),
        dict(id="weight", type="field", text="N.W./G.W.", x=24, y=73, width=23, height=6),
        dict(id="rohs", type="multiline_text", text="(RoHS)", x=68, y=73, width=23, height=6),
    ]


def test_ocr_confirmation_does_not_approve_three_overlaps():
    elements = _label()
    original = deepcopy(elements)
    issues = layout_issues(elements)
    assert [issue.box for issue in issues] == [(8, 73, 12, 3), (24, 73, 23, 3), (68, 73, 23, 3)]
    assert elements == original
    elements[0]["review_confirmed"] = True
    with pytest.raises(ValueError, match="3건"):
        validate_layout(elements)
    approve_layout_issue(elements, issues[1])
    assert [i.approved for i in layout_issues(elements)] == [False, True, False]
    with pytest.raises(ValueError, match="2건"):
        validate_layout(elements)
    approve_layout_issue(elements, issues[0])
    approve_layout_issue(elements, issues[2])
    validate_layout(elements)
    for item in elements:
        item.pop("layout_review")
    original[0]["review_confirmed"] = True
    assert elements == original


def test_approval_survives_order_defaults_and_value_confirmation_but_never_confirms_ocr():
    pair = _label()[:2]
    approve_layout_issue(pair, layout_issues(pair)[0])
    assert not pair[0]["review_confirmed"]
    loaded = json.loads(json.dumps(pair))
    loaded[0].update(x=8.0, y=60.0, barcode_type="code128", review_confirmed=True, rotation=0,
                     barcode_options={"human_readable": True}, locked=False, reverse=False)
    loaded[1].update(field="", font_size=10, align="left", fit_text_to_box=True, arrange="normal")
    loaded.reverse()
    validate_layout(loaded)


@pytest.mark.parametrize("change", [
    {"x": 8.1}, {"y": 73.1}, {"width": 15.2}, {"height": 9}, {"rotation": 90},
    {"text": "CE NEW"}, {"font_size": 13}, {"font_name": "Consolas"}, {"bold": True},
    {"id": "new"}, {"field": "replacement"},
])
def test_only_the_changed_pair_needs_new_approval(change):
    items = _label()
    for issue in layout_issues(items):
        approve_layout_issue(items, issue)
    items[1].update(change)
    assert [i.approved for i in layout_issues(items)] == [False, True, True]
    with pytest.raises(ValueError, match="1건"):
        validate_layout(items)


def test_stale_or_malformed_decision_cannot_release_print():
    items = _label()[:2]
    issue = layout_issues(items)[0]
    items[0]["barcode_type"] = "code39"
    with pytest.raises(ValueError, match="변경"):
        approve_layout_issue(items, issue)
    items[0]["layout_review"] = True
    items[1]["layout_review"] = ["approved"]
    with pytest.raises(ValueError, match="배치 검수"):
        validate_layout(items)
    items[1]["id"] = items[0]["id"]
    with pytest.raises(ValueError, match="중복"):
        approve_layout_issue(items, layout_issues(items)[0])


def test_manual_label_and_nonprinting_shapes_are_not_blocked():
    items = _label()
    items[0].pop("review_source")
    validate_layout(items)
    items[0].update(ai_import=True, type="qr")
    assert len(layout_issues(items)) == 3
    items[1].update(printable=False)
    items[2].update(type="line")
    items[3].update(type="box")
    validate_layout(items)


def test_touch_no_overlap_and_new_element_requires_separate_approval():
    items = _label()[:2]
    items[1]["y"] = 76 - 1e-12
    validate_layout(items)
    items[1]["y"] = 75.99
    approve_layout_issue(items, layout_issues(items)[0])
    items.append(_label()[2])
    assert [i.approved for i in layout_issues(items)] == [True, False]
    items.pop()
    validate_layout(items)
    items[1]["y"] = 80
    assert layout_issues(items) == []


def test_manual_pair_inside_mixed_document_is_excluded():
    items = _label()
    items[3].update(x=8, y=78)
    assert [(i.left, i.right) for i in layout_issues(items)] == [(0, 1), (0, 2)]


def test_symbol_size_roundtrip_and_module_change():
    pair = _label()[:2]
    pair[0].update(type="qr", barcode_type="qr", barcode_layout={
        "version": 2, "symbol_width_mm": 10, "symbol_height_mm": 10, "hri_gap_mm": 1,
        "size_mode": "size", "hri_position": "right", "hri_font_mode": "auto",
    })
    approve_layout_issue(pair, layout_issues(pair)[0])
    pair[0]["barcode_layout"].update(symbol_width_mm=10.0, symbol_height_mm=10.0, hri_gap_mm=1.0)
    validate_layout(pair)
    pair[0]["barcode_options"] = {"cell_size": 3}
    with pytest.raises(ValueError, match="1건"):
        validate_layout(pair)


def test_both_sides_of_a_pair_must_keep_the_stamp():
    pair = _label()[:2]
    approve_layout_issue(pair, layout_issues(pair)[0])
    pair[1].pop("layout_review")
    with pytest.raises(ValueError, match="1건"):
        validate_layout(pair)


def test_invalid_geometry_fails_without_data_in_error():
    pair = _label()[:2]
    pair[0].update(width=float("nan"))
    with pytest.raises(ValueError, match="크기") as error:
        validate_layout(pair)
    assert pair[0]["text"] not in str(error.value)

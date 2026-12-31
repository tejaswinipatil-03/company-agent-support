import sys
from pathlib import Path

EVAL_ROOT = Path("/app")
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))

from eval.run_eval import evaluate_answer


def _item(facts: list[str], doc: str = "doc.pdf", page: int = 1) -> dict:
    return {
        "should_refuse": False,
        "expected_facts": facts,
        "expected_doc": doc,
        "expected_page": page,
    }


def test_e09_laptop_replacement_scorer():
    item = _item(["36"], "it_security_policy.pdf", 2)
    sources = [{"document_name": "it_security_policy.pdf", "page": 2}]

    assert evaluate_answer("Laptops are replaced every 36 months.", sources, item) == (True, True)
    assert evaluate_answer("Laptops are replaced every 24 months.", sources, item) == (False, True)


def test_e20_contractor_ineligibility_scorer():
    item = _item(["ineligible|not eligible"], "approver_guidelines.pdf", 5)
    sources = [{"document_name": "approver_guidelines.pdf", "page": 5}]

    assert evaluate_answer("No, contractors are ineligible for paid leave.", sources, item) == (True, True)
    assert evaluate_answer("No, contractors are not eligible for paid leave.", sources, item) == (True, True)
    assert evaluate_answer("Yes, contractors are eligible for paid leave.", sources, item) == (False, True)


def test_e21_one_hour_whole_word_scorer():
    item = _item(["1 hour|one hour"], "admin_ops_manual.pdf", 4)
    sources = [{"document_name": "admin_ops_manual.pdf", "page": 4}]

    assert evaluate_answer("Disable accounts within 1 hour of notice.", sources, item) == (True, True)
    assert evaluate_answer("Disable accounts within one hour of notice.", sources, item) == (True, True)
    assert evaluate_answer("Disable accounts within 21 hours of notice.", sources, item) == (False, True)
    assert evaluate_answer("Disable accounts within 2 hours of notice.", sources, item) == (False, True)

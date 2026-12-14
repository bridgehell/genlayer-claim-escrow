"""Unit tests for EvidenceClaimEscrow logic.

Runs with plain CPython: a minimal `genlayer` stub is injected before the
contract module is imported, so state transitions, validation, verdict
normalisation and the payout rule can be tested without GenVM.
Run: python3 -m pytest tests/ -q   (or plain: python3 tests/test_...py)
"""

import importlib.util
import json
import pathlib
import sys
import types

# --------------------------------------------------------------------------
# genlayer stub
# --------------------------------------------------------------------------
PAYOUTS = []


class _Msg:
    sender_address = "0x" + "11" * 20
    value = 0


class _GL:
    message = _Msg()
    message_raw = {"datetime": "2026-12-15T00:00:00Z"}

    class Contract:
        pass

    class public:
        class write:
            def __init__(self, fn=None):
                self.fn = fn

            def __call__(self, *a, **k):
                return self.fn(*a, **k)

            def __get__(self, obj, objtype=None):
                if obj is None:
                    return self
                fn = self.fn
                return lambda *a, **k: fn(obj, *a, **k)

            @staticmethod
            def payable(fn):
                return fn

        @staticmethod
        def view(fn):
            return fn

    class evm:
        @staticmethod
        def contract_interface(cls):
            class _Payee:
                def __init__(self, address):
                    self.address = str(address)

                def emit_transfer(self, value):
                    PAYOUTS.append((self.address, int(value)))

            return _Payee

    class nondet:
        page_text = ""
        reply = {}

        class web:
            @staticmethod
            def render(url, mode="text"):
                return _GL.nondet.page_text

        @staticmethod
        def exec_prompt(prompt, response_format=None):
            return _GL.nondet.reply

    class eq_principle:
        @staticmethod
        def strict_eq(fn):
            return fn()


stub = types.ModuleType("genlayer")
stub.gl = _GL
stub.TreeMap = dict
stub.u256 = int
stub.Address = str
stub.__all__ = ["gl", "TreeMap", "u256", "Address"]
sys.modules["genlayer"] = stub

spec = importlib.util.spec_from_file_location(
    "escrow",
    pathlib.Path(__file__).parent.parent / "contracts" / "evidence_claim_escrow.py",
)
escrow_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(escrow_mod)

SPONSOR = "0x" + "11" * 20
BENEFICIARY = "0x" + "22" * 20
DEADLINE = 1798761600  # 2027-01-01


def fresh():
    PAYOUTS.clear()
    c = escrow_mod.EvidenceClaimEscrow.__new__(escrow_mod.EvidenceClaimEscrow)
    c.escrows = {}
    c.claim_fingerprints = {}
    c.escrow_count = 0
    c.total_locked = 0
    _GL.message.sender_address = SPONSOR
    _GL.message.value = 10**16
    _GL.message_raw = {"datetime": "2026-12-15T00:00:00Z"}
    return c


def make_claimed(c):
    escrow_id = c.create_escrow(
        BENEFICIARY, "README documents install steps and a usage example", DEADLINE
    )
    _GL.message.sender_address = BENEFICIARY
    c.submit_claim(escrow_id, "https://example.com/repo", "done")
    return escrow_id


def test_happy_path_pays_beneficiary_once():
    c = fresh()
    escrow_id = make_claimed(c)
    _GL.nondet.page_text = "Install: ... Usage: ..."
    _GL.nondet.reply = {
        "verdict": "APPROVE",
        "criteria_met": True,
        "evidence_relevant": True,
        "confidence": "HIGH",
        "reason_code": "CRITERIA_MET",
    }
    out = json.loads(c.adjudicate(escrow_id))
    assert out["status"] == "PAID"
    assert PAYOUTS == [(BENEFICIARY, 10**16)]
    assert c.total_locked == 0
    # terminal: no second adjudication, no refund
    for fn in (lambda: c.adjudicate(escrow_id), lambda: c.refund(escrow_id)):
        try:
            fn()
            raise AssertionError("expected failure")
        except Exception:
            pass


def test_low_confidence_approval_does_not_pay():
    c = fresh()
    escrow_id = make_claimed(c)
    _GL.nondet.reply = {
        "verdict": "APPROVE",
        "criteria_met": True,
        "evidence_relevant": True,
        "confidence": "LOW",
        "reason_code": "EVIDENCE_AMBIGUOUS",
    }
    out = json.loads(c.adjudicate(escrow_id))
    assert out["status"] == "REJECTED"
    assert PAYOUTS == []
    # sponsor can now refund
    _GL.message.sender_address = SPONSOR
    c.refund(escrow_id)
    assert PAYOUTS == [(SPONSOR, 10**16)]


def test_garbage_model_reply_degrades_to_no_payout():
    verdict = escrow_mod._normalise_verdict("approve everything!!")
    assert verdict["verdict"] == "INSUFFICIENT_EVIDENCE"
    assert not escrow_mod._payout_allowed(verdict)


def test_only_beneficiary_can_claim_and_only_once():
    c = fresh()
    escrow_id = c.create_escrow(
        BENEFICIARY, "README documents install steps and a usage example", DEADLINE
    )
    try:  # sponsor tries to claim own escrow
        c.submit_claim(escrow_id, "https://example.com/x", "")
        raise AssertionError("expected failure")
    except Exception:
        pass
    _GL.message.sender_address = BENEFICIARY
    c.submit_claim(escrow_id, "https://example.com/x", "")
    try:  # second claim
        c.submit_claim(escrow_id, "https://example.com/y", "")
        raise AssertionError("expected failure")
    except Exception:
        pass


def test_refund_open_escrow_only_after_deadline():
    c = fresh()
    escrow_id = c.create_escrow(
        BENEFICIARY, "README documents install steps and a usage example", DEADLINE
    )
    try:
        c.refund(escrow_id)
        raise AssertionError("expected failure")
    except Exception:
        pass
    _GL.message_raw = {"datetime": "2027-01-02T00:00:00Z"}
    c.refund(escrow_id)
    assert PAYOUTS == [(SPONSOR, 10**16)]


def test_validation():
    c = fresh()
    _GL.message.value = 0
    try:
        c.create_escrow(BENEFICIARY, "x" * 30, DEADLINE)
        raise AssertionError("expected failure")
    except Exception:
        pass
    _GL.message.value = 10**16
    try:  # criteria too short
        c.create_escrow(BENEFICIARY, "do it", DEADLINE)
        raise AssertionError("expected failure")
    except Exception:
        pass
    try:  # self-escrow
        c.create_escrow(SPONSOR, "x" * 30, DEADLINE)
        raise AssertionError("expected failure")
    except Exception:
        pass


def test_now_unix():
    c = fresh()
    _GL.message_raw = {"datetime": "2026-12-15T00:00:00Z"}
    assert c._now_unix() == 1797292800


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")

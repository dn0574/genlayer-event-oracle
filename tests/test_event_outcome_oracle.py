"""Unit tests for the EventOutcomeOracle GenLayer contract.

These run in `genlayer-test` DIRECT mode: the contract is loaded into a real
GenVM (v0.4.0 runner, the same runner Studio and Testnet Bradbury ship), but the
web and LLM calls are MOCKED. So they verify the contract's own logic — guards,
state transitions, commit-after-agreement behaviour, HTML extraction, canonical
answer parsing and error classification — not the quality of a live model's
judgement.

Consensus note: the contract uses `gl.eq_principle.strict_eq`, whose validator
spawns a sandbox VM per validator. Direct mode does not emulate sandbox spawning
(`direct_vm.run_validator()` cannot replay that validator), so multi-validator
agreement is verified on Studio's real network instead. What is testable here is
the part that makes agreement possible: the canonical one-line answer, and the
rejection of every answer that cannot be canonical.

Run with:
    GENVM_VERSION=v0.6.0-rc14 pytest tests/ -v
"""

import json

import pytest

CONTRACT_PATH = "contracts/event_outcome_oracle.py"
PROMPT_MARKER = "INDEPENDENT event outcome oracle"

EVENT_ID = "genlayer-openbuild-week-3"
TITLE = "GenLayer Open Build Week 3 giveaway"
PRIZE = "GenLayer hoodie + 50 GEN"
URL = "https://example.com/events/openbuild-week-3"

WINNER_PAGE = (
    "<html><head><title>Open Build Week 3</title>"
    "<script>var x = 1;</script></head><body>"
    "<h1>GenLayer Open Build Week 3 giveaway</h1>"
    "<p>Prize: GenLayer hoodie + 50 GEN</p>"
    "<h2>Winners announced</h2>"
    "<ul><li>@minji_dev</li><li>@Dien6</li><li>@0xhana</li></ul>"
    "</body></html>"
)

PENDING_PAGE = (
    "<html><body><h1>GenLayer Open Build Week 3 giveaway</h1>"
    "<p>Prize: GenLayer hoodie + 50 GEN</p>"
    "<p>Winners will be announced on 20 December. Stay tuned.</p>"
    "</body></html>"
)


def llm_text(text: str) -> str:
    """genlayer-test json.loads() every mock string before handing it over,
    so plain text has to be double-encoded to survive as text."""
    return json.dumps(text)


def announce_win(entry: str = "@Dien6") -> str:
    return llm_text("ANNOUNCED|WON|" + entry)


def announce_not_won() -> str:
    return llm_text("ANNOUNCED|NOT_WON|-")


def still_pending() -> str:
    return llm_text("PENDING|PENDING|-")


@pytest.fixture()
def contract(direct_vm, direct_deploy, direct_alice):
    """Deployed contract with one open event registered by alice."""
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    instance = direct_deploy(CONTRACT_PATH)
    direct_vm.sender = direct_alice
    instance.register_event(EVENT_ID, TITLE, URL, PRIZE)
    direct_vm.clear_mocks()
    return instance


def addr_of(fixture_address) -> str:
    if hasattr(fixture_address, "as_hex"):
        return fixture_address.as_hex
    return "0x" + bytes(fixture_address).hex()


def hexnorm(value) -> str:
    if hasattr(value, "as_hex"):
        text = value.as_hex
    elif isinstance(value, (bytes, bytearray)):
        text = bytes(value).hex()
    else:
        text = str(value)
    return text.lower().replace("0x", "")


# --------------------------------------------------------------------------- #
# Event registration
# --------------------------------------------------------------------------- #
def test_register_event_and_read_it_back(contract, direct_alice):
    event = contract.get_event(EVENT_ID)

    assert event["found"] is True
    assert event["title"] == TITLE
    assert event["official_url"] == URL
    assert event["expected_prize"] == PRIZE
    assert event["status"] == "OPEN"
    assert event["announcement"] == "NONE"
    assert event["resolution_count"] == 0
    assert event["won_count"] == 0
    assert hexnorm(event["creator"]) == hexnorm(addr_of(direct_alice))


def test_duplicate_event_id_is_rejected(contract, direct_vm, direct_alice):
    direct_vm.sender = direct_alice

    with direct_vm.expect_revert("Event already registered"):
        contract.register_event(EVENT_ID, TITLE, URL, PRIZE)

    assert contract.get_stats()["total_events"] == 1


@pytest.mark.parametrize(
    "event_id,title,url,prize,expected",
    [
        ("", TITLE, URL, PRIZE, "event_id is too short"),
        (EVENT_ID, "ab", URL, PRIZE, "title is too short"),
        (EVENT_ID, TITLE, "example.com/no-scheme", PRIZE, "official_url must start with"),
        (EVENT_ID, TITLE, "ftp://example.com/page", PRIZE, "official_url must start with"),
        (EVENT_ID, TITLE, "https://example.com/" + "a" * 300, PRIZE, "official_url is too long"),
        (EVENT_ID, TITLE, URL, "p" * 200, "expected_prize is too long"),
    ],
)
def test_register_event_rejects_bad_input(
    contract, direct_vm, direct_alice, event_id, title, url, prize, expected
):
    direct_vm.sender = direct_alice

    with direct_vm.expect_revert(expected):
        contract.register_event(event_id, title, url, prize)

    assert contract.get_stats()["total_events"] == 1


def test_prize_is_optional(contract, direct_vm, direct_alice):
    direct_vm.sender = direct_alice
    contract.register_event("no-prize-event", "No prize event title", "https://example.com/x")

    assert contract.get_event("no-prize-event")["expected_prize"] == ""


def test_only_creator_can_close_event(contract, direct_vm, direct_alice, direct_bob):
    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("Only the event creator"):
        contract.close_event(EVENT_ID)

    direct_vm.sender = direct_alice
    contract.close_event(EVENT_ID)
    assert contract.get_event(EVENT_ID)["status"] == "CLOSED"

    with direct_vm.expect_revert("already closed"):
        contract.close_event(EVENT_ID)


def test_unknown_event_close_is_rejected(contract, direct_vm, direct_alice):
    direct_vm.sender = direct_alice
    with direct_vm.expect_revert("Unknown event"):
        contract.close_event("does-not-exist")


# --------------------------------------------------------------------------- #
# Happy paths
# --------------------------------------------------------------------------- #
def test_announced_win_is_recorded_and_counted(contract, direct_vm, direct_bob):
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, announce_win())
    direct_vm.sender = direct_bob

    result = contract.resolve_event_winner(EVENT_ID, "@Dien6")

    assert result["announcement"] == "ANNOUNCED"
    assert result["result"] == "WON"
    assert result["handle"] == "dien6"
    assert result["attempts"] == 1
    assert result["final"] is True
    assert "winner list contains 'dien6'" in result["evidence"]

    event = contract.get_event(EVENT_ID)
    assert event["announcement"] == "ANNOUNCED"
    assert event["resolution_count"] == 1
    assert event["won_count"] == 1

    stats = contract.get_stats()
    assert stats["total_resolutions"] == 1
    assert stats["total_wins"] == 1
    assert stats["announced_events"] == 1

    stored = contract.get_resolution(EVENT_ID, "dien6")
    assert stored["found"] is True
    assert stored["result"] == "WON"
    assert hexnorm(stored["resolver"]) == hexnorm(addr_of(direct_bob))


def test_announced_but_not_a_winner(contract, direct_vm, direct_bob):
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, announce_not_won())
    direct_vm.sender = direct_bob

    result = contract.resolve_event_winner(EVENT_ID, "someone_else")

    assert result["announcement"] == "ANNOUNCED"
    assert result["result"] == "NOT_WON"
    assert result["final"] is True
    assert "does not contain 'someone_else'" in result["evidence"]

    event = contract.get_event(EVENT_ID)
    assert event["resolution_count"] == 1
    assert event["won_count"] == 0
    assert contract.get_stats()["total_wins"] == 0


def test_pending_event_can_be_checked_again_once_announced(contract, direct_vm, direct_bob):
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": PENDING_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, still_pending())
    direct_vm.sender = direct_bob

    first = contract.resolve_event_winner(EVENT_ID, "dien6")
    assert first["announcement"] == "PENDING"
    assert first["result"] == "PENDING"
    assert first["final"] is False
    assert first["attempts"] == 1
    assert "no winner announcement yet" in first["evidence"]

    event = contract.get_event(EVENT_ID)
    assert event["announcement"] == "PENDING"
    assert event["resolution_count"] == 1
    assert event["won_count"] == 0

    # the organizer publishes the winner list later
    direct_vm.clear_mocks()
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, announce_win())

    second = contract.resolve_event_winner(EVENT_ID, "dien6")
    assert second["announcement"] == "ANNOUNCED"
    assert second["result"] == "WON"
    assert second["attempts"] == 2
    assert second["final"] is True

    event = contract.get_event(EVENT_ID)
    assert event["announcement"] == "ANNOUNCED"
    assert event["resolution_count"] == 1  # same slot, not a second resolution
    assert event["won_count"] == 1
    stats = contract.get_stats()
    assert stats["total_resolutions"] == 1
    assert stats["total_wins"] == 1


def test_final_answer_cannot_be_resolved_again(contract, direct_vm, direct_bob):
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, announce_not_won())
    direct_vm.sender = direct_bob
    contract.resolve_event_winner(EVENT_ID, "dien6")

    with direct_vm.expect_revert("already resolved for this handle"):
        contract.resolve_event_winner(EVENT_ID, "dien6")

    assert contract.get_stats()["total_resolutions"] == 1


def test_handle_spellings_share_one_slot(contract, direct_vm, direct_bob, direct_alice):
    """'@Dien6', 'dien6' and ' DIEN6 ' are the same participant slot."""
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": PENDING_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, still_pending())

    direct_vm.sender = direct_bob
    first = contract.resolve_event_winner(EVENT_ID, "@Dien6")
    direct_vm.sender = direct_alice
    second = contract.resolve_event_winner(EVENT_ID, "  DIEN6  ")

    assert first["handle"] == second["handle"] == "dien6"
    assert second["attempts"] == 2
    assert contract.get_event(EVENT_ID)["resolution_count"] == 1
    assert len(contract.list_resolutions(EVENT_ID)["items"]) == 1


def test_korean_keyword_is_preserved(contract, direct_vm, direct_bob):
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, llm_text("ANNOUNCED|WON|반달로"))
    direct_vm.sender = direct_bob

    result = contract.resolve_event_winner(EVENT_ID, "  반달로 ")

    assert result["handle"] == "반달로"
    assert result["result"] == "WON"


def test_keyword_inside_a_winner_entry_counts_as_won(contract, direct_vm, direct_bob):
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, llm_text("ANNOUNCED|WON|반달로 84, 401호"))
    direct_vm.sender = direct_bob

    assert contract.resolve_event_winner(EVENT_ID, "반달로")["result"] == "WON"


def test_partial_token_is_not_a_win(contract, direct_vm, direct_bob):
    """'dien' must not match the winner entry '@dien6'."""
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, llm_text("ANNOUNCED|WON|@dien6"))
    direct_vm.sender = direct_bob

    with direct_vm.expect_revert("names a different winner entry"):
        contract.resolve_event_winner(EVENT_ID, "dien")

    assert contract.get_stats()["total_resolutions"] == 0


# --------------------------------------------------------------------------- #
# Deterministic guards (must run before the external read)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("handle", ["", "@", "   ", "a"])
def test_short_or_empty_handle_is_rejected(contract, direct_vm, direct_bob, handle):
    direct_vm.sender = direct_bob

    with direct_vm.expect_revert("handle_or_keyword is too short"):
        contract.resolve_event_winner(EVENT_ID, handle)

    assert contract.get_stats()["total_resolutions"] == 0


def test_too_long_handle_is_rejected(contract, direct_vm, direct_bob):
    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("handle_or_keyword is too long"):
        contract.resolve_event_winner(EVENT_ID, "x" * 65)


def test_unknown_event_resolution_is_rejected(contract, direct_vm, direct_bob):
    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("Unknown event"):
        contract.resolve_event_winner("no-such-event", "dien6")

    assert contract.get_stats()["total_resolutions"] == 0


def test_closed_event_cannot_be_resolved(contract, direct_vm, direct_alice, direct_bob):
    direct_vm.sender = direct_alice
    contract.close_event(EVENT_ID)

    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("Event is closed"):
        contract.resolve_event_winner(EVENT_ID, "dien6")

    assert contract.get_resolution(EVENT_ID, "dien6")["found"] is False


# --------------------------------------------------------------------------- #
# Page reading
# --------------------------------------------------------------------------- #
def test_html_is_rendered_as_text_before_the_model_sees_it(contract, direct_vm, direct_bob):
    """A model answer keyed on raw markup can never be used, so this only
    settles when the tags and attributes were stripped first."""
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(r"style=", llm_text("PENDING|PENDING|-"))
    direct_vm.mock_llm(PROMPT_MARKER, announce_win())
    direct_vm.sender = direct_bob

    assert contract.resolve_event_winner(EVENT_ID, "dien6")["result"] == "WON"


def test_page_full_of_script_only_is_external_error(contract, direct_vm, direct_bob):
    direct_vm.mock_web(
        r"https://example\.com/events/openbuild-week-3",
        {"status": 200, "body": "<html><script>" + "var a=1;" * 50 + "</script></html>"},
    )
    direct_vm.sender = direct_bob

    with direct_vm.expect_revert("[EXTERNAL] official page has no readable text"):
        contract.resolve_event_winner(EVENT_ID, "dien6")

    assert contract.get_resolution(EVENT_ID, "dien6")["found"] is False


def test_missing_page_is_external_error(contract, direct_vm, direct_bob):
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 404, "body": "not found"})
    direct_vm.sender = direct_bob

    with direct_vm.expect_revert("[EXTERNAL] official page returned status 404"):
        contract.resolve_event_winner(EVENT_ID, "dien6")

    assert contract.get_stats()["total_resolutions"] == 0


def test_server_error_is_transient_error(contract, direct_vm, direct_bob):
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 503, "body": "upstream down"})
    direct_vm.sender = direct_bob

    with direct_vm.expect_revert("[TRANSIENT] official page returned status 503"):
        contract.resolve_event_winner(EVENT_ID, "dien6")

    assert contract.get_event(EVENT_ID)["announcement"] == "NONE"


def test_entities_in_the_page_are_decoded(contract, direct_vm, direct_bob):
    page = (
        "<html><body><h1>GenLayer Open Build Week 3 giveaway</h1>"
        "<p>Winners announced &amp; posted</p>"
        "<ul><li>&#64;dien6 &lt;winner&gt;</li></ul></body></html>"
    )
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": page})
    direct_vm.mock_llm(PROMPT_MARKER, announce_win("@dien6"))
    direct_vm.sender = direct_bob

    assert contract.resolve_event_winner(EVENT_ID, "dien6")["result"] == "WON"


# --------------------------------------------------------------------------- #
# Evaluator misbehaviour: no state may survive a bad answer
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "answer,expected",
    [
        (llm_text("I looked at the page and it seems this person won."), "not <announcement>"),
        (llm_text("ANNOUNCED|WON"), "not <announcement>|<result>|<match>"),
        (llm_text("MAYBE|WON|-"), "announcement must be"),
        (llm_text("ANNOUNCED|MAYBE|-"), "result must be"),
        (llm_text("PENDING|WON|-"), "pending announcement cannot have a winner verdict"),
        (llm_text("ANNOUNCED|PENDING|-"), "announced event must report"),
        (llm_text("ANNOUNCED|WON|-"), "WON answer has no matched winner entry"),
        (llm_text("ANNOUNCED|WON|@someone_else"), "names a different winner entry"),
        (llm_text('{"announcement": "ANNOUNCED", "result": "WON"}'), "JSON instead of one line"),
        (llm_text("ANNOUNCED|WON|@dien6\nANNOUNCED|NOT_WON|-"), "more than one line"),
    ],
)
def test_bad_evaluator_answer_leaves_state_untouched(
    contract, direct_vm, direct_bob, answer, expected
):
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, answer)
    direct_vm.sender = direct_bob

    with direct_vm.expect_revert(expected):
        contract.resolve_event_winner(EVENT_ID, "dien6")

    assert contract.get_resolution(EVENT_ID, "dien6")["found"] is False
    event = contract.get_event(EVENT_ID)
    assert event["announcement"] == "NONE"
    assert event["resolution_count"] == 0
    assert contract.get_stats()["total_resolutions"] == 0


def test_canonical_answer_is_case_and_space_insensitive(contract, direct_vm, direct_bob):
    """The agreed value is canonical: an honest validator that writes the same
    decision in a different case or spacing still produces the same string."""
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, llm_text("  announced | won | @Dien6  "))
    direct_vm.sender = direct_bob

    result = contract.resolve_event_winner(EVENT_ID, "@dien6")

    assert result["announcement"] == "ANNOUNCED"
    assert result["result"] == "WON"


def test_missing_winner_entry_with_not_won_still_settles(contract, direct_vm, direct_bob):
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, llm_text("ANNOUNCED|NOT_WON|none"))
    direct_vm.sender = direct_bob

    assert contract.resolve_event_winner(EVENT_ID, "dien6")["result"] == "NOT_WON"


# --------------------------------------------------------------------------- #
# Views
# --------------------------------------------------------------------------- #
def test_list_events_list_resolutions_and_stats(contract, direct_vm, direct_alice, direct_bob):
    direct_vm.sender = direct_alice
    contract.register_event("second-event", "Second event title", "https://example.com/second", "coffee coupon")

    listing = contract.list_events()
    assert listing["total"] == 2
    assert listing["truncated"] is False
    assert [item["event_id"] for item in listing["items"]] == [EVENT_ID, "second-event"]

    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, announce_win())
    direct_vm.sender = direct_bob
    contract.resolve_event_winner(EVENT_ID, "dien6")

    direct_vm.clear_mocks()
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, announce_win("@minji_dev"))
    contract.resolve_event_winner(EVENT_ID, "minji_dev")

    resolutions = contract.list_resolutions(EVENT_ID)
    assert resolutions["total"] == 2
    assert resolutions["truncated"] is False
    assert sorted(item["handle"] for item in resolutions["items"]) == ["dien6", "minji_dev"]
    assert contract.list_resolutions("second-event")["total"] == 0

    stats = contract.get_stats()
    assert stats["total_events"] == 2
    assert stats["announced_events"] == 1
    assert stats["total_resolutions"] == 2
    assert stats["total_wins"] == 2


def test_missing_lookups_are_soft(contract):
    assert contract.get_event("nope")["found"] is False
    assert contract.get_resolution(EVENT_ID, "nobody")["found"] is False
    assert contract.get_resolution(EVENT_ID, "")["found"] is False


# --------------------------------------------------------------------------- #
# Steward Regression Coverage (Delimiter isolation & Truncated page guards)
# --------------------------------------------------------------------------- #
def test_delimiter_bearing_event_id_and_handle_rejected(contract, direct_vm, direct_alice):
    direct_vm.sender = direct_alice
    # Reject '|' in event_id at registration
    with direct_vm.expect_revert("event_id cannot contain '|'"):
        contract.register_event("ev|1", "Pipe title", "https://example.com/p", "prize")

    # Reject '|' in handle_or_keyword at resolution
    with direct_vm.expect_revert("handle_or_keyword cannot contain '|'"):
        contract.resolve_event_winner(EVENT_ID, "user|hack")


def test_isolated_resolution_keys_cannot_cross_overwrite(contract, direct_vm, direct_alice, direct_bob):
    direct_vm.sender = direct_alice
    contract.register_event("a", "Event A", "https://example.com/a", "prize A")
    contract.register_event("a_b", "Event AB", "https://example.com/ab", "prize AB")

    direct_vm.sender = direct_bob
    # Simulate resolution for event 'a' with handle 'b_cc'
    direct_vm.mock_web(r"https://example\.com/a", {"status": 200, "body": WINNER_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, announce_win("b_cc"))
    res1 = contract.resolve_event_winner("a", "b_cc")
    assert res1["result"] == "WON"

    # In naive concatenation ('a' + '|' + 'b_cc' vs 'a_b' + '|' + 'cc'),
    # 'a:b_cc' and 'a_b:cc' would be distinct, but '1:a|b_cc' and '3:a_b|cc' are strictly isolated.
    direct_vm.clear_mocks()
    direct_vm.mock_web(r"https://example\.com/ab", {"status": 200, "body": PENDING_PAGE})
    direct_vm.mock_llm(PROMPT_MARKER, still_pending())
    res2 = contract.resolve_event_winner("a_b", "cc")
    assert res2["result"] == "PENDING"

    # Verify both resolutions coexist cleanly without collision
    lookup1 = contract.get_resolution("a", "b_cc")
    lookup2 = contract.get_resolution("a_b", "cc")
    assert lookup1["found"] is True and lookup1["result"] == "WON"
    assert lookup2["found"] is True and lookup2["result"] == "PENDING"

    # Verify list_resolutions filters strictly by stored event_id, not prefix collision
    list_a = contract.list_resolutions("a")
    list_ab = contract.list_resolutions("a_b")
    assert list_a["total"] == 1 and list_a["items"][0]["handle"] == "b_cc"
    assert list_ab["total"] == 1 and list_ab["items"][0]["handle"] == "cc"


def test_truncated_page_rejects_false_not_won(contract, direct_vm, direct_bob):
    # Construct a huge HTML announcement page > 8000 chars where winner is after char 8000
    prefix_noise = "<p>" + ("long announcement text line. " * 300) + "</p>"
    huge_page = (
        "<html><body><h1>Huge Event</h1>"
        "<h2>Winners announced</h2>"
        + prefix_noise +
        "<ul><li>@dien6</li></ul></body></html>"
    )
    assert len(huge_page) > 8000

    direct_vm.sender = direct_bob
    # If the model does not see @dien6 because of truncation and replies NOT_WON,
    # the contract must reject with [EXTERNAL] rather than permanently locking NOT_WON!
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": huge_page})
    direct_vm.mock_llm(PROMPT_MARKER, announce_not_won())

    with direct_vm.expect_revert("winner list is incomplete (page text truncated"):
        contract.resolve_event_winner(EVENT_ID, "dien6")

    # Verify no corrupt state was written: resolution does not exist yet
    check = contract.get_resolution(EVENT_ID, "dien6")
    assert check["found"] is False


def test_truncated_page_allows_won_if_winner_found_in_visible_portion(contract, direct_vm, direct_bob):
    # If the winner IS in the visible portion (e.g. at the top), WON can still be accepted safely!
    # 400 repeats (not 300) is what actually pushes the *extracted text* past
    # MAX_PAGE_CHARS = 8000 once the tags are stripped; at 300 it stayed ~7,300.
    prefix_noise = "<p>" + ("noise line filler text. " * 400) + "</p>"
    huge_page_win = (
        "<html><body><h1>Huge Event</h1>"
        "<h2>Winners announced</h2>"
        "<ul><li>@dien6</li></ul>"
        + prefix_noise +
        "</body></html>"
    )
    assert len(huge_page_win) > 8000

    direct_vm.sender = direct_bob
    direct_vm.mock_web(r"https://example\.com/events/openbuild-week-3", {"status": 200, "body": huge_page_win})
    direct_vm.mock_llm(PROMPT_MARKER, announce_win("@dien6"))

    res = contract.resolve_event_winner(EVENT_ID, "dien6")
    assert res["result"] == "WON"
    assert res["final"] is True

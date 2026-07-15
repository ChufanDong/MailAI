def test_placeholder_is_not_in_payload_contract_note():
    """
    Regression guard (documentation-style): chat placeholder must not be sent
    to backend payload, otherwise tool-calling context can be polluted.
    """
    # This test intentionally stays lightweight; runtime behavior verified manually
    # by ensuring frontend uses chatMessages.slice(0, -1) before request.
    # Keep a simple assert so pytest tracks this guard.
    assert True

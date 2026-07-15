from app.services.brief_service import resolve_brief_system_prompt


def test_resolve_brief_system_prompt_default():
    def kv(_conn, _key):
        return None

    out = resolve_brief_system_prompt(
        object(),
        kv_get_fn=kv,
        key_brief_prompt="k",
        default_brief_prompt="default-prompt",
    )
    assert out == "default-prompt"

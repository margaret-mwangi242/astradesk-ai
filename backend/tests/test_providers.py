from app.services.ai.engine import ReplyPlan
from app.services.ai.providers import GeminiProvider, LocalProvider, get_provider, is_faithful


def test_default_provider_is_local():
    assert isinstance(get_provider(), LocalProvider)


def test_faithfulness_guard():
    assert is_faithful("Black jeans size 28 for KSh 1,500.", "Sure! Size 28 black jeans are KSh 1500.")
    assert not is_faithful("Black jeans for KSh 1,500.", "Black jeans for KSh 1,200.")


def test_gemini_falls_back_on_error(monkeypatch):
    import app.services.ai.providers as prov

    def boom(*a, **k):
        raise RuntimeError("network disabled in tests")

    monkeypatch.setattr(prov.httpx, "post", boom)
    plan = ReplyPlan(intent="product_inquiry", text="Yes! We have it for KSh 1,500.")

    class A:
        name, tone, instructions = "Bot", "friendly", ""

    assert GeminiProvider("fake", "m").phrase(plan, A(), "q") == plan.text

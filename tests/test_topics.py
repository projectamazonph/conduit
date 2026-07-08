import pytest
from conduit.topics import (
    resolve_agent_id,
    topic_for,
    hermes_topic,
    inbox_topic,
    outbox_topic,
)

class TestResolveAgentId:
    def test_config_wins_over_env_and_hostname(self):
        assert resolve_agent_id("vader", "dusk", "some-host") == "vader"

    def test_env_wins_over_hostname_when_config_empty(self):
        assert resolve_agent_id("", "dusk", "some-host") == "dusk"

    def test_hostname_used_when_config_and_env_empty(self):
        assert resolve_agent_id("", "", "myhost") == "myhost"

    def test_hostname_stripped_to_first_label(self):
        assert resolve_agent_id("", "", "myhost.local") == "myhost"

    def test_hostname_lowercased(self):
        assert resolve_agent_id("", "", "MyHost.Local") == "myhost"

    def test_generic_hostname_rejected(self):
        assert resolve_agent_id("", "", "localhost") is None
        assert resolve_agent_id("", "", "default") is None
        assert resolve_agent_id("", "", "agent") is None

    def test_generic_hostname_with_domain_rejected(self):
        assert resolve_agent_id("", "", "localhost.localdomain") is None

    def test_none_env_treated_as_empty(self):
        assert resolve_agent_id("vader", None, "myhost") == "vader"

    def test_whitespace_stripped(self):
        assert resolve_agent_id("  vader  ", "  dusk  ", "  myhost  ") == "vader"
        assert resolve_agent_id("", "  dusk  ", "myhost") == "dusk"

    def test_fallback_returns_none_when_all_none(self):
        """When all inputs are empty or generic, returns None (caller handles fallback)."""
        assert resolve_agent_id(None, None, "localhost") is None

    def test_empty_string_hostname_returns_none(self):
        # hostname '' → split → '' → strip → '' → not in GENERIC_HOSTNAMES → ''
        # '' is falsy, so cfg or env or host → None (all falsy)
        assert resolve_agent_id("", "", "") is None


class TestTopicFor:
    def test_req_direction(self):
        assert topic_for("vader", "req", "dusk") == "vader/dusk/req"

    def test_res_direction(self):
        assert topic_for("vader", "res", "dusk") == "vader/dusk/res"

    def test_req_without_to_raises(self):
        with pytest.raises(ValueError, match="requires a peer id"):
            topic_for("vader", "req", "")

    def test_res_without_to_raises(self):
        with pytest.raises(ValueError, match="requires a peer id"):
            topic_for("vader", "res", "")

    def test_unknown_direction_raises(self):
        with pytest.raises(ValueError, match="Unknown direction"):
            topic_for("vader", "unknown", "dusk")


class TestHermesTopic:
    def test_default_msg_type(self):
        assert hermes_topic("vader", "dusk") == "hermes/agents/vader/dusk/msg"

    def test_explicit_msg_type(self):
        assert hermes_topic("vader", "dusk", "msg") == "hermes/agents/vader/dusk/msg"

    def test_req_type(self):
        assert hermes_topic("vader", "dusk", "req") == "hermes/agents/vader/dusk/req"

    def test_result_type(self):
        assert hermes_topic("vader", "dusk", "result") == "hermes/agents/vader/dusk/result"

    def test_invalid_msg_type_raises(self):
        with pytest.raises(ValueError, match="not in"):
            hermes_topic("vader", "dusk", "invalid")

    def test_empty_from_raises(self):
        with pytest.raises(ValueError, match="from_agent and to_agent are required"):
            hermes_topic("", "dusk", "msg")

    def test_empty_to_raises(self):
        with pytest.raises(ValueError, match="from_agent and to_agent are required"):
            hermes_topic("vader", "", "msg")


class TestInboxTopic:
    def test_default_hermes_convention(self):
        assert inbox_topic("vader") == "hermes/agents/vader/+/result"

    def test_explicit_hermes(self):
        assert inbox_topic("vader", "hermes") == "hermes/agents/vader/+/result"

    def test_short_convention(self):
        assert inbox_topic("vader", "short") == "vader/+/res"

    def test_unknown_convention_raises(self):
        with pytest.raises(ValueError, match="Unknown convention"):
            inbox_topic("vader", "unknown")


class TestOutboxTopic:
    def test_default_hermes_convention(self):
        assert outbox_topic("vader") == "hermes/agents/+/+/req"

    def test_explicit_hermes(self):
        assert outbox_topic("vader", "hermes") == "hermes/agents/+/+/req"

    def test_short_convention(self):
        assert outbox_topic("vader", "short") == "+/+/req"

    def test_unknown_convention_raises(self):
        with pytest.raises(ValueError, match="Unknown convention"):
            outbox_topic("vader", "unknown")

"""Item96 exclusively offline native protocol opponent over real service fixtures."""

import json
from dataclasses import replace

import httpx2
from tests.agents.llm.gateway_support import KEY, native_response, reply
from tests.server.showmatch.showmatch_support import bundle_at

from pkddz.agents import ProviderRequest, sdk
from pkddz.core import RulesConfig
from pkddz.server.providers.arena_provider import BotProvider
from pkddz.store import showmatch


def private_gateway(root):
    """Write synthetic credentials into one isolated 0700/0600 test directory."""
    directory = root / "gateway-private"
    directory.mkdir(mode=0o700)
    path = directory / "credentials.fixture"
    path.write_text(
        "SUB2API_BASE_URL=https://gateway.example\n"
        + "\n".join(
            "SUB2API_" + kind + "_API_KEY=" + KEY + "-" + kind
            for kind in ("CODEX", "CLAUDE", "GEMINI")
        )
    )
    path.chmod(0o600)
    return path


class NativeGateway:
    """Read only the serialized player's own observation, then return native tools."""

    def __init__(self, landlord=2):
        """Choose a physical landlord without looking at engine private state."""
        self.landlord = landlord
        self.requests, self.observations, self.providers = [], [], []
        self.session = None
        self.pending = set()

    def factory(self, config):
        """Replace exclusively the HTTP transport, preserving real session/profile."""
        checked = replace(config, api_key_env="PKDDZ_TEST_ITEM96_KEY")
        protocol = checked.gateway.protocol
        transport = httpx2.MockTransport(self.handle)
        http = httpx2.AsyncClient(transport=transport, timeout=60)
        provider = sdk.PydanticProvider(checked, protocol, http)
        self.providers.append(provider)
        return provider

    async def handle(self, request):
        """Check write-before-send evidence and run the original BaseAgent tools."""
        protocol, body = protocol_body(request)
        check_auth(protocol, request)
        observation = latest_observation(protocol, body)
        self.requests.append(request)
        self.observations.append(observation)
        if self.session is not None:
            ledger = self.session.ledger
            entry = ledger.data.games[observation["game_id"]]
            assert entry.unpriced_attempts and not ledger.limit_enabled
            if observation.get("seat_space") == "physical":
                game = self.session.games[observation["game_id"]]
                assert (
                    showmatch.read_showmatch_journal(game.owner.path).records[-1].type
                    == "BidRequestStarted"
                )
        name, arguments = await self.tool(protocol, observation)
        document = reply(protocol, name)
        set_arguments(protocol, document, arguments)
        return native_response(protocol, request, 200, document)

    async def tool(self, protocol, observation):
        """Issue one real query/result roundtrip per seat in each stage."""
        identity = (
            observation["game_id"],
            observation["my_seat"],
            observation.get("seat_space"),
            protocol,
        )
        is_bid = observation.get("seat_space") == "physical"
        if identity not in self.pending:
            self.pending.add(identity)
            name = "get_rules"
            if is_bid:
                name = "get_bid_rules"
            return name, {}
        if is_bid:
            return "submit_bid", self.bid(observation)
        local = ProviderRequest(
            "local",
            "local",
            "local",
            {},
            ({"role": "user", "observation": observation},),
            (),
        )
        result = await BotProvider("greedy_bot", RulesConfig()).complete(local)
        arguments = {
            **result.calls[0].arguments,
            "reason": "OS-PRIVATE-ENGINE-" + str(observation["my_seat"]),
        }
        return result.calls[0].name, arguments

    def bid(self, observation):
        """Only the selected physical seat calls; nobody robs."""
        action = "no_rob"
        if observation["phase"] == "call":
            action = "no_call"
            if observation["my_seat"] == self.landlord:
                action = "call"
        return {"action": action}


def protocol_body(request):
    """Infer only from the guarded native path in this isolated fake service."""
    protocol = "responses"
    if request.url.path == "/v1/messages":
        protocol = "messages"
    if request.url.path.startswith("/v1beta/"):
        protocol = "generateContent"
    return protocol, json.loads(request.content)


def check_auth(protocol, request):
    """Each family's distinct synthetic credential reaches only its own route."""
    header, suffix = {
        "responses": ("authorization", "CODEX"),
        "messages": ("authorization", "CLAUDE"),
        "generateContent": ("x-goog-api-key", "GEMINI"),
    }[protocol]
    assert request.url.host == "gateway.example"
    assert request.headers[header].endswith(KEY + "-" + suffix)


def latest_observation(protocol, body):
    """Decode the last public observation from protocol-native player history."""
    key = {"responses": "input", "messages": "messages", "generateContent": "contents"}[
        protocol
    ]
    for message in reversed(body[key]):
        if message.get("role") == "user":
            observation = observation_text(message)
            if observation is not None:
                return observation
    raise AssertionError("missing own observation")


def observation_text(message):
    content = message.get("content", message.get("parts"))
    texts = [content]
    if isinstance(content, list):
        texts = [part.get("text") for part in content]
    for text in texts:
        if isinstance(text, str) and text.startswith("{"):
            data = json.loads(text)
            if isinstance(data, dict) and "game_id" in data:
                return data
    return None


def set_arguments(protocol, document, arguments):
    """Preserve native call IDs/signatures while inserting the test policy decision."""
    if protocol == "responses":
        document["output"][-1]["arguments"] = json.dumps(arguments)
    elif protocol == "messages":
        document["content"][-1]["input"] = arguments
    else:
        document["candidates"][0]["content"]["parts"][0]["functionCall"]["args"] = (
            arguments
        )


async def gateway_bundle(tmp_path, monkeypatch, *, landlord=2):
    """Keep DB, journals, ledger, media and all credentials in the pytest root."""
    credentials = private_gateway(tmp_path)
    model = NativeGateway(landlord)
    monkeypatch.setattr(sdk, "create_gateway_provider", model.factory)
    bundle, deepseek = await bundle_at(
        tmp_path,
        monkeypatch,
        changes={
            "gateway": {"env_file": str(credentials)},
            "budget_limit_enabled": False,
            "max_tokens": 128,
        },
    )
    model.session = bundle.showmatch.session
    return bundle, model, deepseek

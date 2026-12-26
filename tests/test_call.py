# SPDX-FileCopyrightText: 2026 rodavrow
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A video call: an ElevenLabs agent that speaks through the assistant's avatar.

ElevenLabs and LiveTalking are small servers on this machine, so what is tested is what
goes over the wire.
"""

import asyncio
import base64
import logging
from collections.abc import AsyncIterator, Callable
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestServer
from homeassistant.core import HomeAssistant

from custom_components.voice_assistant_manager import (
    avatar,
    call,
    call_context,
    call_voice,
    elevenlabs_agent,
    emotion,
    talk,
)
from custom_components.voice_assistant_manager.call_faces import CallFaces
from custom_components.voice_assistant_manager.memory import entry_key

from .test_avatar_tts import add_avatar, engines, sent, set_avatar  # noqa: F401 - fixtures
from .test_chat_show import chat_audio, show  # noqa: F401 - fixtures
from .test_memory_prompt import remember

PREFIX = "voice_assistant_manager/panel/call"
ALEX = "user-alex"
KEY = "sk-secret-123"
AGENT = "agent_jeeves"
SPEECH = b"\x01\x02" * 8000  # half a second at 16 kHz


ABOUT = {"speaker_name": "Alex", "instructions": "Be Jeeves."}


def faces() -> CallFaces:
    return CallFaces(frozenset({"neutral", "happy", "laughing"}), {"laughs": "laughing"})


async def until(condition: Callable[[], Any]) -> None:
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.005)


class ElevenLabs:
    """The part of ElevenLabs a call uses: the signed URL and one agent's websocket."""

    def __init__(self) -> None:
        self.server: TestServer
        self.status = 200
        self.output = "pcm_16000"
        self.asked: list[tuple[str | None, str | None]] = []
        self.received: list[dict[str, Any]] = []
        self.sockets: list[web.WebSocketResponse] = []
        self.greets = True

    async def signed(self, request: web.Request) -> web.Response:
        self.asked.append((request.query.get("agent_id"), request.headers.get("xi-api-key")))
        if self.status != 200:
            detail = {"status": "missing_permissions", "message": f"no, {KEY}"}
            return web.json_response({"detail": detail}, status=self.status)
        url = str(self.server.make_url("/talk?token=sign-me")).replace("http", "ws", 1)
        return web.json_response({"signed_url": url})

    async def agent(self, request: web.Request) -> web.WebSocketResponse:
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        self.sockets.append(socket)
        if self.greets:
            await self.says("conversation_initiation_metadata", {
                "conversation_id": "c1",
                "agent_output_audio_format": self.output,
                "user_input_audio_format": "pcm_16000",
            })
        async for message in socket:
            if message.type is WSMsgType.TEXT:
                self.received.append(message.json())
        return socket

    async def says(self, kind: str, event: dict[str, Any]) -> None:
        name = {"interruption": "interruption_event", "ping": "ping_event",
                "audio": "audio_event", "user_transcript": "user_transcription_event",
                }.get(kind, f"{kind}_event")
        await self.sockets[-1].send_json({"type": kind, name: event})

    async def speaks(self, pcm: bytes, event_id: int, text: str = "", each: int = 0) -> None:
        """`text` with every character `each` milliseconds long, when given."""
        event: dict[str, Any] = {
            "audio_base_64": base64.b64encode(pcm).decode(), "event_id": event_id
        }
        if text:
            event["alignment"] = {
                "chars": list(text),
                "char_start_times_ms": [i * each for i in range(len(text))],
                "char_durations_ms": [each] * len(text),
            }
        await self.says("audio", event)

    def heard(self) -> bytes:
        return b"".join(
            base64.b64decode(m["user_audio_chunk"])
            for m in self.received
            if "user_audio_chunk" in m
        )


class LiveTalking:
    """The part of LiveTalking a call uses: one streamed reply at a time."""

    def __init__(self) -> None:
        self.server: TestServer
        self.replies: list[SimpleNamespace] = []
        self.interrupted: list[str] = []
        self.gone = False

    @property
    def reply(self) -> SimpleNamespace:
        return self.replies[-1]

    async def stream(self, request: web.Request) -> web.StreamResponse:
        if self.gone:
            return web.json_response({"code": -1}, status=404)
        if self.replies and not self.reply.socket.closed:
            return web.json_response({"code": -1}, status=409)
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        reply = SimpleNamespace(
            socket=socket, session=request.query["sessionid"], pcm=b"", texts=[], faces=[], over=False
        )
        self.replies.append(reply)
        await socket.send_json({"type": "ready"})
        async for message in socket:
            if message.type is WSMsgType.BINARY:
                reply.pcm += message.data
            elif message.type is WSMsgType.TEXT:
                said = message.json()
                reply.texts.append(said.pop("type"))
                if "emotion" in said:
                    reply.faces.append(said)
        reply.over = True
        return socket

    async def interrupt(self, request: web.Request) -> web.Response:
        self.interrupted.append((await request.json())["sessionid"])
        await self.reply.socket.send_json({"type": "cancelled"})
        await self.reply.socket.close(code=4410)
        return web.json_response({"code": 0})


@pytest.fixture
def expected_lingering_timers() -> bool:
    """aiohttp starts a closed websocket's ping timer once more when the other side's close
    comes in. It fires into nothing."""
    return True


async def hang_up_all(sockets: list[web.WebSocketResponse]) -> None:
    """End what a test left open; a server waits long for it otherwise."""
    await asyncio.gather(*(socket.close() for socket in sockets))


@pytest.fixture
async def eleven(socket_enabled: None) -> AsyncIterator[ElevenLabs]:
    fake = ElevenLabs()
    app = web.Application()
    app.router.add_get("/v1/convai/conversation/get-signed-url", fake.signed)
    app.router.add_get("/talk", fake.agent)
    fake.server = TestServer(app)
    await fake.server.start_server()
    with patch.object(elevenlabs_agent, "API", str(fake.server.make_url("")).rstrip("/")):
        yield fake
        await hang_up_all(fake.sockets)
    await fake.server.close()


@pytest.fixture
async def live(socket_enabled: None) -> AsyncIterator[LiveTalking]:
    fake = LiveTalking()
    app = web.Application()
    app.router.add_get("/stream_audio", fake.stream)
    app.router.add_post("/interrupt_talk", fake.interrupt)
    fake.server = TestServer(app)
    await fake.server.start_server()
    yield fake
    fake.gone = True
    await hang_up_all([reply.socket for reply in fake.replies])
    await fake.server.close()


@pytest.fixture
async def line(hass: HomeAssistant, eleven: ElevenLabs, live: LiveTalking) -> AsyncIterator[Any]:
    """Alex calls Jeeves; the call runs until the test or something else ends it."""
    opened = talk.Talk(ALEX, str(live.server.make_url("")).rstrip("/"), "session-1", call=True)
    told: list[dict[str, Any]] = []
    calling = call.Call(hass, opened, call.Agent(KEY, AGENT), ABOUT, told.append, faces())
    running = asyncio.create_task(calling.async_run())
    yield SimpleNamespace(call=calling, running=running, told=told, talk=opened)
    calling.end()
    await running


async def started(line: Any) -> None:
    await until(lambda: any(m["type"] == "started" for m in line.told) or line.running.done())
    assert not line.running.done(), line.running.result()


# The conversation


async def test_the_agent_is_opened_with_the_key_and_told_who_calls(line, eleven):
    await started(line)
    await until(lambda: eleven.received)

    assert eleven.asked == [(AGENT, KEY)]
    assert eleven.received[0] == {
        "type": "conversation_initiation_client_data",
        "dynamic_variables": ABOUT,
    }


async def test_the_page_is_told_the_microphones_rate_and_the_longest_call(line):
    await started(line)

    assert line.told[0] == {
        "type": "started", "sample_rate": 16000, "seconds": call.MAX_SECONDS
    }


async def test_what_the_microphone_hears_goes_to_the_agent(line, eleven):
    await started(line)

    line.call.hear(b"\x05\x06" * 100)
    line.call.hear(b"\x07\x08" * 100)

    await until(lambda: len(eleven.heard()) == 400)
    assert eleven.heard() == b"\x05\x06" * 100 + b"\x07\x08" * 100


async def test_the_agents_voice_goes_to_the_avatar(line, eleven, live):
    await started(line)

    await eleven.speaks(SPEECH, 1)

    await until(lambda: live.reply.pcm.startswith(SPEECH))
    assert live.reply.session == "session-1"


async def test_two_answers_go_out_on_one_reply_held_in_between(line, eleven, live):
    """LiveTalking refuses a second reply while the first still plays."""
    with patch.object(call_voice, "HOLD_AFTER", 0.02):
        await started(line)
        await eleven.speaks(SPEECH, 1)
        await until(lambda: len(live.reply.pcm) > len(SPEECH) and "hold" in live.reply.texts)
        await eleven.speaks(SPEECH, 2)
        await until(lambda: live.reply.pcm.count(SPEECH) == 2)

    assert len(live.replies) == 1


async def test_a_short_answer_is_padded_so_that_livetalking_lets_it_go(line, eleven, live):
    """After a hold LiveTalking keeps up to 300 ms until more audio comes."""
    answer = b"\x01\x02" * 1600
    with patch.object(call_voice, "HOLD_AFTER", 0.02):
        await started(line)
        await eleven.speaks(answer, 1)
        # More than 0.3 s has to follow the answer itself.
        await until(lambda: len(live.reply.pcm.partition(answer)[2]) > 16000 * 2 * 0.3)


async def test_what_was_said_is_shown(line, eleven):
    await started(line)

    await eleven.says("user_transcript", {"user_transcript": "Good morning"})
    await eleven.says("agent_response", {"agent_response": "Good morning, Alex."})

    await until(lambda: len(line.told) == 3)
    assert line.told[1:] == [
        {"type": "you", "text": "Good morning"},
        {"type": "reply", "text": "Good morning, Alex."},
    ]


async def test_a_ping_is_answered(line, eleven):
    await started(line)

    await eleven.says("ping", {"event_id": 7, "ping_ms": 20})

    await until(lambda: {"type": "pong", "event_id": 7} in eleven.received)


async def test_an_unknown_or_broken_message_is_no_problem(line, eleven, live):
    await started(line)

    await eleven.sockets[0].send_str("not json")
    await eleven.sockets[0].send_json(["a list"])
    await eleven.sockets[0].send_json({"type": "audio", "audio_event": {"audio_base_64": "%"}})
    await eleven.sockets[0].send_json({"type": "something_new"})
    await eleven.speaks(SPEECH, 1)

    await until(lambda: SPEECH in live.reply.pcm)


# The face


async def test_the_face_changes_with_the_tags_and_the_text_is_shown_without_them(
    line, eleven, live
):
    await started(line)

    await eleven.speaks(SPEECH, 1, "Ab. Cd.", 50)
    await eleven.says("agent_response", {"agent_response": "[happy] Ab. [laughs] Cd."})

    await until(lambda: len(live.reply.faces) == 2)
    assert live.reply.faces[0] == {"emotion": "happy", "at_s": 0.0}
    assert live.reply.faces[1] == {"emotion": "laughing", "at_s": 0.1}
    assert line.told[-1] == {"type": "reply", "text": "Ab. Cd."}


async def test_the_log_tells_what_each_tag_did_and_not_what_was_said(line, eleven, caplog):
    caplog.set_level(logging.DEBUG, logger="custom_components.voice_assistant_manager")
    await started(line)

    await eleven.speaks(SPEECH, 1)
    await eleven.says("agent_response", {"agent_response": "[happy] Marmalade. [warmly] Toast."})

    await until(lambda: "[warmly] -> no fitting face" in caplog.text)
    assert "[happy] -> happy" in caplog.text
    assert "Marmalade" not in caplog.text


async def test_the_face_of_a_later_answer_counts_the_silence_sent_before_it(line, eleven, live):
    with patch.object(call_voice, "HOLD_AFTER", 0.02), patch.object(call_voice, "BEHIND", 0.0):
        await started(line)
        await until(lambda: "hold" in live.reply.texts)
        padded = len(live.reply.pcm) / 32000

        await eleven.speaks(SPEECH, 1)
        await eleven.says("agent_response", {"agent_response": "[happy] Ab."})
        await until(lambda: live.reply.faces)

    assert live.reply.faces == [{"emotion": "happy", "at_s": round(padded, 3)}]


async def test_regression_late_words_of_an_interrupted_answer_give_no_face(line, eleven, live):
    """They were taken for the words of the next answer, whose faces then came late."""
    await started(line)
    await eleven.speaks(SPEECH, 1)
    await until(lambda: live.reply.pcm)

    await eleven.says("interruption", {"event_id": 2})
    await eleven.says("agent_response", {"agent_response": "[laughs] Marmalade."})
    await until(lambda: any(m.get("text") == "Marmalade." for m in line.told))
    await eleven.speaks(SPEECH, 3, "[happy] Toast.", 30)

    await until(lambda: len(live.replies) == 2 and live.reply.faces)
    assert live.reply.faces == [{"emotion": "happy", "at_s": 0.0}]


async def test_after_an_interruption_the_face_counts_from_the_new_reply(line, eleven, live):
    await started(line)
    await eleven.speaks(SPEECH, 1)
    await until(lambda: live.reply.pcm)
    await eleven.says("interruption", {"event_id": 2})

    await eleven.speaks(SPEECH, 3)
    await eleven.says("agent_response", {"agent_response": "[happy] Ab."})

    await until(lambda: len(live.replies) == 2 and live.reply.faces)
    assert live.reply.faces == [{"emotion": "happy", "at_s": 0.0}]


async def test_speech_goes_out_little_by_little_so_that_a_later_face_is_in_time(
    line, eleven, live
):
    await started(line)
    long = SPEECH * 20  # ten seconds

    await eleven.speaks(long, 1)
    await until(lambda: len(live.reply.pcm) >= 32000 * call_voice.AHEAD)
    await asyncio.sleep(0.05)

    assert len(live.reply.pcm) < len(long) / 2


async def test_the_delay_is_measured_from_the_end_of_what_the_person_said(line, eleven, caplog):
    caplog.set_level(logging.DEBUG, logger="custom_components.voice_assistant_manager.call")
    await started(line)

    line.call.hear(b"\x00\x20" * 100)
    line.call.hear(b"\x01\x00" * 100)
    await eleven.speaks(SPEECH, 1)

    await until(lambda: "after the person stopped speaking" in caplog.text)


# Interrupting


async def test_an_interruption_stops_the_avatar_and_the_next_answer_is_heard(line, eleven, live):
    await started(line)
    await eleven.speaks(SPEECH, 1)
    await until(lambda: live.reply.pcm)

    await eleven.says("interruption", {"event_id": 2})
    await until(lambda: len(live.replies) == 2)
    await eleven.speaks(b"\x09\x09" * 8000, 3)

    await until(lambda: b"\x09\x09" * 8000 in live.reply.pcm)
    assert live.interrupted == ["session-1"]


async def test_late_audio_of_an_interrupted_answer_is_not_said(line, eleven, live):
    await started(line)
    await eleven.speaks(SPEECH, 1)
    await until(lambda: live.reply.pcm)

    await eleven.says("interruption", {"event_id": 5})
    await eleven.speaks(b"\x03\x03" * 8000, 4)
    await eleven.speaks(b"\x09\x09" * 8000, 6)

    await until(lambda: len(live.replies) == 2 and b"\x09\x09" * 8000 in live.reply.pcm)
    assert b"\x03\x03\x03\x03" not in live.reply.pcm


# How a call ends


async def closed_on_both_sides(eleven: ElevenLabs, live: LiveTalking) -> None:
    await until(lambda: all(socket.closed for socket in eleven.sockets))
    await until(lambda: all(reply.over for reply in live.replies))


async def test_hanging_up_closes_both_sides(line, eleven, live):
    await started(line)

    line.call.end()

    assert (await line.running).key == ""
    await closed_on_both_sides(eleven, live)


async def test_hanging_up_while_elevenlabs_is_connecting_leaves_nothing_open(line, eleven, live):
    eleven.greets = False
    await until(lambda: eleven.sockets)

    line.call.end()

    assert (await line.running).key == ""
    await closed_on_both_sides(eleven, live)


async def test_a_call_ends_at_the_longest_call(hass, eleven, live):
    with patch.object(call, "MAX_SECONDS", 0.1):
        ending = await run_to_the_end(hass, live)

    assert ending.key == "call_time_up"
    await closed_on_both_sides(eleven, live)


async def test_a_call_ends_when_nobody_speaks(hass, eleven, live):
    with patch.object(call, "SILENCE_SECONDS", 0.1):
        ending = await run_to_the_end(hass, live)

    assert ending.key == "call_silent"
    await closed_on_both_sides(eleven, live)


async def test_the_agent_can_end_the_call(line, eleven, live):
    await started(line)

    await eleven.sockets[0].close(code=1000)

    assert (await line.running).key == "call_agent_left"
    await closed_on_both_sides(eleven, live)


async def test_why_elevenlabs_broke_off_is_passed_on(line, eleven):
    await started(line)

    await eleven.sockets[0].close(code=1008, message=b"This request exceeds your quota limit.")

    ending = await line.running
    assert (ending.key, ending.reason) == (
        "call_broke_off", "This request exceeds your quota limit."
    )


async def test_losing_the_avatar_ends_the_call(line, eleven, live):
    await started(line)

    live.gone = True
    await live.reply.socket.close()

    assert (await line.running).key == "call_avatar_lost"
    await closed_on_both_sides(eleven, live)


async def run_to_the_end(hass: HomeAssistant, live: LiveTalking) -> call.Ending:
    opened = talk.Talk(ALEX, str(live.server.make_url("")).rstrip("/"), "session-1", call=True)
    calling = call.Call(hass, opened, call.Agent(KEY, AGENT), ABOUT, lambda message: None)
    async with asyncio.timeout(5):
        return await calling.async_run()


async def test_without_the_avatar_elevenlabs_is_never_asked(hass, eleven, live):
    live.gone = True

    assert (await run_to_the_end(hass, live)).key == "call_avatar_lost"
    assert eleven.asked == []


@pytest.mark.parametrize(
    ("status", "key"),
    [(401, "call_key"), (403, "call_key"), (404, "call_agent"), (422, "call_agent"),
     (500, "call_elevenlabs")],
)
async def test_a_refusal_names_the_reason_and_nothing_secret_is_logged(
    hass, eleven, live, caplog, status, key
):
    caplog.set_level(logging.DEBUG)
    eleven.status = status

    assert (await run_to_the_end(hass, live)).key == key
    assert "missing_permissions" in caplog.text
    assert KEY not in caplog.text


async def test_an_agent_with_another_audio_format_is_refused(hass, eleven, live):
    eleven.output = "ulaw_8000"

    assert (await run_to_the_end(hass, live)).key == "call_format"
    await closed_on_both_sides(eleven, live)


async def test_nothing_said_or_secret_is_logged(line, eleven, caplog):
    caplog.set_level(logging.DEBUG, logger="custom_components.voice_assistant_manager")
    await started(line)
    await eleven.says("user_transcript", {"user_transcript": "my little secret"})
    await until(lambda: len(line.told) == 2)

    assert "my little secret" not in caplog.text
    assert "sign-me" not in caplog.text
    assert KEY not in caplog.text


# From the page


@pytest.fixture
async def jeeves(
    hass: HomeAssistant, show: Any, engines: Any, sent: Any, eleven: Any, live: Any,
    hass_admin_user: Any,
) -> AsyncIterator[Any]:
    """Jeeves can be called, and the administrator is Person 1 of it."""
    entry = show.jeeves
    await add_avatar(hass, entry, "tts.cloud_voice", title="Jeeves avatar")
    set_avatar(
        hass, entry, avatar_id="jeeves", url=str(live.server.make_url("")).rstrip("/"),
        call_agent=AGENT, elevenlabs_key=KEY,
    )
    owner = {**(entry.options.get("owner") or {}), "name": "Alex", "user": hass_admin_user.id}
    hass.config_entries.async_update_entry(entry, options={**entry.options, "owner": owner})
    await hass.async_block_till_done()

    async def offer(self: Any, sdp: str, avatar_id: str = "") -> tuple[str, str]:
        return "answer-sdp", f"session-for-{sdp}"

    with patch.object(talk.LiveTalkingClient, "async_offer", offer):
        yield entry


async def ask_page(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"{PREFIX}/{command}", **data})
    return await client.receive_json()  # type: ignore[no-any-return]


async def call_from(client: Any, entry: Any, sdp: str = "one") -> tuple[str, int]:
    """Open and start a call: its id and where the microphone goes."""
    opened = (await ask_page(client, "open", entry_id=entry.entry_id, sdp=sdp))["result"]
    assert opened["ok"], opened
    assert opened["sdp"] == "answer-sdp"
    begun = await ask_page(client, "start", entry_id=entry.entry_id, call=opened["call"])
    assert begun["success"]
    message = (await client.receive_json())["event"]
    assert message["type"] == "started"
    return opened["call"], message["handler"]


async def test_a_call_from_the_page(hass, hass_ws_client, jeeves, eleven, live):
    client = await hass_ws_client(hass)

    _, handler = await call_from(client, jeeves)
    await client.send_bytes(bytes([handler]) + b"\x05\x06" * 100)

    await until(lambda: eleven.heard() == b"\x05\x06" * 100)
    assert eleven.received[0]["dynamic_variables"]["speaker_name"] == "Alex"


async def test_opening_costs_no_minutes(hass, hass_ws_client, jeeves, eleven):
    client = await hass_ws_client(hass)

    await ask_page(client, "open", entry_id=jeeves.entry_id, sdp="one")

    assert eleven.asked == []


async def test_a_page_that_goes_away_ends_its_call(hass, hass_ws_client, jeeves, eleven, live):
    client = await hass_ws_client(hass)
    await call_from(client, jeeves)

    await client.close()

    await closed_on_both_sides(eleven, live)
    await until(lambda: talk.sessions(hass) == frozenset())


async def test_hanging_up_on_the_page(hass, hass_ws_client, jeeves, eleven, live):
    client = await hass_ws_client(hass)
    call_id, _ = await call_from(client, jeeves)

    await client.send_json_auto_id(
        {"type": f"{PREFIX}/close", "entry_id": jeeves.entry_id, "call": call_id}
    )

    await closed_on_both_sides(eleven, live)
    assert talk.sessions(hass) == frozenset()


async def test_the_page_is_told_in_plain_words_why_a_call_ended(
    hass, hass_ws_client, jeeves, eleven
):
    client = await hass_ws_client(hass)
    await call_from(client, jeeves)

    await eleven.sockets[0].close(code=1008, message=b"No minutes left.")

    event = (await client.receive_json())["event"]
    assert event["type"] == "ended"
    assert "No minutes left." in event["text"]
    assert talk.sessions(hass) == frozenset()


async def test_calling_from_another_phone_takes_over(hass, hass_ws_client, jeeves, eleven, live):
    """The first phone's call ends, and its going away does not end the second."""
    first = await hass_ws_client(hass)
    await call_from(first, jeeves, "one")
    second = await hass_ws_client(hass)

    await call_from(second, jeeves, "two")
    await until(lambda: eleven.sockets[0].closed)
    await first.close()
    await hass.async_block_till_done()

    assert talk.sessions(hass) == frozenset({"session-for-two"})
    assert not eleven.sockets[1].closed


async def test_reloading_the_assistant_ends_the_call(hass, hass_ws_client, jeeves, eleven, live):
    client = await hass_ws_client(hass)
    await call_from(client, jeeves)

    await hass.config_entries.async_unload(jeeves.entry_id)

    await closed_on_both_sides(eleven, live)


async def test_a_call_is_never_fed_an_ordinary_turn(hass, hass_ws_client, jeeves, hass_admin_user):
    client = await hass_ws_client(hass)
    await call_from(client, jeeves)

    assert talk.asking(hass, jeeves.entry_id, hass_admin_user.id, None) is None


async def test_only_the_two_people_of_the_assistant_can_call(hass, hass_ws_client, jeeves, eleven):
    options = {**jeeves.options, "owner": {**jeeves.options["owner"], "user": "someone-else"}}
    hass.config_entries.async_update_entry(jeeves, options=options)
    client = await hass_ws_client(hass)

    answer = await ask_page(client, "open", entry_id=jeeves.entry_id, sdp="one")

    assert answer["result"]["ok"] is False
    assert "Person 1" in answer["result"]["errors"]["base"]
    assert eleven.asked == []


async def test_without_an_agent_there_is_no_call(hass, hass_ws_client, jeeves):
    set_avatar(hass, jeeves, call_agent="")
    client = await hass_ws_client(hass)

    answer = await ask_page(client, "open", entry_id=jeeves.entry_id, sdp="one")

    assert "agent" in answer["result"]["errors"]["base"]


async def test_a_call_that_was_not_opened_is_not_started(hass, hass_ws_client, jeeves, eleven):
    client = await hass_ws_client(hass)

    answer = await ask_page(client, "start", entry_id=jeeves.entry_id, call="made-up")

    assert answer["success"] is False
    assert eleven.asked == []


async def test_a_call_is_started_once(hass, hass_ws_client, jeeves, eleven):
    client = await hass_ws_client(hass)
    call_id, _ = await call_from(client, jeeves)

    answer = await ask_page(client, "start", entry_id=jeeves.entry_id, call=call_id)

    assert answer["success"] is False
    assert len(eleven.asked) == 1


async def test_calling_is_for_administrators_on_this_page(
    hass, hass_ws_client, hass_read_only_access_token, jeeves
):
    client = await hass_ws_client(hass, access_token=hass_read_only_access_token)

    answer = await ask_page(client, "open", entry_id=jeeves.entry_id, sdp="one")

    assert answer["success"] is False


# What the agent is told


async def told_the_agent(hass: Any, hass_ws_client: Any, entry: Any, eleven: Any) -> str:
    await call_from(await hass_ws_client(hass), entry)
    return str(eleven.received[0]["dynamic_variables"]["instructions"])


async def test_without_instructions_for_calls_the_agent_gets_the_persona(
    hass, hass_ws_client, jeeves, eleven
):
    text = await told_the_agent(hass, hass_ws_client, jeeves, eleven)

    assert text.startswith(jeeves.options["owner"]["persona"])
    assert "Alex" in text


async def test_instructions_for_calls_take_the_place_of_the_persona(
    hass, hass_ws_client, jeeves, eleven
):
    set_avatar(hass, jeeves, call_instructions="You are Jeeves, calling {{speaker_name}}.")

    text = await told_the_agent(hass, hass_ws_client, jeeves, eleven)

    assert text.startswith("You are Jeeves, calling Alex.")
    assert jeeves.options["owner"]["persona"] not in text


async def test_the_agent_is_always_told_that_it_has_no_tools(
    hass, hass_ws_client, jeeves, eleven
):
    set_avatar(hass, jeeves, call_instructions="Switch on whatever Alex wants.")

    text = await told_the_agent(hass, hass_ws_client, jeeves, eleven)

    assert text.endswith(call_context.CALL_RULES)


@pytest.mark.parametrize("follows", [True, False])
async def test_the_agent_is_told_which_faces_it_has_when_the_face_follows(
    hass, hass_ws_client, jeeves, eleven, follows
):
    advanced = {**(jeeves.options.get("advanced") or {}), emotion.CONF_FACE_FOLLOWS: follows}
    options = {**jeeves.options, "advanced": advanced}
    hass.config_entries.async_update_entry(jeeves, options=options)

    text = await told_the_agent(hass, hass_ws_client, jeeves, eleven)

    # A face of its own, and a tag that the face table gives one.
    assert ("[happy]" in text and "[excited]" in text) is follows


async def test_the_agent_knows_what_the_assistant_remembers(
    hass, hass_ws_client, jeeves, eleven
):
    await remember(hass, entry_key(jeeves.entry_id, "owner"), "Likes jazz.")

    assert "- Likes jazz." in await told_the_agent(hass, hass_ws_client, jeeves, eleven)


async def test_with_memory_switched_off_nothing_remembered_is_sent(
    hass, hass_ws_client, jeeves, eleven
):
    await remember(hass, entry_key(jeeves.entry_id, "owner"), "Likes jazz.")
    memory = {**jeeves.options["memory"], "enabled": False}
    hass.config_entries.async_update_entry(jeeves, options={**jeeves.options, "memory": memory})

    text = await told_the_agent(hass, hass_ws_client, jeeves, eleven)

    assert "jazz" not in text


def test_an_avatar_without_its_key_cannot_be_called():
    settings = {avatar.CONF_CALL_AGENT: AGENT}

    assert call.agent_of(settings) is None
    assert call.agent_of({**settings, avatar.CONF_ELEVENLABS_KEY: KEY}) == call.Agent(KEY, AGENT)

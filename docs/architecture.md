# Architecture

Part of the Voice Assistant Manager documentation. Back to the [README](../README.md).

This page shows how Voice Assistant Manager is put together: every part, what flows between them, and exactly what each part outside the integration has to provide. It is the page to read before you install anything, and the page to give to whoever, or whatever, helps you set it up.

> [!IMPORTANT]
> **This is a developer-level project, not a consumer product.** It is in beta, it is built around one household's hardware, and nothing about it is plug and play. A working setup is several projects wired together: satellites that can tell voices apart, helpers and automations in Home Assistant, one to four conversation agents, scripts for reminders, and for an avatar a GPU server that renders it. You will read logs, edit YAML and look at entity ids. Plan for an evening for the basics and for days, not hours, for everything with an avatar.
>
> You should already be comfortable with Home Assistant's voice assistant pipelines, entities and device ids, automations, scripts and templates, and the Home Assistant log. For an avatar, add Docker, a GPU and WebRTC to that list. If you are not, an AI coding agent can carry much of it: see [Setting up with an AI agent](#setting-up-with-an-ai-agent).

## Contents

- [The whole picture](#the-whole-picture)
- [What is yours and what is the integration's](#what-is-yours-and-what-is-the-integrations)
- [One turn, step by step](#one-turn-step-by-step)
- [What each part must provide](#what-each-part-must-provide)
  - [A satellite](#a-satellite)
  - [Who is speaking](#who-is-speaking)
  - [Conversation agents](#conversation-agents)
  - [Reminders and calendars](#reminders-and-calendars)
  - [An agent that looks at photos](#an-agent-that-looks-at-photos)
  - [Speakers](#speakers)
  - [An avatar renderer](#an-avatar-renderer)
  - [A satellite that shows the avatar](#a-satellite-that-shows-the-avatar)
- [What each feature needs](#what-each-feature-needs)
- [Mapping your own devices](#mapping-your-own-devices)
- [Inside the integration](#inside-the-integration)
- [A sensible order to build it in](#a-sensible-order-to-build-it-in)
- [Setting up with an AI agent](#setting-up-with-an-ai-agent)

## The whole picture

Voice Assistant Manager is a Home Assistant custom integration. Each **assistant** you add is a conversation agent that sits between Home Assistant's voice pipeline and a conversation agent of your own. Around that core sit optional features, each with its own needs.

The grey boxes are yours to provide. The examples in brackets are what this project was built and tested on; anything that meets the same requirements can take their place.

```mermaid
flowchart TD
    phone["Phone app<br/>or browser"]
    sat["Satellite<br/>(EchoLocal, LANovo)"]
    pipeline["Home Assistant voice pipeline<br/>wake word, speech-to-text, text-to-speech"]
    helper["Helper per satellite:<br/>who is speaking"]

    phone -- "text or audio" --> pipeline
    sat -- "audio" --> pipeline
    sat -. "voice match" .-> helper

    subgraph vam["Voice Assistant Manager"]
        router["Assistant<br/>(a conversation agent)"]
        features["Memory, reminders, calendars,<br/>favorites, chat show"]
        avatartts["Avatar voice<br/>(a text-to-speech entity)"]
        router --> features
        router -- "the reply, to be spoken" --> avatartts
    end

    pipeline -- "request" --> router
    helper -- "role" --> router

    agents["Your conversation agents<br/>main, refusal, memory, announcement"]
    scripts["Your scripts, automations<br/>and calendars"]
    speaker["Media players<br/>(Music Assistant, cast devices)"]
    engine["Your text-to-speech engine<br/>(ElevenLabs, Piper, ...)"]
    renderer["Avatar renderer<br/>(LiveTalking)"]
    screen["A screen<br/>satellite display, cast device, the page"]

    router -- "known person: main agent<br/>unknown voice: an agent without tools" --> agents
    features --> scripts
    features --> speaker
    avatartts -- "text" --> engine
    avatartts -- "speech" --> renderer
    renderer -- "video and sound" --> screen

    classDef yours fill:#eee,stroke:#888,color:#000
    class sat,phone,helper,pipeline,agents,scripts,speaker,engine,renderer,screen yours
```

It reads from top to bottom: requests come in at the top, and what is said, played or shown goes out at the bottom. A satellite is at both ends, since it listens and speaks; so is the Voice Manager page when you talk to the avatar on it. The reply goes back through the voice pipeline, which is what asks the avatar voice to speak it. Left out for clarity: the two pages (Voice Manager and My assistant), which only read and change the integration's settings and lists.

Three things to take from it:

- **The integration does not hear, recognise or speak.** Home Assistant's pipeline does the wake word, the speech-to-text and the text-to-speech. Your satellite does the voice match. The integration decides what to do with a request once it knows who asked.
- **Everything optional hangs off the core.** An assistant with two personas and a refusal for strangers needs only the top half. Reminders, calendars, favorites, the chat show and the avatar each add their own requirements, listed under [What each feature needs](#what-each-feature-needs).
- **The avatar is a second system.** It has its own server, its own network path to the screen, and its own firmware requirements on the satellite. Leave it for last.

## What is yours and what is the integration's

| The integration does | You provide |
| --- | --- |
| Works out who is speaking from a helper or the logged-in user, and refuses when it cannot tell | Speaker recognition on the satellite, and whatever writes its result into the helper |
| Adds a persona per person, keeps people's conversations apart, turns unknown voices away without calling the main agent | The main agent, with its prompt and tools; optionally a refusal agent without tools |
| Decides what is worth remembering and stores the facts | A cheap agent without tools to judge it |
| Tells the main agent how to set, cancel and look up reminders; checks that it really did; writes the spoken line in the assistant's style | The reminder calendars, the three scripts, the automation that notices a due reminder, and the script that speaks it |
| Watches calendars, writes the line for a due event, starts your script | The calendars and the script that speaks |
| Stores favorites, plays one by name, offers tools to the main agent | The media players, and Music Assistant if you want to search |
| Runs a chat between two assistants and speaks it on a speaker | The speaker, and an agent without tools per assistant |
| Passes the assistant's speech to an avatar renderer, tells it the emotion, opens sessions for the pages | The renderer, its avatars, a text-to-speech engine, and a screen that can show the stream |
| Two pages for settings and for each person's own things, and a setup guide | A browser from 2021 or later |

The integration never changes your Home Assistant configuration by itself. The setup guide and the Overview offer buttons that create a helper, an automation or a pipeline copy, each after one click that says what it will do. Two things it does write by itself: on satellites with avatar mode a small, fixed set of entities (see [A satellite that shows the avatar](#a-satellite-that-shows-the-avatar)), and, where a satellite has one, the select that chooses the character for its next announcement.

## One turn, step by step

This is what happens between "someone said something" and "the assistant answers". The code is `PersonaRouter` in `conversation.py`; who is speaking is decided in `voice_identity.py` and `speaker.py`.

```mermaid
flowchart TD
    start(["A request reaches the assistant"]) --> handoff{"Started by another<br/>assistant's wake word?"}
    handoff -- yes --> other(["Handed to that assistant"])
    handoff -- no --> long{"Over 2000 characters?"}
    long -- yes --> toolong(["Refused: too long"])
    long -- no --> who["Who is speaking?"]
    who --> chat{"A chat show is running<br/>on this satellite?"}
    chat -- yes --> join(["The turn joins the chat,<br/>stops it, or is ignored"])
    chat -- no --> known{"Known?"}
    known -- "cannot tell" --> refuse1(["Refused: can't tell who is speaking"])
    known -- "unknown voice" --> stranger["Refusal agent without tools,<br/>or a fixed line"]
    stranger --> gone(["Reply; exchange removed from history"])
    known -- "Person 1 or 2" --> fresh["Empty the history if another<br/>person spoke here before"]
    fresh --> fav{"'Play' and a<br/>favorite's name?"}
    fav -- yes --> played(["Favorite played"])
    fav -- no --> builtin{"A built-in Home<br/>Assistant command?"}
    builtin -- yes --> done1(["Command carried out"])
    builtin -- no --> main["Main agent, with persona,<br/>memory and reminder rules"]
    main --> check{"Says it did something<br/>no tool did?"}
    check -- yes --> retry["Asked once more;<br/>then an honest refusal"]
    check -- no --> reply(["Reply"])
    retry --> reply
    reply -.-> mem["Afterwards: the memory agent<br/>looks at the exchange"]
```

The same turn, with the parts that take part in it:

```mermaid
sequenceDiagram
    participant S as Satellite
    participant P as HA pipeline
    participant V as Assistant
    participant H as Helper
    participant M as Main agent
    participant T as Text-to-speech

    S->>P: wake word, then audio
    S-->>H: voice match (through your automation)
    P->>V: text, device id, no user
    V->>H: read the role, waiting for this turn's match
    H-->>V: owner, partner or stranger
    V->>M: text with the person's name, persona, memory
    M-->>V: reply (tool calls happen here)
    V-->>P: reply, checked, without its tags
    P->>T: reply text
    T-->>S: speech
    Note over V: afterwards, the memory agent may save a fact
```

What decides the branch at "Known?":

- **A request with a logged-in user** (phone app, browser, anything typed) goes by that user alone. The helper is never read for it.
- **A voice request from a satellite** carries no user and is decided by the satellite's helper, and only by a value written for this turn. See [Who is speaking](#who-is-speaking).
- **Anything else** (no user, no helper) is whoever "A device without speaker recognition is" says. A new assistant proposes an unknown voice.

Two details the chart leaves out: a favorite that is found but whose speaker cannot be worked out skips the built-in commands and goes to the main agent, as does the answer to a question the assistant asked; and while a chat show plays, an unknown voice on another satellite gets no answer at all.

## What each part must provide

Each section says what the integration reads and writes, what is required and what is optional, and what the tested setup uses. Entity ids are examples; where the integration finds something by a fixed name, that name is given.

### A satellite

The least a device needs to be used at all:

| Requirement | Why |
| --- | --- |
| An `assist_satellite` entity on a Home Assistant device | The request carries that device's id, which names the helper and finds the device's other entities. |
| A voice assistant pipeline whose **conversation agent** is the assistant, with **Prefer handling commands locally** off | Otherwise Home Assistant runs its own commands before the assistant is asked, for anyone. |
| Requests sent with the device id and **without** a Home Assistant user | A request with a user is judged by that user, not by voice. Home Assistant's own pipelines do this. |
| The entity goes to the state `listening` when a turn starts | This is how the integration knows which voice match belongs to which turn (a "Last wake word" sensor marks it too). Without either, the device still works, but a match up to about half a minute old is believed. |

Any satellite Home Assistant supports meets these: ESPHome voice devices, the Voice Preview Edition, Wyoming satellites. What they do not all have is the next part.

Optional, and found by these names:

| Entity on the satellite's device | Found by | Used for |
| --- | --- | --- |
| A "Last wake word" sensor | The firmware's name `Last wake word` (ESPHome), or an entity id ending in `_last_wake_word` | Marking a new turn; handing a request to the right assistant when [two wake words](multiple-assistants.md#two-wake-words-on-one-satellite) share a satellite |
| A pipeline select per wake word | Home Assistant's own pipeline selects of a satellite (translation key `pipeline`, then `pipeline_n`); the unique id ending in `-pipeline`, `-pipeline_2`, … gives the number of the wake word | Knowing which assistant each wake word uses: the setup guide, avatar mode, showing who speaks, the hand-off |
| A select per wake word that shows its phrase | A unique id ending in `-wake_word`, `-wake_word_2`, … | The hand-off only |
| A select for the next announcement's character | An entity id ending in `_next_announcement_assistant`, with the options `Default`, `Assistant 1`, `Assistant 2` | [Showing who speaks](chat-show.md#showing-who-speaks) |
| For a chat show: announce, and optionally start conversation | The entity's supported features | Speaking the lines; letting people join in |

> **Tested on:** Amazon Echo devices running [EchoLocal](https://github.com/ygelfand/echolocal) and Lenovo smart displays running [LANovo](https://github.com/ygelfand/LANovo). Both build on the same firmware library and are discovered by Home Assistant as ESPHome devices. They have all of the above.

### Who is speaking

The integration does no speaker recognition. It reads one text helper per satellite:

```
input_text.voice_speaker_<device id of the satellite>
```

**The contract.** For every turn, something must write one of these values into that helper, after the satellite started listening for the turn. The assistant waits for it until "The voice match arrives within" has passed since that start (6 seconds unless you change it); during a longer request it has usually arrived before the assistant is even asked:

| Value | Meaning |
| --- | --- |
| `owner` | Person 1 |
| `partner` (or `wife`) | Person 2 |
| `stranger` | Anybody else |
| `pending` | The match is on its way: wait for it |

Only the helper's state and the time it was written are read. A value from before the turn started is not believed, so a helper that is not kept up to date makes the satellite refuse, never answer as the last person. The one exception is the answer to a question the assistant just asked, which keeps its person for a minute.

```mermaid
sequenceDiagram
    participant S as Satellite
    participant A as Your automation
    participant H as Helper
    participant V as Assistant

    S->>A: starts listening
    A->>H: pending
    S->>A: voice match and score
    A->>H: owner, partner or stranger
    Note over V: the request arrives when the person stops speaking
    V->>H: is there a value written for this turn?
    alt written in time
        H-->>V: the role
    else still pending, or old
        V->>V: wait until the time is up, then refuse
    end
```

**What writes the helper is up to you.** The integration only needs the four words. Three ways to get there:

| Your satellite has | How to map it |
| --- | --- |
| A "last speaker" sensor (a name) and a "last speaker score" sensor, with entity ids ending in `_last_speaker` and `_last_speaker_score` | The setup guide writes the automation for you. [`examples/speaker_tracking_automation.yaml`](../examples/speaker_tracking_automation.yaml) is the same automation to adapt by hand. |
| Speaker recognition that reports another way (an event, an MQTT topic, an attribute, an add-on) | Write your own automation: `pending` when the satellite starts listening, then the role when the result arrives. Compare the recognised name with your two people yourself. |
| No speaker recognition | Leave out the helper. Every voice request from that satellite is then whoever "A device without speaker recognition is" says: one person, or an unknown voice. Typed requests still go by the logged-in user. |

Optional: a sensor on the satellite's device whose entity id ends in `_last_speaker_score`, with a number as its state, gives the "you sound familiar, say it again" reply for a voice that almost matched.

> **Tested on:** EchoLocal's voice match, which provides both sensors about five seconds after the wake word.

### Conversation agents

Up to four, all of them ordinary Home Assistant conversation agents of any integration (looking at photos needs something else, an [AI Task](#an-agent-that-looks-at-photos)):

| Agent | Needed for | Must | Must not |
| --- | --- | --- | --- |
| Main agent | Everything | Answer Person 1 and Person 2, with whatever tools you give it. To use reminders and favorites it needs the scripts exposed and the Voice Assistant Manager tools switched on next to Assist. | Be one of the assistants (this one is not checked for you) |
| Refusal agent | Refusals written by an AI (fixed lines need none) | Exist | Have any tools, be the main agent, or be an assistant |
| Memory agent | Memory | Answer with JSON; a cheap model does | The same |
| Announcement agent | Spoken reminders, calendar lines, the chat show | Write a line or two in character | The same |

The three agents without tools are checked when you save and again before every use, from what their integration reports about them. An agent that could control the home is refused, and the feature falls back: fixed lines for a refusal, nothing new remembered, an empty line that your script replaces with plain text. A chat show does not start. Give them no tool providers yourself; the check is a safety net.

The false-confirmation checks need the main agent to write its tool calls to Home Assistant's conversation history, as Home Assistant's own LLM integrations do.

### Reminders and calendars

The integration stores no reminders and speaks none. It stands between the main agent and things you build.

```mermaid
sequenceDiagram
    participant P as Person
    participant V as Assistant
    participant M as Main agent
    participant C as script.create_reminder
    participant K as Reminder calendar
    participant A as Your automation
    participant N as Your announce script
    participant S as Satellite

    P->>V: "Remind me at 5 to call the plumber"
    V->>M: with the reminder rules and who is speaking
    M->>C: title, for_whom, assistant, at_time
    C->>K: an event
    C-->>M: status ok
    M-->>V: "Done, 5 pm."
    V->>V: check that the tool really returned ok
    Note over K,A: later, when the event is due
    A->>N: the reminder
    N->>V: compose_announcement
    V-->>N: one line in the assistant's style
    N->>S: assist_satellite.announce
```

**What you provide:**

| Part | Contract |
| --- | --- |
| `script.create_reminder`, exposed to Assist | Takes `for_whom` (a person's lower-case name, or `household`) and `assistant` (the [assistant name](reminders.md#assistant-names)); returns a response with `status` `ok` or `error`, and on an error a `message`. |
| `script.cancel_reminder` and `script.list_reminders`, exposed to Assist | Optional. The same `status`. They use this integration's `cancel_reminder_event` and `list_reminder_events` actions. |
| Calendars that hold the reminders | Any calendar that can create events; deleting needs one that can delete. Local Calendar does both. |
| An automation that notices a due reminder, and a script that speaks it | Entirely yours. Where a person is, quiet hours and which satellite speaks are decided here. |
| For calendar announcements: a script | Started with `owner`, `title`, `line`, `assistant`, `calendar`, `start`, `end`, `all_day`, `kind`. It speaks `line`. The event `voice_assistant_manager_calendar_due` carries the same data. |

**What the integration offers your scripts:** the actions `compose_announcement` and `prepare_announcement` (administrators and automations only), `create_reminder_event`, `cancel_reminder_event` and `list_reminder_events`. [Reminders](reminders.md) and [Calendar announcements](calendars.md) describe them, and [`examples/`](../examples/) has a working script for each.

### An agent that looks at photos

Optional, for [showing the avatar a photo](avatar.md#showing-it-a-photo) in a talk. Home Assistant's conversation agents take no pictures, so this is a separate part:

| Requirement | Why |
| --- | --- |
| An `ai_task` entity that generates data and takes attachments (its supported features include 1 and 2) | The integration calls Home Assistant's `ai_task.async_generate_data` with the photo attached and the person's question, and reads back plain text. An entity without the attachments feature is refused by Home Assistant itself. |
| A model behind it that really sees images | An entity can declare attachments and still not pass them on. The **Test with a picture** button finds that out. |
| An answer within 10 seconds | After that the turn goes on without the photo. A [chat show about a photo](chat-show.md#a-chat-about-a-photo) waits 30 seconds and does not start without it. |

The photo reaches AI Task as a media reference: the integration is a media source that serves the one photo of the turn under a one-time token, from memory. The main agent only ever gets text, so it needs nothing for this.

> **Tested on:** an AI Task of an OpenAI-compatible integration, on a Gemini Flash model. Home Assistant's own Google Gemini and OpenAI integrations offer AI Tasks that take attachments as well.

### Speakers

| Feature | Needs |
| --- | --- |
| A favorite with a stream address | Any `media_player` that can play an `http(s)` address with `media_player.play_media`. |
| A favorite found in Music Assistant | A Music Assistant player (`music_assistant.play_media`), and Music Assistant's search action for finding and saving by name. |
| Which speaker belongs to a satellite | The one you choose per satellite under **Voice Manager > Favorites > Speakers**. Otherwise a Music Assistant player on the satellite's own Home Assistant device; then the Music Assistant speaker on a device named like the satellite's, or the only one in its area (Music Assistant gives its players devices of their own); then any media player on the satellite's device. |
| A chat show on a satellite | `assist_satellite.announce`; `start_conversation` as well if people are to join in. |
| A chat show on a media player | `media_player.play_media`, and the state `playing` while it plays. |
| A chat show with avatars on a TV | A Google Cast media player, Home Assistant reachable over https, and an [avatar renderer](#an-avatar-renderer). |

### An avatar renderer

The renderer turns speech into a talking face and sends it to a screen as a WebRTC stream. The integration talks to it over plain HTTP and one WebSocket, at the address you enter, with no authentication.

```mermaid
flowchart LR
    reply["Reply text"] --> avtts["Avatar voice<br/>(tts entity)"]
    avtts --> engine["Your text-to-speech engine"]
    engine -- "audio" --> avtts
    avtts -- "audio, unchanged" --> sat["Satellite or media player"]
    avtts -- "1 - copy of the finished clip" --> renderer["Avatar renderer"]
    avtts -- "2 - audio as it is made" --> renderer
    vam["Assistant"] -- "emotion of the reply" --> renderer
    renderer -- "WebRTC: video and sound" --> viewer["Viewer:<br/>satellite screen, cast device,<br/>Voice Manager page, renderer's own page"]
    viewer -. "offer and answer, through Home Assistant<br/>for the pages and the cast device" .-> renderer
```

Speech reaches it in two ways: as a copy of a finished clip, or as audio while it is still being made. Each feature uses its own few calls, so a renderer only needs the ones for the features you want. The three steps are named level 1 to 3 elsewhere on this page:

| Level | Feature | The integration calls | The viewer calls |
| --- | --- | --- | --- |
| 1 | **Copy.** The renderer's own web page, or any viewer you open, lip-syncs to each finished clip. The satellite speaks as before. | `GET /api/admin/sessions`, `POST /interrupt_talk`, `POST /humanaudio` | Whatever the renderer's page uses |
| 1 | **A satellite shows the avatar,** without streaming | Nothing | `POST /offer` and `POST /humanaudio`, from the device itself |
| 2 | **Chat show on a cast device or on This device** | `POST /offer`, `POST /interrupt_talk`, `POST /humanaudio`, `POST /is_speaking` | Nothing: the offer goes through Home Assistant |
| 3 | **Replies streamed to a satellite** | WebSocket `/stream_audio` | `POST /offer`, from the device itself |
| 3 | **Talk on the Voice Manager page** | `POST /offer`, WebSocket `/stream_audio` | Nothing |

The copy is tried after every clip whatever else is in use; a renderer that does not answer it only costs a warning in the log.

The interface in full. A renderer other than LiveTalking has to answer these the same way, or sit behind a small adapter that does:

| Call | The integration sends | It expects back |
| --- | --- | --- |
| `GET /api/admin/sessions` | Nothing | JSON `{"code": 0, "data": {"sessions": [{"sessionid": …, "avatar_id": …}]}}`. `avatar_id` is optional. |
| `POST /interrupt_talk` | JSON `{"sessionid": "…"}` | Any status below 400 |
| `POST /humanaudio` | A form with `sessionid`, the audio as `file` (WAV, MP3, FLAC, OGG or AAC), and for a chat stage line an `emotion` | Any status below 400 |
| `POST /offer` | JSON `{"sdp": "…", "type": "offer", "avatar": "…"}`: a complete WebRTC offer that only receives video and audio. `avatar` only when an avatar id is set. | JSON `{"sdp": "…", "type": "answer", "sessionid": …}` |
| `POST /is_speaking` | JSON `{"sessionid": "…"}` | JSON `{"code": 0, "data": true or false}` |
| `POST /set_emotion` (optional) | JSON `{"avatar_id": "…", "emotion": "happy"}`. Only sent for an avatar that has an avatar id. | Any status below 400. A 404 is fine: the face stays neutral. |
| WebSocket `/stream_audio?sessionid=…&reply_id=…` | Binary frames of 16 kHz mono 16-bit PCM, 100 ms at most each; the text messages `{"type": "hold"}` while no audio is coming (before the first audio, or in a pause) and `{"type": "end"}` when it is done | The text message `{"type": "ready"}` within 0.3 seconds, or the reply is not streamed. It may send `{"type": "cancelled"}` when the viewer interrupted. |

Other things the integration relies on:

- **Sessions.** A session starts with an offer and ends when its viewer disconnects. The integration never closes one. It counts the ones it knows of, and before a stage or a talk opens also the ones LiveTalking itself reports (`/api/admin/sessions`), against the number set as **Sessions the avatar server allows** on the Voice Manager page, 4 unless changed: see [How many sessions the server allows](avatar.md#how-many-sessions-the-server-allows).
- **Media goes direct.** Only the offer and the answer pass through Home Assistant. Video and sound flow straight from the renderer to the viewing device, so that device must be able to reach the renderer on your network.
- **Emotions.** The emotion set with `/set_emotion` applies to the next speech of that avatar id. The renderer needs its own animation per emotion, or it shows neutral.
- **Home Assistant needs ffmpeg** for streaming (level 3), to decode the engine's audio to PCM.
- **A text-to-speech engine** of your choice makes the speech. One that streams its audio is what makes streaming to the avatar worth having.

> **Tested on:** [LiveTalking](https://github.com/lipku/LiveTalking) for the copy and the chat show. `/stream_audio`, `/set_emotion` and the `emotion` field of `/humanaudio` are additions in [the author's fork](https://github.com/rodavrow/LiveTalking), on its `fork` branch. Running it takes a GPU, a prepared avatar per assistant, and patience.

[Avatar](avatar.md) describes the feature itself, and [What LiveTalking receives](avatar.md#what-livetalking-receives) what leaves Home Assistant.

### A satellite that shows the avatar

A screen can show the avatar in two ways. Any device with a browser can open the renderer's own page (the copy, above). For a satellite to show the avatar by itself, as its own face, its firmware needs **avatar mode**, and the integration then configures it.

It looks for these entities per wake word, on a sub-device of the satellite whose own name ends in `assistant 1`, `assistant 2`, … They are found by the names the firmware gives them, not by entity id:

| Entity (firmware name) | The integration | Needed |
| --- | --- | --- |
| switch **Avatar mode** | Turns it on for a wake word whose assistant has an avatar that is on, and off for one whose assistant is one of these without an avatar. A wake word that uses some other agent is left alone, unless this integration switched its avatar mode on. | Required |
| text **Avatar URL** | Writes the renderer's address | Required |
| text **Avatar ID** | Writes the avatar to ask the renderer for | Optional; without an avatar id no emotion is sent |
| select **Avatar connection** | Writes `Always connected` or `Connect when woken` (always connected only for the satellites chosen under "Always connected on", when some are); holds it at always connected during a chat show | Optional |
| sensor **Avatar session** | Reads the device's session id at the renderer | Needed for streaming, and to keep the copy of a clip away from the device's own session |
| sensor **Avatar state** | Reads `off`, `connecting`, `connected` or `failed`, to wait for a chat's avatars | Optional |
| switch **Avatar fed by Home Assistant** | Turns it on when replies are streamed: the device then takes its speech from the session instead of uploading the clip itself | Needed for streaming |

And on the satellite's main device, optionally a switch **Avatar hold**, which keeps the avatar on screen between the lines of a chat show.

Newer firmware also has a switch **Avatar fill screen** on the main device. The integration never writes it: you turn it on yourself in Home Assistant. A satellite shows the whole picture by default, which leaves a strip above and below a 16:9 avatar on a 16:10 screen such as an Echo Show 8. With the switch on, an avatar shown across the screen is scaled to cover it and cropped at the left and right edges.

What the firmware has to do with them:

- With avatar mode on, open a WebRTC session at the address (`/offer`), show its video and play its sound in place of the device's own speech, and report the session id.
- Without **Avatar fed by Home Assistant**: when a reply's audio arrives, upload it to its own session (`/humanaudio`).
- With it: wait for the reply to arrive through the session, and fall back to the normal audio when the renderer says no reply is open.
- Fall back to normal speech whenever the renderer cannot be reached. The integration never leaves a turn silent, and expects the same of the device.

Satellites without these entities are never touched.

> **Tested on:** the avatar-mode branches of the author's forks of [EchoLocal](https://github.com/rodavrow/echolocal) and [LANovo](https://github.com/rodavrow/LANovo), for displays with a screen. No other firmware is known to have avatar mode; a device without it can still show the avatar through a browser or a cast device.

## What each feature needs

| Feature | Satellite | Who is speaking | Agents | Yours to build | Other |
| --- | --- | --- | --- | --- | --- |
| Personas and refusals | Any | Helper, or logged-in user | Main; refusal agent optional | The tracking automation | |
| Near-miss reply | Any | Plus a score sensor | As above | | |
| Memory | Any | As above | Plus memory agent | | |
| Reminders | Any | As above | Plus announcement agent for the spoken line | Scripts, calendars, the automation that speaks | |
| Calendar announcements | None needed | None needed | Announcement agent | The script that speaks | |
| Favorites | Any, or the phone with a named speaker | Person 1 or 2 only | Main, with the tools switched on | | A media player; Music Assistant to search |
| Chat show | Announce; start conversation to join in. Or a media player. | Only to join in | Announcement agent per assistant | | |
| Showing who speaks | The character select | | | | |
| Two wake words, one satellite | Last wake word sensor, wake-word and pipeline selects | | | | |
| My assistant page | None | Each person's Home Assistant user | | | |
| Avatar, as a copy | Any | | | | The renderer's copy calls, a text-to-speech engine |
| Chat show with avatars | A cast device, or the page | | As for a chat show | | The renderer's chat show calls, https for cast |
| Satellite shows the avatar | Avatar mode in the firmware | | | | A renderer with `/offer` and `/humanaudio`; `/stream_audio` to stream |
| Talk on the page | None | A logged-in administrator on the Voice Manager page (answered as Person 1 or 2 only when that is their user), or Person 1 or 2 on My assistant | Main | A pipeline with speech-to-text and the avatar voice | A renderer with `/offer` and `/stream_audio`, ffmpeg, https or the app |
| Showing a photo in a talk | None | As for a talk | Main, plus an AI Task that takes pictures | | A phone or browser with a camera, or a picture to choose |

## Mapping your own devices

The names above are what the tested firmware happens to use. When your devices differ, there are three places to adapt, in order of effort:

1. **In Home Assistant, with helpers and automations.** This covers who is speaking completely: whatever your recognition reports, an automation can turn it into the four words in the helper. It also covers everything about reminders and calendars, which are your scripts anyway.
2. **With a template or adapter entity.** Where the integration looks for an entity by the end of its entity id (`_last_speaker_score`, `_last_wake_word`, `_next_announcement_assistant`), an entity of your own with that ending on the satellite's device does the job. A template sensor can be attached to a device.
3. **In the device or the renderer.** Where the integration looks for firmware names (the avatar entities) or calls an HTTP interface (the renderer), there is no setting to remap them. The device or renderer has to offer them, directly or through an adapter you write. This is real development work.

Questions to answer for your own setup before you start:

- Does my satellite report who spoke? Where: a sensor, an event, something else? How long after the wake word?
- Does it go to `listening` in Home Assistant at the start of a turn? (Check the `assist_satellite` entity in Developer tools while you speak.)
- Which pipeline does each wake word use, and can Home Assistant see that as a select?
- Which media player is its speaker, and is that the same device in Home Assistant?
- For an avatar: can the screen I want to use reach the renderer directly? Does my renderer have the calls of the level I need?

## Inside the integration

For anyone changing the code. One config entry is one assistant; its avatars are subentries. Things that belong to no single assistant (the pages, the actions, the stores) are set up once.

```mermaid
flowchart TD
    subgraph turn["A turn"]
        conv["conversation.py<br/>PersonaRouter"]
        voice["voice_identity.py, speaker.py<br/>listening.py, wake_handoff.py"]
        checks["reply_checks.py, reminders.py"]
        emo["emotion.py"]
    end
    subgraph feat["Features"]
        mem["memory*.py"]
        rem["reminder_actions.py<br/>reminder_search.py, recurring.py"]
        ann["announce.py<br/>announcement_look.py"]
        cal["calendar_watch.py, calendars.py"]
        favs["favorites*.py"]
        chat["chat_show.py, chat_text.py"]
    end
    subgraph av["Avatar"]
        tts["tts.py"]
        avatar["avatar.py"]
        stream["avatar_stream.py"]
        devs["avatar_devices.py<br/>avatar_chat.py, avatar_hold.py"]
        stage["stage.py, talk.py"]
    end
    subgraph ui["Pages and settings"]
        settings["settings.py, config_flow.py<br/>avatar_flow.py"]
        api["panel_api.py, mine_api.py<br/>stage_api.py"]
        js["frontend/*.js"]
        status["status.py, setup_guide.py"]
    end

    conv --> voice
    conv --> checks
    conv --> emo
    conv --> mem
    conv --> favs
    conv --> chat
    chat --> ann
    cal --> ann
    chat --> stage
    tts --> avatar
    tts --> stream
    stream --> devs
    stage --> avatar
    js --> api
    api --> settings
    api --> status
```

| Area | Modules | What they hold |
| --- | --- | --- |
| The turn | `conversation.py` | The assistant itself: the stages of one turn, the prompt for the main agent, the retry after a false confirmation |
| | `voice_identity.py`, `speaker.py`, `listening.py` | Who is speaking. `speaker.py` is pure rules; `listening.py` notes when each satellite started listening |
| | `wake_handoff.py` | Sends a request to the assistant whose wake word started it |
| | `reply_checks.py`, `reminders.py` | Whether a reply claims something no tool did; reminder wording and the rules for the main agent |
| | `emotion.py` | Emotion and audio tags: reading them off a reply, taking them out, telling the renderer |
| Features | `memory.py`, `memory_store.py`, `memory_holders.py`, `memory_settings.py`, `memory_extraction.py` | The store, who holds each role across assistants, and the pass that decides what to save |
| | `reminder_actions.py`, `reminder_search.py`, `recurring.py` | The three reminder actions for your scripts |
| | `announce.py`, `announcement_look.py` | Writing one spoken line; choosing the character a satellite shows |
| | `calendar_watch.py`, `calendars.py` | The once-a-minute check and the rules for when an event is due |
| | `favorites.py`, `favorites_play.py`, `favorites_llm.py`, `favorites_context.py` | The store, the players, the tools for the main agent, and who is asking |
| | `chat_show.py`, `chat_text.py` | The chat show and its text rules |
| Avatar | `tts.py` | The avatar voice: passes speech through, feeds and copies it |
| | `photo.py`, `media_source.py` | A photo shown in a talk: whether an agent can look, asking the AI Task, and handing it the photo |
| | `avatar.py`, `avatar_stream.py` | Sending a finished clip; streaming a reply as it is made |
| | `avatar_devices.py`, `avatar_chat.py`, `avatar_hold.py` | Satellites in avatar mode |
| | `stage.py`, `talk.py` | Sessions for the chat stage and for talking on the page |
| | `chat_record.py`, `chat_compose.py`, `recordings.py`, `recordings_api.py` | Recording a chat on the stage: LiveTalking records, ffmpeg puts the video together in the stage's layout and moves, and the page lists the videos |
| Pages | `panel.py`, `panel_api.py`, `mine.py`, `mine_api.py`, `stage_api.py`, `ws_helpers.py` | Where the pages live and what they may ask for over the websocket |
| | `frontend/panel.js`, `mine.js`, `stage.js`, `talk.js`, `vam_common.js` | The pages themselves, plain JavaScript with no build step |
| Settings | `settings.py`, `config_flow.py`, `avatar_flow.py`, `status.py`, `setup_guide.py` | Forms, validation, the Overview's checks and what the setup guide finds |

**What is stored, all in Home Assistant's `.storage`:**

| Key | Holds |
| --- | --- |
| `core.config_entries` | Every assistant's settings, and its avatars |
| `voice_assistant_manager.memory` | Remembered facts |
| `voice_assistant_manager.favorites` | Favorites |
| `voice_assistant_manager.calendars.<entry id>` | Which calendar events were announced, for about a day, when each calendar was last checked, and the last announcement |
| `voice_assistant_manager.panel` | Page settings for all assistants: the sidebar, how far each setup guide got, the limits a chat starts with, speakers per satellite, showing who speaks, the chat stage, the zoom of a talk |
| `voice_assistant_manager.avatar_devices` | Which avatar modes the integration switched on itself |

Everything else (who spoke last, a running chat, open sessions) is kept in memory only and is gone after a restart.

**What it offers Home Assistant:**

| Kind | Names |
| --- | --- |
| Entities | One `conversation` entity per assistant; one `tts` entity per avatar |
| Actions | `compose_announcement`, `prepare_announcement`, `start_chat`, `stop_chat`, `create_reminder_event`, `cancel_reminder_event`, `list_reminder_events` |
| Event | `voice_assistant_manager_calendar_due` |
| Tools for the main agent | An LLM API named **Voice Assistant Manager**, with `play_favorite`, `save_favorite`, `remove_favorite`, `list_favorites`, and `what_went_wrong` (read-only: [what it tells](troubleshooting.md#asking-the-assistant-what-went-wrong)) |
| Pages | `/voice-assistant-manager` (administrators) and `/my-assistant` (everyone) |

[Contributing](../CONTRIBUTING.md) says how to run the tests.

## A sensible order to build it in

Each stage works by itself. Do not start the next one until the one before is solid.

1. **One assistant, typed.** Add the integration, choose the main agent, choose each person's Home Assistant user. Talk to it in the Assist window in the browser. You now have personas without any hardware.
2. **One satellite, by voice.** Point its pipeline at the assistant, switch off local commands, make the helper and the tracking automation (the setup guide does all three). Test with both people and with someone it does not know. Watch the helper in Developer tools while you speak.
3. **Refusals and memory.** Add the agents without tools.
4. **Reminders.** Start from the example scripts. Get "remind me in two minutes" spoken back before touching repeats or cancelling.
5. **Calendars, favorites, the chat show.** In any order.
6. **An avatar, as a copy.** Get the renderer running and its own page lip-syncing to the assistant.
7. **The avatar on a screen.** A cast device or the Voice Manager page first; a satellite in avatar mode last.

When something does not work, the Overview of the Voice Manager page names what it can see is wrong, the Home Assistant log names most of the rest, and [Troubleshooting](troubleshooting.md) lists the usual causes.

## Setting up with an AI agent

Much of the setup is reading what your Home Assistant has (devices, entity ids, pipelines, automations) and writing YAML that fits it. That is work an AI coding agent is good at, and for a project of this kind it is the recommended way to set up, extend and debug it. This project itself is developed with one.

Use an agent that can read files and run commands, such as [Claude Code](https://claude.com/claude-code), not a chat window you paste snippets into. Give it:

- **This repository**, checked out, so it can read this page, the other documents, the examples and the code itself. The code is the final word on what an entity must be called.
- **A way to see your Home Assistant**: the configuration folder (or a copy), the log, and ideally read access to entities and devices, for example through a Home Assistant MCP server.
- **Your answers to the questions under [Mapping your own devices](#mapping-your-own-devices).**

Good first requests:

- "Read `docs/architecture.md`. Then look at my satellites in Home Assistant and tell me which requirements under 'A satellite' and 'Who is speaking' each one meets, and what is missing."
- "Write the tracking automation for my satellite. Its speaker recognition reports like this: …"
- "Adapt `examples/create_reminder.yaml` to my calendars and my two names."
- "This is the log from a turn that was refused. Using `voice_identity.py`, tell me why."

Keep it safe:

- **Start read-only.** Let the agent look and propose; apply changes to Home Assistant yourself until you trust what it does. Keep a backup.
- **Never give it secrets it does not need,** and keep tokens out of anything it writes to a file or a ticket.
- **Check what it says against the device.** An agent can be confidently wrong about what a firmware does. The states in Developer tools and the Home Assistant log are the truth.
- **It is still your home.** This integration is [not a security control](limits.md), and neither is an agent's opinion that a setup is safe.

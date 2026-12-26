# Changelog

All notable changes to Voice Assistant Manager. Versions follow the `version` in
`custom_components/voice_assistant_manager/manifest.json`.

## Unreleased

### Added

- **Experimental: a video call with an ElevenLabs agent,** with the assistant's avatar as its
  body. An avatar with an ElevenLabs agent ID and an API key gets a **Video call** button on
  the Voice Manager page: the microphone stays open, and speaking over the avatar stops it. A
  call ends after 10 minutes, or after a minute in which nobody speaks. The avatar's face
  follows the tags in what the agent says, when **Face follows the emotion in the reply** is
  on. With `{{instructions}}` as the agent's system prompt at ElevenLabs, its instructions are
  kept here: the assistant's persona, or **Instructions for video calls** on the avatar, with
  what the assistant remembers about the person who calls. The agent has no tools: it cannot
  control your home or save memories. What is said, and what it is told, goes to ElevenLabs and costs minutes there. Pipelines,
  satellites and **Talk** do not change.
- **Experimental: the avatar's face can follow the emotion in the reply.** A reply kept one
  face from start to end. With **Face follows the emotion in the reply** on under Advanced
  (off by default), the face changes at each tag in the reply, such as `[sad]` or
  `[laughs]`, to the closest face the assistant has, when the voice reaches it. A tag with no
  fitting face is skipped. This works on every way an avatar speaks: satellites, the chat
  show on a TV or phone, and a talk. It needs **Pass audio tags to the voice** on, and a
  LiveTalking that supports it; an older one ignores the changes. See
  [Avatar](docs/avatar.md#the-face-follows-the-emotion-in-the-reply).
- **An avatar can have its own ElevenLabs voice,** with a voice ID, a model and your own API
  key under **Change** on the avatar. With it, each face change starts where its tag is
  said, by the timings ElevenLabs sends with the audio; without it, changes are placed at
  the pauses between sentences. If ElevenLabs fails, the avatar's engine says the rest when
  it gives MP3. The key is never shown again or logged.

- **Debug logging for the avatar's face changes:** how each reply was spoken, what each tag did
  to the face, and when each change went to LiveTalking. See
  [Avatar](docs/avatar.md#the-face-follows-the-emotion-in-the-reply).

### Fixed

- **The avatar's face changed only at the very end of a streamed reply.** Without an
  ElevenLabs voice on the avatar, the face changes were sent after all of the speech, so
  LiveTalking could only show the last one, at the end. Each is now sent as soon as its tag is
  written, before the speech it belongs to.
- **A tag in the middle of the first sentence kept the face from changing at all** in that clip,
  such as a line of a chat show: LiveTalking refused all of the clip's face changes. A number
  such as 3.5 also counted as the end of a sentence, so later changes came too late or never.
- **A calendar event not announced again after its time was changed gave no trace.** Each
  event is announced once, so an event already announced at 19:00 is not announced again
  when the calendar's time is then set to 21:00. That was by design, but neither the log nor
  the documentation said so. At log level `info` it is now logged once per event, and
  [Calendar announcements](docs/calendars.md#when-an-event-is-announced) explains when a
  changed time applies.
- **"Play Radio 2" on a display answered "Radio 2 needs a Music Assistant speaker".** With no
  speaker named, a favorite played only on a media player of the satellite's own device. Music
  Assistant gives its player for the display a device of its own, so the display's own,
  non-Music Assistant speaker was chosen, and a station found in Music Assistant cannot play
  there. When the satellite's device has no Music Assistant player, the Music Assistant
  speaker whose device is named like the satellite's is now used, or else the only one in the
  satellite's area. Unavailable players are still skipped, and a speaker chosen under
  Favorites > Speakers still comes first.
- **A chat show or a talk could push the avatar server past what it can render.** Voice
  Assistant Manager counted only the sessions it knew of. A session stays on LiveTalking for
  up to half a minute after its page or TV closed it, so a chat started right after another
  opened two more on top of the old pair, the server fell behind real time (stuttering
  sound, lips out of step, the avatars changing before a line was heard) and could stop
  answering. Before a chat's stage or a talk opens, LiveTalking is now asked how many
  sessions it holds, and those count against "Sessions the avatar server allows". With no
  room, a chat on a page or a talk is refused with the reason, and a chat on a cast device
  plays as audio. A LiveTalking that does not say is judged as before.

- **The chat stage never connected on a cast device on Home Assistant 2026.12.** A chat on a
  Chromecast, Nest Hub or Google TV opened the stage and then waited 45 seconds before playing
  as audio, with nothing in the log. Home Assistant 2026.12 makes its own "Home Assistant
  Cast" user an ordinary user instead of an administrator, and the stage let only an
  administrator watch as a cast device. The stage now also accepts that user, known by the
  cast integration's entry.
- **A stage that cannot be shown holds the chat up for less time, and says why.** The device
  gets 15 seconds to open the stage and then 20 seconds to connect both avatars, where it had
  45 seconds in all; a card that is refused ends the wait at once. The reason is shown with the
  chat on the Chat show page and on My assistant, and is a warning in the log. Each step of
  the stage (cast, card watching, offer, connected) is logged at debug level.
- **A command set for later was confirmed and then refused.** "Turn off the kitchen light
  in 5 minutes" is one of Home Assistant's built-in commands. The assistant answered
  "Command will be executed in 5 minutes", but when the time came Home Assistant sent the
  command to the assistant again, there was no voice to match, and it was refused without
  a word. The assistant now keeps, in memory, which person it accepted such a command
  from, and carries it out as theirs when it comes back from the same satellite with the
  same words. Typed requests were not affected.

- **The help for "Sessions the avatar server allows" named the wrong number.** LiveTalking
  takes 5 sessions when `--max_session` is not given, not 4. The setting still starts at 4.

### Added

- **People can change their assistants' chat characters on My assistant.** The Chat show
  section of My assistant has a Characters card: for each assistant a person is Person 1 or
  Person 2 in, the text that says how it behaves in a chat show (the assistant's "Character
  for chats"), up to 2000 characters. Until now only an administrator could change it. An
  assistant has one character, which both of its people share; it cannot be changed while
  that assistant is in a chat, and nothing else of the assistant's settings can be changed
  there.

- **A chat show can be kept as a video.** Under Chat show > Recordings, switch on "Record
  chats that are shown with their avatars". A chat on a cast device or on "This device" is
  then recorded by LiveTalking, beside what it sends to the screen, so nothing is added to
  the path the picture and sound take. After the chat Home Assistant fetches both avatars'
  recordings and puts them together with ffmpeg as the screen showed them: the speaker
  across the picture and the other in an inset, gliding into each other's place when the
  speaker changes, each with its name; the chat's photo across the picture until the first
  line and then shrinking into its inset; and the lines as a subtitle track. The video (MP4) goes to Home Assistant's media folder under `chat_shows`, and the
  page lists the videos to download, rename, describe and delete. It needs a LiveTalking
  that keeps recordings that can be fetched; one that does not is never asked to record.
  People who join a chat are not heard in the video. Off until switched on. See
  [Recording a chat](docs/chat-show.md#recording-a-chat).

- **"Always connected" can be kept to the satellites you choose.** With an assistant on
  several satellites, "Always connected" held a LiveTalking session on every one of them,
  rendering all the time, which left little room for anything else. Under Assistant >
  Advanced, "Always connected on" now lists the satellites that keep the avatar connected;
  the others connect when woken. Empty means every satellite, as before.
- **A chat show can be about a photo.** Under the topic on both chat forms (Voice Manager and
  My assistant) a photo can be added, with or without a topic. An assistant's Photos agent
  looks at it once when the chat starts, and both assistants talk about what it shows. On a
  cast device or on "This device" the photo is shown across the screen as an intro and then
  as a small picture for the rest of the chat. Needs an agent chosen under Assistant >
  Avatar > Photos for one of the two assistants; the photo is not kept. See
  [A chat about a photo](docs/chat-show.md#a-chat-about-a-photo).
- **Ask the assistant what went wrong.** A recognised person can ask "what went wrong?" or
  "why didn't that work?" and is told what the assistant noticed in the last day: a
  refused request, a main agent that gave no answer, a reminder that was not set, an
  avatar server that could not be reached, and so on. The assistant never reads Home
  Assistant's log. It keeps its own list in memory, of reasons from a fixed list, and all
  it tells is wording that is part of the integration: nothing from an error message, and
  nothing anyone said. A person is told their own and those that are nobody's, never the
  other person's. The main agent gets a read-only tool for it, `what_went_wrong`, with
  the favorites tools; when the main agent itself is down, the question is answered from
  the list directly. Administrators see the list on the assistant's overview on the
  Voice Manager page, under **What went wrong lately**.
- **Sessions the avatar server allows.** The number of LiveTalking sessions Voice
  Assistant Manager counts on was fixed at 4, so a server started with a higher
  `--max_session` was still treated as full at 4: with three displays connected, a second
  talk and every chat on a cast device were refused. It is now a setting at the bottom of
  the **Avatar** card on the Voice Manager page, from 1 to 64, the same for every
  assistant. It starts at 4, so nothing changes until you raise it.
- **Talk to the avatar from My assistant.** Person 1 and Person 2 of an assistant, who
  need not be administrators, get a **Talk to the avatar** section on their My assistant
  page: a **Talk** button for each assistant they are a person of, with photos where those
  are on. The section also shows the link that opens the talk with one tap
  (`my-assistant?talk=` and the assistant's name), ready to copy for the Home Assistant app
  and for a browser, with the steps to put it in a shortcut on an iPhone, on its Action
  button and on the Home Screen. A **Zoom when held upright** slider sets how far the
  picture is zoomed in for that person alone, starting at the assistant's own zoom.
  Nobody can open an assistant they are not a person of.

### Changed

- **Docs: filling a 16:10 screen with the avatar.** Satellite firmware with the new **Avatar fill
  screen** switch can scale the avatar to cover the screen, instead of leaving a strip above and
  below it on an Echo Show 8. The avatar and architecture docs say where the switch is and what it
  crops. Voice Assistant Manager itself is unchanged.
- **Tested on Home Assistant 2026.12.** The whole suite now runs on 2026.11.2 and on
  2026.12.0 in CI. Nothing else needed changing for 2026.12: timers set by voice are Home
  Assistant's built-in commands, and from 2026.12 a satellite keeps them in a timer list
  entity. See "Timers and commands for later" in `docs/settings.md`.
- **The reminder rules tell the main agent not to use a command for later as a reminder.**
  Home Assistant 2026.12 gives a main agent a tool that runs a command after a delay, and
  nobody hears the answer when it runs.
- **A photo can be taken while the avatar is listening.** A talk opened from a shortcut
  listens at once, so the **Me** and **This** buttons could not be used before speaking.
  Tapping one while the page listens now gives up that turn (nothing that was heard reaches
  the assistant) and opens the camera. After the photo, tap the microphone and ask.

## 1.0.0 - 2026-11-29

### Added

- **Show the avatar a photo and ask about it.** In a talk on the Voice Manager page, two
  buttons beside the microphone take a photo: **Me** with the front camera and **This** with
  the back one, or choose a picture from the phone. Then ask by voice ("how do I look?",
  "what is this?") and the assistant answers in character. An AI Task entity that takes
  pictures describes the photo, and the main agent answers from that description, so any
  main agent works. Choose the agent under **Assistant > Avatar > Photos**, where a **Test
  with a picture** button tries it; without one that can look, a talk shows no camera
  buttons, and the page says why. The photo goes with one turn, is held in memory only and
  is sent to that agent's provider. See
  [Showing it a photo](docs/avatar.md#showing-it-a-photo).
- **The upright zoom of the talk page is set per assistant.** A **Zoom when held upright**
  slider under the **Talk** button says how far the avatar's picture is zoomed in on an
  upright phone: from the whole picture between black bars to filling the screen. It starts
  halfway, where it filled the screen before.
- **Talk to an assistant's avatar on the Voice Manager page.** For administrators: **Talk**
  in an assistant's Avatar section opens the avatar over the page and listens through the
  device's microphone, with no satellite. The reply is streamed to the page's avatar as it
  is made, voice and lips together, and it is an ordinary turn with that assistant. Needs
  a voice assistant with speech-to-text, this assistant as its agent and its avatar voice,
  room for one session on LiveTalking, and a page that may use the microphone (https or
  the Home Assistant app). A link to the page with `?talk=` and the assistant's name opens
  the talk at once, for a phone shortcut. A **CC** button switches the text of what was
  said off and on, and a phone held upright shows the character filling the screen. While
  it listens, a tap on the microphone sends what was said at once, for a noisy room where
  it does not hear you stop. See
  [Talking to the avatar on the Voice Manager page](docs/avatar.md#talking-to-the-avatar-on-the-voice-manager-page).
- **The chat show is on My assistant too.** People who are not administrators get a
  **Chat show** section: they choose two assistants they are linked to, a speaker or
  **This device**, a topic and the limits of that chat, start and stop a chat, and read its
  lines. The saved limits a chat starts with stay with an administrator. See
  [For people who are not administrators](docs/chat-show.md#for-people-who-are-not-administrators).
- **A chat show can play on the device you start it from.** The Speaker list of the chat
  show has a new first choice, **This device**: the Voice Manager page itself shows the
  two avatars talking, in a browser or in the Home Assistant app, with a Stop button.
  Nothing is cast and no satellite or media player is used. Both assistants need an avatar
  that is on and LiveTalking needs room for two sessions; otherwise the chat is refused
  with the reason. The chat ends a few seconds after the page is closed or loses its
  connection. See [On this device](docs/chat-show.md#on-this-device).
- **Assistants can look reminders up.** "What reminders are there on Wednesday?" or "do
  we have a reminder for charging the car?" now gets an answer from the reminder
  calendars: each matching reminder with when it is next due, how it repeats, when that
  ends, whether it is spoken and which assistant took it. A person is shown their own
  reminders and the household's, never the other person's; the assistant decides that
  from who is speaking, not the main agent. Needs the new example script
  [`list_reminders`](examples/list_reminders.yaml), exposed to Assist, which uses the new
  `voice_assistant_manager.list_reminder_events` action. An answer about reminders that
  the main agent gives without looking them up is asked for once more, and replaced by
  "I could not look up the reminders. Please ask me again." if it still did not look.
  See [Reminders](docs/reminders.md#asking-which-reminders-there-are).
- **Avatars.** The **Avatar** card under **Assistant** on the Voice Manager page (or **Add
  avatar** on an assistant's entry) creates a text-to-speech entity that
  speaks through the engine you choose and sends a copy of each finished clip to a
  LiveTalking lip-sync server. The satellite's speech is passed on unchanged and made only
  once. The engine, address and an on/off switch can be changed at any time without a
  restart. Assistants without an avatar are not changed. See [Avatar](docs/avatar.md).
- **Satellites in avatar mode.** On satellite firmware with avatar mode, a satellite whose
  wake word uses an assistant with an avatar that is on shows the avatar's LiveTalking
  stream instead of its animations, and speaks through it, lip-synced. Voice Assistant
  Manager switches this on and off with the avatar, and sets the LiveTalking avatar and
  the new **Avatar connection** setting under Advanced (connect when woken, or always
  connected). The Avatar card reminds you to point **Voice for chats** at the avatar while it is
  on, and back at the normal engine once it is off.
- **The avatar stays on screen between chat lines.** On satellite firmware with an **Avatar
  hold** switch, a chat show turns it on, so the avatar that spoke last stays on screen,
  idle, until the next one speaks, and turns it off when the chat ends. See
  [Avatar](docs/avatar.md#between-the-lines-of-a-chat).
- **A chat on a cast device shows the avatars talking.** On a Nest Hub, Chromecast or
  Google TV, when both assistants have an avatar, the chat casts a stage: the speaking
  avatar fills the screen and the other waits in an inset, each with its voice from the same
  LiveTalking stream as its lips. Optional captions show each line. Set it up once with
  **Set up the stage** under **Chat show** on the Voice Manager page. It needs Home Assistant
  reachable over https. Whatever goes wrong, the chat plays as audio, as before. See
  [Chat show](docs/chat-show.md#on-a-cast-device).
- **A chat's avatars stay connected for the whole chat.** When a chat show starts, each
  assistant in it is connected to LiveTalking on the satellite showing it before the first
  line, and stays connected until the chat ends, also with **Connect when woken**. A new
  session opening between lines made LiveTalking's picture stutter on every speaker change.
  The assistant's own setting is not changed and applies again after the chat; other
  satellites and assistants are not touched; an avatar that cannot connect, or no room on
  the server, falls back to connecting when woken. See
  [Avatar](docs/avatar.md#for-the-whole-chat).
- **Satellites that can show which assistant is talking now do.** On a satellite whose
  firmware offers a select ending in `_next_announcement_assistant`, each Chat show line and each line from `compose_announcement` shows the assistant that speaks it.
  The new `prepare_announcement` action does the same for any other announcement, such as
  calendar events. Other speakers are never touched. Switch it off with **Show which
  assistant is speaking** on the Voice Manager page.
- **Audio tags for the voice.** A voice that takes directions in square brackets, such as
  `[laughs]`, `[whispers]` or `[out of breath after running]`, is given them when **Pass
  audio tags to the voice** is on under Advanced; they are never shown. With it off, the
  tags are taken out of what is spoken too. The one-word emotion tag at the very start
  still sets the avatar's face and is never passed to the voice. Replies and chat show
  lines keep their tags for the voice; announcements do not. See
  [Avatar](docs/avatar.md#audio-tags-for-the-voice).
- **The face from an opening audio tag.** When a reply opens with an audio tag and no
  emotion tag, the avatar's face comes from that tag, through the new **Face for audio
  tags** table under Advanced (`sarcastic: mischievous, smug`, one face per line), where it
  used to be neutral. The reply is not changed. A face must be on the Emotion tags list.
  With an empty field a built-in table is used, so `[excited]` now gives a happy face and
  `[smug]` a sarcastic one. See
  [Avatar](docs/avatar.md#the-face-when-a-reply-has-no-emotion-tag).
- **Chat shows keep moving.** While one assistant's line is spoken, the next line is already
  written and its audio made, so the silence between two lines is the pause you set and no
  longer also the time to write a line and make its voice. When someone joins in, the
  prepared line is thrown away and written again so it answers them. A satellite without a
  chat voice still makes its own audio when the line is spoken.
- **Replies streamed to the avatar.** For a satellite in avatar mode whose firmware has the
  switch **Avatar fed by Home Assistant**, a reply goes to its LiveTalking session
  (`/stream_audio`) while the engine is still making it, so the avatar starts speaking
  sooner instead of after the whole clip was downloaded and uploaded. The satellite keeps
  the normal audio as its backup. **Stream replies to the avatar** under Advanced turns it
  off; Voice Assistant Manager sets the satellite's switch to match. Other satellites are
  not affected. See [Avatar](docs/avatar.md#replies-streamed-to-the-avatar).
- **Emotion tags.** A reply, chat line or announcement may start with one tag: `[neutral]`,
  `[happy]`, `[sad]`, `[angry]` or `[sarcastic]`. The tag is never spoken or shown, also
  while a reply streams in, and on assistants without an avatar too. A missing or unknown
  tag counts as neutral; only a word of letters is a tag, so a reply that starts with
  `[1]` keeps it. For an assistant with an avatar, LiveTalking is told the emotion
  (`POST /set_emotion`) just before the audio, so the avatar can look the part. A
  LiveTalking without it is not affected. On the chat stage the emotion goes with each
  line's audio instead (an `emotion` field on `/humanaudio`). **Emotion tags** under
  Advanced sets which tags an assistant passes on (default: the five above). See
  [Avatar](docs/avatar.md#emotions).
- **Repeating reminders, and cancelling reminders by voice.** "Remind me every weekday at
  7", "every other Friday", "on the 1st of every month", "every day for 10 days": the new
  `voice_assistant_manager.create_reminder_event` action adds a repeating event to a Local
  Calendar, which Home Assistant's `calendar.create_event` cannot do.
  `voice_assistant_manager.cancel_reminder_event` removes a reminder by its title, a
  repeating one as a whole. The example `create_reminder` script has new `repeat` fields,
  and the new example `cancel_reminder` script is the tool for "stop reminding me". The
  assistant tells the main agent how to use both. Update your `create_reminder` script and
  add `cancel_reminder` to get them. See [Reminders](docs/reminders.md#repeating-reminders).
- **The main agent can cancel reminders**, under Settings > Reminders, on by default. Off,
  the main agent is told it cannot, and to point to the reminder calendar.

- **One more try when the main agent says it did something it did not.** When a reply says
  something was done ("I've set a reminder", "I've turned on the lights") and no tool was
  called in that turn, the main agent is asked once more, with a note that it called no
  tool, while its first reply is being spoken. If the second try does it, nothing more is
  said: what was spoken is now true. If it still does not, or fails, the honest line
  follows: "I could not set that reminder", or for anything else "I could not do that.
  Please ask me again." A second answer that says something else (it asks back, or says
  why it cannot) is spoken after the first, with "Sorry, let me put that right."

### Changed

- **The documentation is checked against the code, and has an Architecture page.** The
  README and every page it links to were compared with what the integration does now, and
  corrected where they had fallen behind (settings that were missing, defaults, what is
  logged, what leaves Home Assistant). The new [Architecture](docs/architecture.md) page
  has diagrams of every part, says what a satellite, a source of who is speaking and an
  avatar renderer each have to provide, and how to map your own onto it. The README now
  says plainly that this is a developer-level project that takes knowledge and time to set
  up, and suggests an AI coding agent as help.
- **The code is split into smaller parts; nothing you use changes.** Some log lines now
  name a new part of the integration: the voice match check logs as
  `custom_components.voice_assistant_manager.voice_identity`, saving to memory as
  `...memory_store` and deciding what to save as `...memory_extraction`. A logger setting
  for the whole `custom_components.voice_assistant_manager` still covers all of them.
- **The Voice Manager and My assistant pages share one script for what they have in
  common.** Nothing on the pages changes. They now need a browser from 2021 or later
  (iOS 15 or later in the Home Assistant app).
- **A person can no longer cancel the other person's reminder.** Cancelling through an
  assistant now works for the reminders of the person speaking and the household's only;
  who is speaking comes from the assistant, not the main agent. **Update
  `script.cancel_reminder` from [the example](examples/cancel_reminder.yaml)**: it now
  passes `for_whom` to `cancel_reminder_event`, and without it a cancellation asked of an
  assistant is refused. Setting a reminder for the other person still works.

- **A clip is copied to at most 4 LiveTalking viewers**, down from 8, to match the
  server's session limit.
- **The voice for chats is chosen from a list.** When the engine names its voices, the Voice
  Manager page offers them instead of a text field, so a voice the engine does not have
  cannot be typed.
- **Everyone at the satellite can join a chat show.** While a chat runs, every turn from its
  satellite goes to the chat. A recognised voice joins with the person's name; anyone else
  joins as "A guest", and the assistants are told not to assume who that is. Unknown voices
  were refused before. The chat assistants have no tools and see no memory, so a guest
  reaches nothing; after the chat, the usual rules apply again.
- **No more "Mm-hm." when someone joins a chat.** The satellite says nothing and the next
  assistant answers. Turns of one word, or cut off mid-sentence, are dropped.
- **The two assistants in a chat never show as the same character.** One that is on neither
  of the satellite's wake words shows as the character the other does not use.
- **The favorites switch is now called "Use favorites".** It was "Play favorites by name",
  which read as if it only covered the quick "play …" requests. It switches the whole
  feature on for an assistant, and its description now says so. Nothing else changes.

### Changed

- **The wait for the voice match counts from the wake word.** "Wait for the voice match"
  (seconds after the person stopped speaking) is replaced by **The voice match arrives
  within** (seconds after the satellite started listening, default 6). A satellite matches
  on a fixed stretch of audio after the wake word, so its match lands a fixed time later
  however long the request is: a long request needs no wait at all, and a short follow-up
  only waits for what is left. A stored "Wait for the voice match" is not carried over,
  and no longer blocks saving the settings on the page.
  The wait counts from when `pending` was last written, also when the helper already
  said `pending` (left by a follow-up), so the next wake word is still waited for.

### Security

From a review of the whole integration on 2026-11-27. None of these was found in use.

- **A voice match is only believed for the turn it was made for.** The helper that says
  who spoke keeps its value until something writes over it, and the assistant believed
  whatever it held. Someone who woke a satellite right after another person could be taken
  for that person, and with the tracking automation off, or not knowing a satellite, every
  voice was the last person matched. A match now counts only when it was written after the
  satellite started listening for the turn, and not long ago; otherwise the request is
  refused with "Sorry, I can't tell who is speaking right now."
  **Check after updating:** a satellite that answered without its tracking automation
  running will now refuse until the automation writes a match on every turn.
- **A turn without a voice match keeps the earlier person only after a question.** Before,
  any turn within a minute of a person's turn was taken for that person. Now only the
  answer to a question the assistant asked is, within the new **A question may be answered
  within** setting under Advanced (default 60 seconds, 0 for never).
- **A new assistant assumes nobody for a device without a helper.** "A device without
  speaker recognition is" was proposed as Person 1 and is now proposed as an unknown voice.
  Assistants whose settings are saved keep their choice. A satellite that has speaker
  sensors but no helper (one that was paired again, say) is refused whatever is set, and
  the log names the missing helper.
- **The next speaker starts afresh.** When another person speaks on a satellite than the
  one before, the conversation's history is emptied first, so the main agent no longer
  gets the first person's words and tool results, such as their reminders.
- **The settings decide whose a reminder calendar is.** `list_reminder_events` and
  `cancel_reminder_event` went by the `for_whom` label the caller passed, so a Home
  Assistant user calling them directly could label the other person's calendar
  "household". A calendar listed under Settings > Reminders now belongs to whom that list
  says; a user calling directly gets only the calendars listed for them and the household.
  See [Reminders](docs/reminders.md#asking-which-reminders-there-are).
- **My assistant no longer shows Home Assistant's error text.** A failed action said why in
  Home Assistant's own words, which can name entities or the other person's calendar. It
  now says the reason is in the log. A new reminder's answer carries only the script's
  status and message, and the page's text fields have length limits.
- **An older "who is speaking" script that says the speaker is nobody known is refused in
  code**, not only by the persona text it gave. A script that does not say who is speaking
  is trusted as before; see [Limits](docs/limits.md).
- **Long text no longer stalls every assistant.** A request over 2,000 characters is
  refused with a spoken line; two patterns that took time growing with the square of the
  text's length are gone.
- **What people say stays out of the log**: a request's words (at debug level), a
  reminder's title, a favourite's name and a search term were written there.
- **Reminder titles and notes reach the main agent as data, cut to size**, and the decoder
  for avatar replies may only read what it is piped; calls to LiveTalking follow no
  redirects.


### Fixed

- **The first reply of a talk opened from a shortcut is heard.** With no tap, the phone
  would not play the avatar's sound, and the microphone opening by itself did not change
  that, so the first answer was muted. The page now tries the sound again once the
  microphone is open, which the iPhone app allows for the avatar's live stream. Where a
  browser still refuses, the next tap anywhere on the talk turns the sound on.
- **The Voice Manager and My assistant pages no longer hang on "Loading…".** Since they
  share one script, Home Assistant could hand a page its connection before the page was
  ready for it, and the page then waited for ever. It happened most on a fresh start of the
  app, for instance from a phone shortcut to `?talk=`, which then opened no avatar.
- **An avatar reply no longer goes silent over a tag on its own.** With **Pass audio tags to
  the voice** on, a reply that opened with a mistyped tag such as `[concerned?]`, or ended
  with a tag after its last sentence (`Great. [laughs]`), was refused by ElevenLabs: Home
  Assistant hands it the text sentence by sentence, and a sentence of only tags is empty to
  it. The caption showed, but nothing was spoken and the avatar did not move. Now a group
  with `?`, `!` or `.` inside is left out of the speech, tags go with the words after them,
  and tags with no words after them are left out. When the voice engine fails before any
  audio, the log says so in one warning that names the avatar.
- **The answer to an assistant's question is passed on at once.** A satellite listening
  for the answer makes no voice match, but the router waited for one all the same, for
  what was left of the "match arrives within" time (6 seconds by default) since the
  satellite started to listen. A short answer such as "yes" was held up by a second or
  more before the main agent was asked.
- **The chat show's speaker list only offers speakers a chat can play on.** It listed
  every media player that accepts a play command, among them a TV's own integration
  (apps and channels only), Music Assistant's dashboard displays, players that were away
  and each display's own media players next to the display itself. A chat sent to one of
  them ended at its first line. Those are no longer listed, and two speakers with the same
  name now show their entity id behind it.
- **A display that was unplugged no longer keeps the avatars off the TV.** A chat on a
  cast device needs room for two LiveTalking sessions. The last session of a display that
  had gone away kept counting, so with two other displays connected every chat on the TV
  played as sound only. Room is now judged by the displays that are there.
- **A chat on a TV that plays without the avatars now says why in the log.** When the
  stage could not be shown (LiveTalking had no room for two more sessions, an avatar was
  off, the stage was not set up or was switched off), the chat played as sound and the
  reason was only logged at a level Home Assistant does not show. It is now a warning.
- **An assistant with an avatar says its opening sentence before it looks something up.**
  When the main agent said "let me see what I can find" and then called a tool such as a
  web search, the speech engine kept that sentence until the answer came, so nothing was
  heard until the end. The avatar's voice now gives the engine a finished sentence as soon
  as the text pauses for 0.4 seconds. This applies to assistants whose pipeline uses the
  avatar entity; other pipelines go straight to the engine.
- **A web search before the first sound no longer puts the reply back to a whole clip.**
  The avatar's reply was closed when no audio came within 5 seconds, and the satellite
  then waited for the complete clip, which added several seconds. The reply now stays
  open while the assistant is still answering, for up to 90 seconds.
- **A chat started right after a wake word got a new assistant did not keep that avatar
  connected.** Avatar mode for a wake word is switched on by the check that runs every
  minute. A chat show started before that check waited 15 seconds for an avatar that could
  not connect, and then that assistant opened a new LiveTalking session for every line,
  which made the picture and sound of the others stutter. The chat now runs the check
  itself before it connects its assistants.
- **A reply to the avatar that could not go on left ffmpeg running.** When a satellite's
  avatar session changed during a reply, or LiveTalking stopped reading, the reply waited
  for its decoder for ever: one ffmpeg process, one connection and up to 10 MB of audio
  stayed until the assistant was reloaded. A reply now ends when it cannot go on, at the
  latest after ten minutes, and what went wrong is logged.
- **The answer to the assistant's question is no longer taken for a built-in command.**
  Asked "when, and what for?", the answer "in five minutes to drink some water" matched
  Home Assistant's "in <time> <command>" and set a timer, and the main agent never got its
  answer. With built-in commands first, the turn after a reply that asked a question now
  goes straight to the main agent.
- **Memory by voice has the same limit as the editors.** "Remember ..." could grow a list
  past 200 facts, and every prompt with it. When a list is full of facts you asked it to
  remember, a new one is not saved and the log says the list is full. The assistant is
  told so before it answers, so it says the fact cannot be saved instead of confirming it.
- **Removing the last assistant deletes the lists shared by all assistants**: the "all
  assistants" memory lists and every favourites list.
- The list of satellite turns kept for the avatar stream no longer grows until a restart.


- **The avatar keeps its lips through a pause in a reply.** When the main agent calls a
  tool mid-reply (a web search, say), the voice gets no text for a few seconds. The
  satellite took that silence for a dropout and spoke the rest itself, with the avatar
  idle. Voice Assistant Manager now tells LiveTalking to hold the reply open during a
  pause of up to 90 seconds, so the avatar goes on speaking when the answer comes. Needs
  a LiveTalking that reports the hold and satellite firmware that follows it; without
  them nothing changes.
- **A reply that says something was done after every tool call failed is now caught.**
  The main agent asked for a light colour Home Assistant did not know, all its calls were
  refused, and it still said the lights were changed. A failed call counted as "a tool
  was used", so the reply was not checked. Now a turn in which no tool call succeeded is
  treated like one without any: the main agent is asked once more, told that its calls
  failed, and if it still says it was done the person hears "I could not do that. Please
  ask me again."
- **A recognised person is no longer told they are unknown when the voice match never
  arrives.** When a satellite gave no voice match (its helper stayed on `pending`, for
  example while its sensors were unavailable), the request was answered with the line for
  unknown voices. It is still refused, but now with "Sorry, I can't tell who is speaking
  right now. Please try again in a moment.", and a warning is logged once per satellite
  until a match arrives again.
- **Satellites no longer talk over a chat show playing elsewhere.** The assistants in a
  chat say each other's names, so a chat on a television could wake a satellite in
  earshot, which then refused the "unknown voice" aloud. While a chat plays on any
  speaker, and for a short time after, a voice that is not recognised gets no answer. A
  recognised person is answered as always.
- **A satellite's avatar no longer says a reply twice after Home Assistant restarts.** While
  a satellite's sensors were unavailable (after a restart, or when it dropped off the
  network), its LiveTalking session was no longer known, so its avatar got each reply from
  the satellite itself and a copy from Home Assistant, and said it two or three times. The
  last session a satellite reported now counts until it reports again, and when a
  session was never read no copy is sent at all, with one warning in the log.
- **A reply that was wrong is taken back out loud.** When the main agent said "I've set a
  reminder" without setting one, the text was corrected, but a reply long enough to be
  streamed had already been spoken: the voice said the reminder was set while the screen
  said it was not. The voice now follows such a reply at once with the truth: "Sorry,
  scratch that, I spoke too soon. I could not set that reminder. Please ask me again." A
  reply the voice had not started on is simply spoken as corrected. Replies still stream
  to the voice as they are written.
- **Chat lines on a cast device no longer lose their last syllables.** A voice whose engine
  makes WAV reached LiveTalking as an MP3 that Home Assistant converted on the fly. Such
  a file has no length in it, and LiveTalking's decoder guessed it short and dropped the
  end of the line, by up to a second on some lines. Lines for the stage are now made as
  WAV, whose length is exact.
- **A streamed WAV no longer loses its end on the avatar.** An engine that streams a WAV
  writes its header before it knows the length. LiveTalking read only as many samples as
  that header said, so a header that said too few cut the end of the line. The header is
  now set to what the clip really holds before it is sent.
- **A reply streamed to the avatar no longer loses its first words.** The audio sent to
  LiveTalking was missing its first 1.26 seconds ("Why did the scarecrow" of a joke), while
  the avatar stood idle: an ffmpeg option meant to cut delay made it throw that audio away.
  The whole reply is now sent, and the avatar gets its first audio about 1.3 seconds sooner.
- **A cancelled reminder is no longer reported as a reminder that could not be set.** After
  `cancel_reminder` removed a reminder, a reply such as "I've removed your reminder that was
  set for 8" was taken for a false "reminder set" and replaced by "I could not set that
  reminder", in the history too, so the assistant went on to believe it cannot cancel. A
  cancellation is now checked on its own: only a reply that claims one when
  `cancel_reminder` did not return ok is replaced, by "I could not cancel that reminder".
- **The end of a line is no longer cut on the chat stage.** On a cast device, the last
  syllable of a line could be cut when the other avatar took over or the chat ended:
  LiveTalking says it stopped speaking while the end of the line is still on its way to
  the device. Each line is now given at least as long as its audio lasts, plus a second
  for the device, and the avatars stay on screen for a few seconds after the last line
  before the stage closes. A chat started on the same device in those seconds is no longer
  stopped by the one before it ending.
- **A wake word reaches its own assistant, also right after the other one asked
  something.** On a satellite with two wake words, Home Assistant keeps one conversation
  for both, and sends a request in it to the assistant that last asked a question, so for
  five minutes after that the other wake word reached the wrong assistant. A request right
  after a wake word now goes to that wake word's assistant, with its follow-ups. It needs
  the satellite's **Last wake word** sensor. See
  [Two wake words on one satellite](docs/multiple-assistants.md#two-wake-words-on-one-satellite).
- **A satellite that drops its connection for a moment no longer ends the chat.** A satellite
  that reconnects during a line, as some do after a firmware update, ended the chat with
  "The speaker could not play a line". The chat now waits up to 15 seconds for it to come
  back and goes on; a line that had not started is spoken again. A chat that ends on a
  failure is logged as a warning, with the reason.
- **The avatar hold is turned off after a chat that ended while the satellite was away.** It
  stayed on until the satellite's own one-minute limit.
- **Nothing is written to a satellite in avatar mode while it is unavailable.** Each write was
  a warning in the Home Assistant log during a firmware update.
- **A chat line whose voice makes no audio is no longer silent.** When the engine of **Voice
  for chats** failed, for example for a voice it does not have, the speaker got an empty
  file: no sound, no avatar, and the chat ended as if all was well. The audio is now made
  before the line is announced. Without audio the line is spoken in the speaker's own
  voice and a warning names the engine and voice.
- **An avatar's copy only reaches its own face.** The copy of an avatar's speech for
  LiveTalking viewers went to every session, so with two avatars one assistant could speak
  with the other's face. With a **LiveTalking avatar** set, it now only goes to sessions
  showing that avatar; satellites' own sessions are still left out. Each clip logs, at
  debug level, every session and why it did or did not get the clip.
- **A main agent that fails no longer ends the turn in silence.** When the main agent
  raises an error (its AI provider is down, say) or answers with an error and no words,
  the assistant says a short line instead: "Sorry, I can't think right now. Please try
  again in a moment.", or your own under **Advanced**. The cause is logged; memory is not
  touched.
- **A follow-up keeps the person who was speaking.** A follow-up question has no wake word
  and usually no new voice match, and the tracking automation only let the last speaker
  carry on when the satellite started listening within 2 seconds of going idle. A
  satellite that took longer, such as a display speaking through its avatar, got the
  unknown-voice answer on follow-ups. Voice Assistant Manager now remembers the person per
  conversation: a follow-up on the same satellite within a minute of the previous turn
  (each kept follow-up starts the minute again) keeps them, unless a new voice match says
  otherwise (the other person switches, an unknown voice is refused). Every turn waits the
  voice match until its deadline (see below). A satellite whose "Last wake word" sensor reports a
  different wake word marks a new turn, which always needs its own match. An unchanged
  wake word never reaches Home Assistant, so its absence proves nothing.

## 0.5.0 - 2026-11-23

### Licence

- **Licensed under AGPL-3.0-or-later.** The full text is in [LICENSE](LICENSE) and every
  source file says so in its `SPDX-License-Identifier` line. Every earlier version is also
  made available under AGPL-3.0-or-later by its only copyright holder. Using the integration
  at home changes nothing; sharing a changed version, or offering one over a network, means
  offering its source under the same licence.

### Security

- **A VoIP phone call counts as a device without speaker recognition.** Home Assistant's VoIP
  integration sends every call as its own hidden user, which cannot be chosen for a person, so
  once anyone had a user chosen every call was refused. Now "A device without speaker
  recognition is" decides, as for any device without a helper. The same holds for other system
  users, such as add-ons, and a satellite's helper is never trusted for them.
- **The Voice Manager page warns when no Home Assistant user is chosen for anyone**, because anyone logged in who types to the assistant then counts as the person that "A device without speaker recognition is" picks.
- **An assistant whose saved agents are not in the expected form now refuses with fixed lines** instead of raising an error.
- **A stuck or flooded calendar can no longer stall the announcements.** A calendar that did
  not answer held up every calendar after it, and a burst of events (an import, or catching
  up after an outage) made one agent call and one announcement each. Now a calendar that does
  not answer within 30 seconds counts as failed for that check (the same path as an error:
  one warning, and it is caught up later), and the My assistant page lists it as unreadable.
  At most 5 events are announced per calendar per check; the others that were due are marked
  as announced and stay silent, with one warning naming the calendar and the count. A row
  with a lead time that is not a number, or any other error in one row, is logged and skipped
  and the other rows are still checked.
- **Only administrators and calls without a user (automations, their scripts, calendar
  announcements) can ask for a spoken line.** The
  `compose_announcement` action let any logged-in user have the assistant write a line, which
  uses the agent and so costs money. Now a user who is not an administrator is refused.
  Automations, scripts started by them and calendar announcements run without a user and work
  as before; a non-administrator who runs such a script by hand is refused.
- **A list of facts and the prompt block are bounded.** The memory editors accepted any number
  of lines of any length, and building the memory part of the prompt got slower with the
  square of the number of facts. Now a save carries at most 200 lines of about 250 characters
  each, a list never holds more than 200 facts (the editors say so in plain words), and the
  prompt block is built in one pass with the same result as before.
- **A typed request is judged by who is logged in, never by a satellite's helper.** Home
  Assistant lets any logged-in user, administrator or not, send a typed request (over the
  websocket, the REST API or an Assist pipeline run) that names any device. Since the
  assistant let a satellite's helper win over the user, and the helper keeps the last voice
  it matched, a guest could name the kitchen satellite and be answered as Person 1, with
  Person 1's persona and private facts in the prompt and new facts saved as them. Now a
  request that carries a Home Assistant user goes by the user mapping alone (a chosen
  user is that person; any other user is an unknown voice once a user is chosen; with
  none chosen, "A device without speaker recognition is" decides), and the helper is
  neither read nor waited for. Voice requests from satellites carry no user and are still
  decided by the helper.
- **An assistant whose settings were never saved refuses typed requests.** Such an assistant still
  asks the older "who is speaking" script, which is only given the device, so the same
  trick worked there. A request that carries a Home Assistant user now gets "Sorry, I
  can't help you." and never reaches the main agent or the script. Save the settings (or
  run the setup guide) to use the phone app and the browser with such an assistant. Voice
  requests from satellites keep using the script.
- **An agent that must have no tools is checked on every use, not only when saving.** The
  agent that writes refusals could be another assistant: one of this integration reports no control feature,
  but it answers with its own main agent and its tools, so an unknown voice reached them.
  An agent that gained tools after the settings were saved (Assist turned on for it), or
  that did not exist when they were saved, was not caught either, and the memory agent was
  never checked for tools at all. Now the refusal agent, the memory agent and the
  announcement agent must exist, may not be Home Assistant's own agent, one of the assistants or the
  main agent of any assistant, and may not be able to control the home (an agent whose
  features cannot be read counts as able to). Settings that break this are refused when
  saved; the announcement agent only while reminders are on or calendars are watched.
  Before each use it is checked again: an unsafe refusal agent is never asked and
  unknown voices get the fixed lines, an unsafe memory agent is never asked (remembered
  facts are still used, nothing new is saved), and an unsafe announcement agent leaves
  the plain text. Each shows as an error on the Voice Manager page and in the log. On My
  assistant, a persona that cannot be saved because of the other settings says to ask an
  administrator, without naming what is wrong; the reason is in the log.
- **A request is refused when the assistant cannot work out who is speaking.** A failed
  lookup, an assistant whose settings were never saved and that has no "who is speaking"
  script, and a script that fails or answers with nothing all used to hand the request to
  the main agent without a persona. Home Assistant keeps the previous turn's extra prompt
  when a turn gives none, so in an ongoing conversation that unknown speaker was answered
  with the last speaker's persona and remembered facts. Now the reply is "Sorry, I can't
  help you." and the main agent is never asked. "A device without speaker recognition
  is" still decides for a device without a helper, as before.
- **The main agent's prompt always names the person speaking now.** Its first line is
  "The person speaking now is <name>." ("Person 1" or "Person 2" without a name), followed
  by the persona, memory and rules as before. Even with all of those empty, the prompt is
  never empty, so Home Assistant never reuses the previous speaker's.

### Added

- **Favorites.** "Play Radio 2" plays that person's own Radio 2 at once on the speaker they
  are talking to, "play Radio 2 on the Denon" on another one, and "save this as Radio 2"
  (what is playing now), "save Radio 2 as a favorite" (found with Music Assistant), "save it
  for the household" and "forget Radio 2" keep the list. A favorite is a Music Assistant item or a stream address. Each person's list is shared
  by all assistants, and the household has one. Both can be managed on a new **Favorites**
  section of My assistant and the Voice Manager page, which also chooses a speaker per
  satellite. Switched on per assistant, and the Voice Assistant Manager tools must be
  switched on for the main agent. See [Favorites](docs/favorites.md).
- **A Chat show.** Two assistants talk to each other on a speaker, for fun, each in its
  own character and voice. A new **Chat show** section on the Voice Manager page (for
  administrators) picks the two assistants, a satellite or media player, an optional
  topic and the limits (lines, words per line, seconds between lines, minutes), starts and
  stops the chat, and shows the live transcript and why it ended. The actions
  `voice_assistant_manager.start_chat` and `stop_chat` do the same from a script.
  - New settings under Assistant > Chat show: **Character for chats** and **Voice for
    chats**.
  - Lines are written by each assistant's announcement agent, which has no tools. The main
    agent, memory, reminders and the state of the home are never used.
  - On a satellite, a recognised person can join in by voice, and anyone can stop the chat
    by saying stop. See [Chat show](docs/chat-show.md).

- **A "My assistant" page in the sidebar, for every logged-in user.** For each assistant
  where the user is Person 1 or Person 2 (by that person's Home Assistant user), they can
  read and change their own persona (up to 2000 characters), see the next 30 days of
  their own and the household's reminders, add one through `script.create_reminder` and
  delete one, see and edit their remembered facts (private ones included), and read the
  shared settings. They never see the other person's persona, facts or reminders; who
  the user is comes from their login, checked on the server. The Voice Manager page is
  unchanged and stays for administrators.
  - New settings under Reminders: **Reminder calendars of Person 1**, **of Person 2** and
    **of the household**. A personal calendar may belong to one Home Assistant user only,
    across all assistants, and may not also be a household calendar. A personal list needs
    that person's Home Assistant user.
  - Home Assistant has no per-user access to calendars, so every logged-in user can still
    read all calendars on Home Assistant's own Calendar page. My assistant only shows
    each person their own and the household's.

- **A setup guide** on the Voice Manager page, in seven steps: welcome, who lives here
  (with a ready-made style: Dry butler, Friendly, or Short and plain), satellites, agent
  and wake words, unknown voices, extras and a check. It creates the speaker helper of a
  satellite and, for a satellite with both a `_last_speaker` and a `_last_speaker_score`
  sensor, the tracking automation `voice_assistant_manager_speaker_<device id>`. It switches
  off local commands on the assistant's pipeline, or creates a copy of a wake word's
  pipeline for the assistant and puts it on that wake word. It never changes another
  agent's pipeline, or the preferred pipeline of another agent, and refuses when two
  pipelines share a name. Every change needs a click that names it.
  - It opens for an assistant that was never saved, resumes where it was left, can be skipped
    (the Overview shows **Finish setting up**) and can be run again from the Overview.
- **Overview checks for satellites and pipelines.** The Overview warns about a satellite
  without a helper, speaker sensors that no automation copies into the helper, and a
  pipeline with local commands on. Creating the helper and switching off local commands
  are one button each; the tracking automation opens the guide at its satellites step.
- **A settings page in the sidebar**, "Voice Manager", for administrators. It shows who
  each assistant knows and how each voice is answered, lists what needs attention, and
  holds every setting of the Configure dialog grouped by subject, with the remembered
  facts and the calendars editable in place. It follows the Home Assistant theme and
  works on a phone. A switch on the page takes it out of the sidebar; it stays reachable
  at `/voice-assistant-manager`. The Configure dialog still works, and both save through
  the same rules.
- **Calendar announcements.** An assistant can watch calendars and hand their due events to a
  script of yours that speaks them. Calendars are added under **Configure > Calendars**,
  each with who it is for, a time of day for all-day events (on the day or the day
  before), a lead time for timed events, an "only events containing" filter and a
  description for the agent that writes the line.
  - The assistant asks each calendar with `calendar.get_events` once a minute. For a due
    event it calls the chosen script, and fires `voice_assistant_manager_calendar_due`, with
    `owner`, `title`, `line`, `assistant`, `calendar`, `start`, `end`, `all_day` and
    `kind` (`calendar`).
  - `line` is written by the announcement agent (no tools) in the assistant's own
    language, with the event text as data. It is empty when that fails, so the script
    can fall back to `title`.
  - Each event is announced once, also across restarts. After a restart, events less
    than a configurable number of hours late (default 3) are caught up and later ones
    are dropped.
  - New settings under **Settings > Calendars**: the script that speaks, the default
    time for all-day events (09:00) and the catch-up time.
  - The README explains what the line is written from and where to steer its style.
    "Extra instructions for announcements" (under Reminders) applies to calendar lines
    too, and its description now says so.
- **Reminder support**, for a Home Assistant that keeps reminders in a `script.create_reminder`
  script exposed to Assist. Off by default. With "The main agent can set reminders" on:
  - The main agent is told how to call the tool: `assistant` is this assistant's own assistant
    name, `for_whom` comes from the name in front of the user's message ("Alex: …") for
    "remind me", and is `household` for "remind us".
  - A reply that confirms a reminder when `create_reminder` did not return status `ok` is
    replaced by an honest line, when the assistant can see the turn's tool calls.
  - With memory on as well, the remember/forget rule also says that a request to be
    reminded at a time goes to the tool, and may only be confirmed after status `ok`.
- **`voice_assistant_manager.compose_announcement` action.** Returns one short spoken line for
  a due reminder, for Home Assistant to announce. Fields: `satellite`, `kind` (`reminder`),
  `text`, `recipient` (a person's lower-case name or `household`) and the optional
  `assistant`.
  - The assistant is picked by `assistant` when it is given, and by the satellite's primary
    assistant only when it is empty. No matching assistant returns `{"text": ""}`.
  - The line is written by an agent without tools, never the main agent, from the persona
    text of the recipient and an instruction to deliver the reminder in character, content
    intact, in at most two sentences.
  - It does not go through the assistant's conversation handling: no speaker check, nothing
    added to the history, no memory pass. Any failure, or more than 6 seconds, returns
    `{"text": ""}` so the caller can fall back to plain text.
- A **Reminders** section in the settings: the switch, the assistant name, the
  announcement agent (no tools), extra instructions for announcements, and the line spoken
  when a reminder could not be set.
- A table of contents at the top of the README, and this changelog.

### Changed

- **Renamed to Voice Assistant Manager, with a new domain.** The integration is now
  `voice_assistant_manager`: the folder under `custom_components`, the actions
  (`voice_assistant_manager.compose_announcement`, `start_chat`, `stop_chat`), the event
  `voice_assistant_manager_calendar_due`, the storage files and the page address
  (`/voice-assistant-manager`) all changed with it. The repository is now at
  https://github.com/rodavrow/ha-voice-assistant-manager. Coming from 0.4.0, the assistants set up under the old name
  (Voice Persona Router) are not picked up: add them again, and change the action and
  event names in your own automations and scripts.
  The administrators' page in the sidebar, "Voice personas" before, is now called
  Voice Manager.
- **The agent that writes refusals may not be able to control the home.** Saving settings
  with such an agent (Home Assistant's own agent, or one with an LLM API such as Assist
  turned on) is refused, in the Configure dialog and on the settings page, so an unknown
  voice can never reach tools. It does not apply with fixed lines only. Existing setups
  that use such an agent see the error on their next save.
- **Timed reminders never reach memory**, whether or not reminders are turned on. "Remind
  me/us …", and "remind Sam at 6 to …" or any other request to be reminded at a time, no
  longer start the memory pass, and the memory agent is told never to save a timed
  reminder or its confirmation. "Remind Sam the plumber comes Friday", with no time to be
  alerted at, is still a message that memory keeps.
- "Remember to <do something>" with no time is no longer saved as a memory. With reminders
  on, the assistant asks whether a reminder is wanted, and when. Standing preferences
  ("remember to always …", "remember to never …", "remember to call me …") are still
  memories.

### Fixed

- **A chat line no longer wakes the satellite it plays on into a refusal or a stall.** The
  assistants say each other's names, which are often the wake words, so the satellite
  could wake during a line, hear the rest of it and send it to the assistant as a request:
  it was refused aloud, taken as a stop, or the chat stalled. A request from the chat's
  satellite whose listening began while a line played, or within about 1.5 seconds after
  an announced line, is now answered with silence: it adds no line, never stops the chat
  and never reaches the main agent, memory or history. The next line waits for that
  request, and a line whose announcement fails after the wake still counts as spoken.
  Joining in and stopping by voice work as before between lines; the Stop button
  always works.
- **A chat line no longer stops in the middle of a sentence.** The assistants are now asked
  for a little under the words limit, in complete sentences, and a line that still runs
  over is cut back to its last complete sentence (or clause) instead of after the last
  word that fits.

- **The lists shared by all assistants no longer mix two people.** Those lists belong to
  Person 1 and Person 2, so when Person 1 was Alex in one assistant and Sam in another, both
  assistants read and added to the same list. A role's shared list is now used only while it
  is the same person (same name and, where set, same Home Assistant user) in every assistant
  that has the shared lists switched on. Otherwise those assistants leave it out of the
  prompt, a request for all assistants is saved to the assistant's own list, My assistant
  does not offer it, and the Overview warns. Nothing is moved: the lists stay in the
  memory editor so an administrator can sort them out.

- **A reply that only mentions reminders is no longer replaced by "I could not set that
  reminder".** Asked "What can you do in a house?", an assistant that answered "If you want
  a reminder set, … I handle it better than anyone" got its reply swapped for the failure
  line. The check for false confirmations now only runs when the conversation is about a
  reminder: the person's message, or one of their two messages before it, asks for one or
  names a time to be alerted at. Sentences about what could happen ("if you want…",
  "I can…", "you could…") no longer count as a claim that a reminder was set.

### Documentation

- The README is now a short front page: what the integration does, a diagram of how a
  request is answered, setup, the settings page with screenshots, and a glossary. The
  details moved to `docs/`: settings (one table per section), memory, reminders,
  calendar announcements, more assistants than wake-word slots, limits and
  troubleshooting. Running the tests moved to `CONTRIBUTING.md`.
- Diagrams of how a reminder travels, how a calendar event is announced, and how wake
  words, pipelines and assistants fit together.
- Two new examples: `examples/create_reminder.yaml`, a `create_reminder` script that works
  out the date from `in_minutes`, `at_time` and `on_day`, and
  `examples/calendar_announce.yaml`, a script that speaks calendar announcements. Both are
  covered by tests.

### Home Assistant side (not part of this integration)

Reminder support expects, and does not create:

- `script.create_reminder`, exposed to Assist. The assistant depends on its fields `for_whom`
  (a person's lower-case name or `household`) and `assistant` (the assistant name of the
  assistant that took the reminder), and on the `status` it returns: `ok` or `error`, with a
  `message` on an error that says what to tell the person. How the time is passed is up to
  the script. A single date-and-time field did not work in practice, because the main
  agent does not know today's date. Fields such as `in_minutes`, `at_time` (`HH:MM`) and
  `on_day` do, with the script working out the date.
- A script that speaks due reminders with `assist_satellite.announce`, in the voice of the
  assistant that took the reminder, for example `script.reminder_announce`. When a switch
  such as `input_boolean.reminders_persona_phrasing` is on, it first calls
  `voice_assistant_manager.compose_announcement` with that `assistant` and falls back to
  plain text if that fails or returns empty text.

## 0.4.0 - 2026-11-21

### Added

- **Memory.** An assistant can remember what the two people who live here tell it. Shared
  between the two by default, private on request, per assistant by default or for all
  assistants when asked. Saved after the reply by a separate agent without tools. Editable
  under Configure > Memory. Never read or saved for unknown voices, and passwords, PINs
  and codes are filtered out.
- **Home Assistant user mapping.** Requests from the phone app, the browser and other
  devices without a speaker helper can be matched to the logged-in Home Assistant user.

### Changed

- **Configure opens a menu** with Settings and Memory. Existing settings are kept.
- **A satellite whose helper holds an unexpected value is refused.** An empty helper, or
  any value other than `owner`, `partner`, `stranger` or `pending`, counts as an unknown
  voice. Before, it was treated as Person 1.

## 0.3.0 - 2026-11-20

First public release: a persona per recognised speaker, refusals for unknown voices that
never reach the main agent or its tools, an optional "you sound familiar" reply for near
misses, built-in commands for recognised speakers only, and settings in the UI.

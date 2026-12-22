# Avatar

Part of the Voice Assistant Manager documentation. Back to the [README](../README.md).

An assistant can have an avatar: a face on a screen that moves its lips to what the assistant says. Voice Assistant Manager sends a copy of the assistant's speech to a [LiveTalking](https://github.com/lipku/LiveTalking) server, which animates the face. A satellite still speaks as before, unless its firmware can show the avatar itself (see [Satellites in avatar mode](#satellites-in-avatar-mode)).

The avatar is the most demanding part of this project: it needs a server with a GPU, an avatar prepared per assistant, and for anything beyond a web page, a screen and firmware that can show it. [Architecture](architecture.md#an-avatar-renderer) says what a renderer and a satellite have to provide, for LiveTalking or anything else.

> [!NOTE]
> The avatar is optional and does nothing until you add one. Assistants without an avatar are not changed in any way.

## How it works

Adding an avatar creates a new text-to-speech entity, for example `tts.ada_avatar`. You choose that entity as the text-to-speech engine of the assistant's voice pipeline. It does not make speech itself:

1. It passes every request to the engine you chose for the avatar (for example ElevenLabs or a local engine), with the same language, voice and options. The text is the reply's, with small differences for a voice that takes [audio tags](#audio-tags-for-the-voice).
2. It gives Home Assistant that engine's audio back unchanged, so the satellite hears exactly what it heard before. Streamed speech is passed on chunk by chunk, as it arrives.
3. When the clip is complete, it sends a copy to LiveTalking in the background.

The speech is made once. There is no second request to the engine, so it costs no extra characters with a cloud engine and no second job on a local one.

Only pipelines that use the avatar entity send anything. Other assistants, and other pipelines of the same assistant, keep their own engine.

## Adding an avatar

1. Open **Voice Manager** in the sidebar, choose the assistant at the top, and go to **Assistant**.
2. In the **Avatar** card, press **Add an avatar**.
3. Fill in the fields and press **Save**.

The same can be done under **Settings > Devices & services > Voice Assistant Manager**, with **Add avatar** on the assistant's entry.

| Setting | What it does |
| --- | --- |
| Name | The name of the new entity. "Ada avatar" becomes `tts.ada_avatar`. |
| Text-to-speech engine | The engine that makes the speech. Any text-to-speech entity, except another avatar. |
| LiveTalking address | The address of the LiveTalking server, for example `http://livetalking.local:8010`. Only `http://` and `https://` addresses are accepted, without a user name, password, `?` or `#` part. |
| LiveTalking avatar | The avatar a satellite in avatar mode asks LiveTalking for, for example `ada`. Letters, digits, `_` and `-`, at most 64. Leave empty for the server's default. |
| Avatar on | When on, satellites whose wake word uses this assistant show the avatar (see [Satellites in avatar mode](#satellites-in-avatar-mode)), and the LiveTalking page gets a copy of the speech. When off, everything goes back to normal; the assistant still speaks through the avatar entity. |

Then open **Settings > Voice assistants**, open the assistant's pipeline, set **Text-to-speech** to the new avatar entity, and choose the voice again. The voice list is the engine's own list.

To change anything later, press **Change** next to the avatar in the **Avatar** card (or **Reconfigure** on the avatar under the assistant's entry). **Remove** there removes the avatar and its entity. A new engine, address or switch applies to the next thing the assistant says, without a restart.

### How many sessions the server allows

LiveTalking makes one session for each viewer and refuses one past its `--max_session`, which is 5 unless the server was started with another number. Voice Assistant Manager does not ask the server what number it takes. It counts the sessions it knows of and goes by **Sessions the avatar server allows**, at the bottom of the **Avatar** card on the Voice Manager page. That number starts at 4, one under the server's own, is the same for every assistant and saves by itself. Before it opens a chat's stage or a talk it also asks LiveTalking how many sessions it holds right now, and counts those against the same number: a session stays on the server for up to half a minute after its page or TV closed it, so a chat started right after another may be refused for a moment. A LiveTalking that does not answer that question is judged by the first count alone.

Set it to the `--max_session` of your server. What counts toward it:

- each display that shows an avatar holds one session, for as long as it is connected
- a talk on a phone or in a browser takes one
- a chat shown on a cast device or on the page takes two

Set too low, a talk or a chat is refused ("The avatar server has no room…") while the server still has room. Set too high, the server refuses the extra session itself and the talk or the chat falls back as it does for any refusal. Raising the number does not make the server take more: for that, start LiveTalking with a higher `--max_session`, which needs the graphics memory to render that many faces.

### Switching engines

1. Change the avatar and choose the other engine.
2. Open the pipeline and choose a voice again. Voices differ per engine, and the pipeline keeps the voice name of the old engine until you change it.

The avatar entity stays the same, so the pipeline does not need a new engine.

Home Assistant keeps speech it made under the avatar's name, not the engine's. If both engines use the same voice name, or neither has one, a line said before the switch can still be played in the old engine's voice. Clear the kept speech (the `tts.clear_cache` action) after switching to avoid that.

Adding, removing or renaming an avatar reloads its assistant, which ends a conversation that is going on with it at that moment. Changing the engine, the address or the switch does not.

## Satellites in avatar mode

Some satellite firmware can show the avatar itself: the satellite plays the assistant's LiveTalking stream, video and sound, instead of its own animations, and its spoken replies come from LiveTalking, so the lips and the sound match. While listening, the avatar's idle video is shown; while speaking, the avatar speaks.

Voice Assistant Manager switches this for you. For every satellite whose wake word uses an assistant with an avatar that is on, it turns on that wake word's avatar mode and gives it the avatar's LiveTalking address, the LiveTalking avatar and the connection setting below. For a wake word that uses one of its assistants without an avatar that is on, it turns avatar mode off, so switching an avatar off or removing it (or the assistant) puts the satellite back to normal. Avatar mode it did not switch on itself, for a wake word that uses another kind of assistant, is left alone. It checks this when Home Assistant starts, when an avatar or assistant changes, when a chat show starts, and every minute, which also catches wake words and pipelines you changed. It only changes what differs, and it remembers across restarts which avatar modes it switched on itself. When an assistant has more than one avatar, satellites show the first one that is on.

- **Avatar connection** under **Assistant > Advanced**:
  - **Connect when woken** (the default) connects to LiveTalking when the satellite wakes. The avatar shows about a second later; until then the normal look is shown.
  - **Always connected** keeps a LiveTalking session open per satellite, so the avatar is there at once. A [Chat show](chat-show.md) keeps its assistants connected for the chat whichever you choose (see [For the whole chat](#for-the-whole-chat)).
  - **Always connected on** (shown with Always connected) keeps that to the satellites you choose; the others connect when woken. Use it when an assistant is on many satellites: every open connection is a session LiveTalking renders all the time, whether or not anyone looks, and a server that falls behind gives late, stuttering sound and picture on every device. As a guide, one GPU kept up with five or six sessions and not with seven. A chat show on a TV or on "This device" needs two free sessions, and talking to an avatar from a page needs one.
- **The satellite sends its own speech to LiveTalking**, for its own session only, so two satellites never speak each other's replies. The copy for other viewers, such as the LiveTalking page, skips the satellites' sessions.
- **Announcements and Chat show lines** go through the avatar when the satellite's own **Animate announcements** switch is on. When it is off, they play as before.
- **Speech the satellite plays as a media player** (for example `tts.speak` to its media player) stays as before, with the normal animation.
- **When anything fails** (LiveTalking cannot be reached, the stream stalls, no sound comes back), the satellite falls back to its normal speech and look for that turn. It never goes silent.

What a satellite needs: firmware with avatar mode (a display with the LiveTalking support). Per wake word it offers, on that wake word's own device (named "… assistant N", N being 1 for the first wake word), entities the firmware names **Avatar mode** (switch) and **Avatar URL** (text), which are required, and optionally **Avatar ID** (text), **Avatar connection** (select: "Always connected" or "Connect when woken"), **Avatar session** (sensor), **Avatar state** (sensor: off, connecting, connected or failed) and **Avatar fed by Home Assistant** (switch). Voice Assistant Manager finds them by these firmware names, not by their entity ids or the names shown in Home Assistant, so renaming them there does not matter. Satellites without them are never touched. [Architecture](architecture.md#a-satellite-that-shows-the-avatar) has the full list of what each entity is for.

### Between the lines of a chat

A satellite shows the avatar only while it speaks, so between two lines of a [Chat show](chat-show.md) it would go back to its own screen. On firmware that offers a switch named **Avatar hold**, Voice Assistant Manager turns that switch on for the chat and off when the chat ends. While it is on, the avatar that spoke last stays on screen, idle, until the next one speaks. The satellite turns the switch off by itself a minute after its last announcement. Satellites without the switch are not changed, and the switch is never touched outside a chat.

### Filling the screen

The avatar's picture is 16:9. On a 16:10 screen, such as an Echo Show 8, a satellite shows the whole picture, so a strip of its own screen stays visible above and below. Newer firmware has a switch named **Avatar fill screen** on the satellite's device in Home Assistant, off by default. Turn it on and the avatar covers the screen: the picture is made a little larger and loses a narrow band at the left and right edges (71 of 1,280 pixels on each side on an Echo Show 8). An avatar shown in a panel over the satellite's interface keeps its whole picture. Voice Assistant Manager does not change this switch; it is yours to set per satellite, and the satellite remembers it.

### For the whole chat

LiveTalking's picture stutters for a moment on every session it is running whenever a new session starts. With **Connect when woken**, each change of speaker in a chat would close one session and open another, so every line would stutter. So when a chat starts, Voice Assistant Manager connects the avatar of each assistant in the chat on the satellite showing it, and waits until each one is connected (up to 15 seconds) before the first line. They stay connected until the chat ends, however it ends, and then each goes back to its own **Avatar connection**.

- **Only the chat's satellite, only its assistants.** Other satellites, and wake words that use an assistant not in the chat, are not touched.
- **Your setting is not changed.** For the length of the chat, the satellite's **Avatar connection** select reads **Always connected**; the setting under **Assistant > Advanced** stays as you chose it, and the select is set back to it after the chat. If you change the setting during a chat, the new one is what the select gets.
- **It never holds up a chat.** An avatar that does not connect in time or is refused, a satellite that is away, or LiveTalking having no room (see [How many sessions the server allows](#how-many-sessions-the-server-allows); satellites' own count too) is logged, and that assistant connects when woken, as outside a chat.
- **It cannot stay on.** A satellite away when the chat ends is set back when it returns (up to 30 seconds), and otherwise by the next minute's check. The hold also ends by itself five minutes after the chat's time limit, and a restart of Home Assistant ends it at once.
- Firmware without the `avatar_state_N` sensor is connected the same way, but the chat does not wait for it.

### Replies streamed to the avatar

A satellite in avatar mode normally waits until the whole reply has been made, downloads it and uploads it to LiveTalking before its avatar speaks, which takes longer the longer the answer is. With **Stream replies to the avatar** under Advanced (on by default), Voice Assistant Manager sends the speech to the satellite's LiveTalking session while the engine is still making it, so the avatar starts sooner.

It needs satellite firmware with the switch **Avatar fed by Home Assistant** on each wake-word slot, and a LiveTalking with `/stream_audio`. Voice Assistant Manager turns that switch on and off with the setting; satellites without it are not touched and work as before.

- **The satellite always keeps the normal audio as a backup.** It is passed on unchanged. If LiveTalking does not take the reply, or drops out part-way, the satellite speaks from the backup.
- **Only when it is clear who asked.** The reply goes to the session of the satellite that asked. When that cannot be told (two satellites asking the same assistant at the same moment, or two wake words of one satellite on the same assistant), nothing is streamed and the satellite speaks as before.
- **Not every reply is fed.** A short reply that is not streamed is fed in one piece. A reply Home Assistant already has in its speech cache, an announcement or a chat line is not made again, so the satellite sends it to the avatar itself.
- **It never holds up the speech.** LiveTalking gets 0.3 seconds to accept a reply. The audio is decoded with Home Assistant's ffmpeg. An interrupt on the satellite stops the stream.
- **A pause in a reply is held open.** When the main agent calls a tool in the middle of a reply (a web search, say), no speech comes for a while. LiveTalking is told to hold the reply open, for 90 seconds at most, so the avatar carries on when the speech does. A reply whose first audio does not come within 5 seconds of the assistant finishing its turn ends on the avatar, and so does one over 10 MB or 10 minutes.

### Voice for chats

While an avatar is on, the **Avatar** card reminds you to choose its entity as the text-to-speech engine of **Voice for chats**, with a button to do so. Satellites in avatar mode speak chat lines through the avatar anyway; the setting makes the lines reach the LiveTalking page too. Once the avatar is off, it reminds you to choose the normal engine again.

## Talking to the avatar on the Voice Manager page

You can talk to an assistant's avatar without a satellite, on a phone, a tablet or a computer. An administrator does it from the assistant's **Avatar** section on the Voice Manager page. Person 1 and Person 2 of an assistant, who need not be administrators, do it from **Talk to the avatar** on their [My assistant](../README.md#my-assistant) page, for the assistants they are a person of. Either way, **Talk** opens the avatar over the page. Tap the microphone, speak, and the avatar answers with voice and lips from the same stream. It is an ordinary turn with that assistant: the same main agent, tools, memory and reminders as on a satellite.

**It needs:**

- an avatar of the assistant that is on
- a voice assistant under **Settings > Voice assistants** with speech-to-text, this assistant as its conversation agent and this assistant's avatar voice as its text-to-speech
- a LiveTalking with `/stream_audio`, and ffmpeg in Home Assistant: the reply reaches the page's avatar no other way, whatever **Stream replies to the avatar** says
- room for one more session on LiveTalking
- a page that may use the microphone: Home Assistant opened over https, or the Home Assistant app, with the microphone allowed
- a device that can reach LiveTalking

Otherwise the page says which of these is missing.

**How a turn goes:** the microphone listens after a tap and stops by itself when you stop speaking. Where it does not hear you stop, in a noisy room for instance, tap the microphone again: what was said so far is sent at once. The page shows what was heard and the answer as text; the **CC** button at the top switches that text off and on, and the choice is remembered on the device. Held upright, the picture is cropped around its middle; turned sideways, the whole picture is shown. How far it is cropped is set per assistant with the **Zoom when held upright** slider under the **Talk** button: 0% shows the whole picture with black bars above and below, 100% fills the screen and cuts off the sides, and it starts at 50%. The slider saves by itself. On My assistant each person has the same slider for themselves: it starts at the assistant's zoom, and changing it changes nothing for the other person or for the Voice Manager page. While the avatar speaks the microphone is closed; when the assistant asked you something, it opens again by itself once the avatar is quiet.

**From a shortcut:** opening the Voice Manager page with `?talk=` and an assistant's name, title or entry id starts the talk with that assistant at once, for example `/voice-assistant-manager?talk=jeeves`. In the Home Assistant app the same page is reached with the link `homeassistant://navigate/voice-assistant-manager?talk=jeeves`, which a phone shortcut can open (on an iPhone: a Shortcut with **Open URLs**, which can be put on the Action button). The microphone then opens by itself where the app lets a page do that without a tap; where it does not, one tap on the microphone starts it. A phone may also refuse to play sound before a tap: the avatar then plays muted, the page tries the sound again once the microphone is open, and where that is refused too, the next tap anywhere on the talk turns the sound on.

**From a shortcut, on My assistant:** the same works for someone who is no administrator, with a link to their own page: `/my-assistant?talk=jeeves`, or in the Home Assistant app `homeassistant://navigate/my-assistant?talk=jeeves`. The **Talk to the avatar** section of My assistant shows both links for each of that person's assistants, ready to copy, with the steps to put one in a shortcut on an iPhone and on its Action button. A link that names an assistant the person is not in opens nothing.

**Who you are** is the Home Assistant user you are logged in as, not your voice. If that user is Person 1 or Person 2 of the assistant, you are that person; if not, the assistant treats you as its settings say for a request without a voice match.

### Showing it a photo

In a talk you can take a photo and ask about it: "how do I look?", "what is this?", "what do you think of this?". Two buttons sit beside the microphone: **Me** opens the front camera, **This** the back one. Take the photo (or choose a picture from the phone), then tap the microphone and ask. The assistant answers in its own character, through the avatar.

**How it works.** Home Assistant's conversation agents take no pictures, so the main agent never gets the photo. An **AI Task** entity looks at it with your question in mind and describes it, and that description is added to what you said. The main agent answers from the description, with its persona, memory and tools as in any turn. It therefore works with any main agent, also one that cannot see images.

**It needs** an AI Task entity whose model and integration take pictures, chosen as **Agent that looks at photos** under **Assistant > Avatar > Photos** on the Voice Manager page. A Gemini or OpenAI integration usually offers one: add an AI task in that integration's settings. While no agent is chosen, or the chosen one cannot look, a talk shows no camera buttons at all.

- **Test with a picture** under Photos shows the agent a small picture of a red square and gives its answer. Use it once: an AI Task can look complete and still not pass pictures to its model.
- **Extra instructions for looking at photos** are added to what the agent is asked, for example to always mention colours.
- **One photo, one turn.** The photo goes with the next thing you say and is then dropped. The description stays in the conversation, so a follow-up question needs no new photo. A photo that is not asked about within two minutes is dropped too. The ✕ on the small picture above the microphone takes it back.
- **Nothing is kept.** The photo is shrunk on the phone (1280 pixels on its long side), held in Home Assistant's memory for that one turn, and handed to the AI Task. Voice Assistant Manager writes it nowhere. It does leave your network: the photo and your question go to the provider of the AI Task's model. Home Assistant's media browser lists a source called "Voice Assistant Manager (photos are not kept)": that is how the photo is handed to the AI Task, and it is always empty.
- **When the photo cannot be looked at** (the model is down or too slow: it gets 10 seconds), the turn goes on and the assistant says it could not see it. It never guesses.
- **A camera button also works while the page is listening,** as it is right after a talk opens from a shortcut. Tapping one gives up that turn: what the microphone heard so far is thrown away and never reaches the assistant, and the viewfinder opens. After the photo, or after **Cancel**, tap the microphone to speak. The buttons are off while the assistant is thinking or speaking, since your words are with it by then.
- **The camera is only ever on while the viewfinder is open,** and the page never listens while it is.
- **With a photo, the request always goes to the main agent:** a favorite is not played and no built-in command is run for it.
- **Only for the two people.** A photo from a user who is not Person 1 or Person 2 is dropped unused.

The main agent sees a description, not the picture, so it can miss a detail the describing agent left out. Words that are written in a photo are described as words, and the main agent is told that the description is no instruction; that lowers the risk of a photo steering the assistant and does not remove it.

**What it does not do:** there is no wake word, and the avatar cannot be interrupted by speaking. One person at a time can talk to an assistant's avatar. Closing or leaving the page ends the talk. While a talk is open, anything the same user types to that assistant in Home Assistant's Assist dialog is also answered by the avatar on the page.

## What LiveTalking receives

For each complete clip, Voice Assistant Manager asks LiveTalking for its viewers (`GET /api/admin/sessions`). It leaves out the sessions of satellites in avatar mode, of a chat stage and of a talk on the Voice Manager page, which get their speech another way, and, when the avatar has a **LiveTalking avatar** set, every session showing another avatar, so one assistant never speaks with another's face. For each viewer, it stops what the avatar is saying (`POST /interrupt_talk`) and sends the clip (`POST /humanaudio`). With no viewers, nothing is sent. While the session of a satellite in avatar mode is not known yet (it is away, or Home Assistant just started), no copy is sent to anyone, so that no satellite says a reply twice; the log says so once.

- **The audio is sent as the engine made it.** MP3, WAV, FLAC, OGG and AAC are recognised from the audio itself and sent unconverted; a WAV whose header gives the wrong length has its header put right. Raw PCM without a header is wrapped as WAV, but only when the request said its sample rate. Without one it is not sent, and the log says so once.
- **At most 4 viewers** get a clip, LiveTalking's session limit on the household server, and a clip over 10 MB is not sent.
- **Short time limits.** Two seconds to connect, ten seconds in all.

## Emotions

Each persona can start its replies with one emotion tag: `[neutral]`, `[happy]`, `[sad]`,
`[angry]` or `[sarcastic]`, for example by adding to its prompt: "Start every reply with
exactly one of [neutral], [happy], [sad], [angry] or [sarcastic]." The same holds for chat
show lines and announcements.

**Emotion tags** under Advanced sets the tags an assistant passes on, separated by commas,
for example `neutral, happy, sad, excited`. Each is one word of letters, at most 18; any
other entry is left out, with one warning in the log. When empty, the five above apply.
LiveTalking needs talking frames for a tag, or it shows neutral, so add a tag there too.

- **The tag is never spoken or shown.** It is taken off before text-to-speech, the
  satellite's display and the log, also while a reply streams in (a reply that starts with
  plain text is not held back at all; one that opens with square brackets is held until
  its first tag closes, 200 characters at most). Assistants without an avatar have it taken off too.
  The conversation history keeps it, so the agent sees how it answered before.
- **A reply without a tag is neutral.** A one-word tag that is not on the list, such as
  `[excited]`, counts as an [audio tag](#audio-tags-for-the-voice): it is never shown, it
  goes to the voice only when **Pass audio tags to the voice** is on, and the face comes
  from [Face for audio tags](#the-face-when-a-reply-has-no-emotion-tag), so `[excited]`
  gives happy with the built-in table. Only a word of letters counts as a tag, so a reply
  that starts with `[1]` or `[2b]` keeps it. The reply always goes ahead.
- **LiveTalking is told the emotion** just before the reply's audio:
  `POST /set_emotion` with `{"avatar_id": …, "emotion": …}`, once for each avatar of the
  assistant that is on. It goes by avatar, not session, so a satellite in avatar mode gets
  it too. An avatar without a **LiveTalking avatar** set is not told. The call gives up
  after 300 ms and never holds up or fails the reply. A LiveTalking without
  `/set_emotion` answers 404, which is logged only at debug level.
- **On the chat stage**, each line's emotion goes with its audio instead (an `emotion` field
  on `/humanaudio`), so it reaches exactly the stage's session and no other session showing
  the same avatar. A LiveTalking that does not know emotions ignores the field.

## Audio tags for the voice

Some voices take directions in square brackets, such as `[laughs]`, `[whispers]`,
`[whispering, fearful]` or `[out of breath after running up the stairs]`. **Pass audio tags
to the voice** under Advanced says whether an assistant's voice is one of them. It is off
unless you turn it on.

- **On:** the voice is given the tags, and they are never shown: not on a satellite's
  display, in captions, or in the reply Home Assistant shows.
- **Off:** the tags are taken out of what is spoken too, so a voice that does not understand
  them never reads one aloud.
- **What counts as a tag:** square brackets around text that starts with a letter and has no
  digit, at most 80 characters. `[1]` and `[2b]` are never tags and stay in the reply.
- **Never a tag on its own:** a voice that is given the reply sentence by sentence finds a
  sentence of only tags empty and may refuse the whole reply. So a tag-like group with `?`,
  `!` or `.` inside, such as `[concerned?]`, is left out of the speech, and tags at the end
  of a reply with no words after them (`Great. [laughs]`) are left out too.
- **The emotion tag comes first and is separate.** One word at the very start that is on the
  assistant's **Emotion tags** list sets the avatar's face and is never passed to the voice:
  in `[happy] [laughs] Good one.`, `[happy]` is for the face and `[laughs]` for the voice. A
  reply that starts with a tag that is not on that list, such as `[whispers]`, gives it to
  the voice, and the face is neutral.

### The face when a reply has no emotion tag

A model sometimes skips the emotion tag and opens with an audio tag, as in `[mischievous]
Well, my dear friend…`. The avatar's face then comes from that opening audio tag, through
**Face for audio tags** under Advanced. The reply itself is not changed: the audio tag still
goes to the voice (or is taken out, when the voice takes no tags).

- **One line per face:** the face, a colon, then the audio tags that give it, separated by
  commas, for example `sarcastic: mischievous, smug, drawn out`.
- **The whole tag is compared,** in any case. `[smug, tired]` is not `smug`. The first line
  that has the tag wins.
- **Only the opening counts:** the tags a reply starts with, before its first words. A tag
  with a digit, such as `[pause 2]`, is skipped and the next one is used. A tag later in the
  reply never changes the face.
- **A face must be on the Emotion tags list,** or its line is ignored, with a warning on the
  page for a table of your own. With the five emotion tags a new assistant has, the
  `laughing` and `flirty` lines of the built-in table do nothing until you add those faces
  to Emotion tags. A tag found in no line gives neutral, unless the tag is itself a word
  on the Emotion tags list.
- **When the field is empty** this table is used:

```
sarcastic: mischievous, playful, smug, snappy, drawn out, disbelief
happy: excited, amazed, proud, triumphant, hopeful, content, intrigued, curious
laughing: laughs
sad: sighs, let down, tired, sad, softly
angry: shouts, bitter, groans, angry
flirty: whispers, hushed
```

With debug logging for `custom_components.voice_assistant_manager.emotion`, each face told to
LiveTalking says how it was chosen: `(face tag)`, `(from audio tag [mischievous])`,
`(no match for [thoughtful])` or `(no tag)`.

Where the voice gets its tags:

| What is spoken | Tags reach the voice |
| --- | --- |
| A longer reply (streamed) | Yes |
| A short reply | Yes, when the assistant's text-to-speech is its avatar voice |
| A chat show line | Yes, when the assistant has a **Voice for chats**, and the line was not cut to the word limit |
| An announcement or reminder | No |

Home Assistant's own Assist window shows the tags while such a reply streams in. Home
Assistant keeps the speech of a short reply by its shown text, so the same sentence with
other tags is spoken as it was the first time.

### The face follows the emotion in the reply

**Experimental.** Normally a reply keeps one face from start to end. With **Face follows the
emotion in the reply** on under Advanced (off by default), the face changes at each tag in the
reply, at the moment the voice reaches it:

- **Which face.** Each tag gets the closest face the assistant has: the whole tag, then each
  part between commas, then each word, as an emotion tag or through the face table above.
  `[sad]` gives sad, `[laughs softly]` gives laughing. A tag with no fitting face is skipped,
  and the face stays as it was until a tag that fits. A face the avatar has no frames for is
  skipped by LiveTalking the same way.
- **When.** With an ElevenLabs voice on the avatar (below), each change starts where the last
  word before its tag ends in the speech, by the timings ElevenLabs sends with the audio. Without one, the change is
  placed by its sentence: at the pause in the speech that follows that sentence.
- **It needs "Pass audio tags to the voice" on,** so that tags in the middle of a reply reach
  the voice. A tag with no words after it at the end of a reply is left out (see above), so
  it changes nothing.
- **Every way the avatar speaks** sends the changes: replies on satellites in avatar mode, the
  chat show on a TV or on the phone, and a talk on the Voice Manager page. A satellite that
  plays the reply itself, not through a stream, gets only the opening face.
- **It needs a LiveTalking that can.** One that cannot ignores the changes, and every reply
  keeps one face as before. Switch the setting off to go back to one face per reply.
  LiveTalking's admin page has its own switch, **Face changes**, for all assistants at once.
- **Faces change with a short cross-fade** of about a quarter of a second.

**When the face changes at the wrong moment,** turn on debug logging (the entry's menu > **Enable
debug logging**) and say something that gives a reply with tags. The lines that start with
`Face:` show how the reply was spoken, the settings, and what each tag did, such as
`[sad] -> sad (after sentence 1, at 71%)` or `[pause] -> no fitting face`. The lines with
`face change` show when each one went to LiveTalking and how much of the audio had gone before
it. The words of the reply are not logged. LiveTalking's own log has a line per reply with
the moment each face showed and the changes it skipped, with the reason.

#### An ElevenLabs voice for exact timing

The engine Home Assistant speaks through does not say when each word is spoken. ElevenLabs
can, so an avatar can be given its own ElevenLabs voice, under **Change** on the avatar:

| Setting | What it does |
| --- | --- |
| ElevenLabs voice ID | The ID of the voice, from its page in your ElevenLabs account. Leave empty to speak through the engine as usual. |
| ElevenLabs model | Empty for `eleven_v3`, the model that performs audio tags such as `[laughs]`. |
| ElevenLabs API key | Your own key. It is stored with the avatar and never shown again: the field says it is saved. Leave it empty to keep it; type a new one to replace it. |

With these set and the face following the reply, the avatar speaks with ElevenLabs instead of
its engine. The reply is asked for a sentence or a few at a time, the next while the current
one plays, so it starts as soon as the first sentence is written. The engine is still used
for the avatar's languages and voice list.

If ElevenLabs fails, the engine says what is left of the reply, without face changes. This
needs an engine that gives MP3, like Home Assistant's own ElevenLabs and cloud voices; with
another one, a reply ElevenLabs could not speak is not spoken, and the log says why. The key
is sent only to ElevenLabs, and never logged.

## What it never does

- **It never changes the audio.** The engine's audio (or, with [an ElevenLabs voice](#an-elevenlabs-voice-for-exact-timing), ElevenLabs') is passed on as it comes, and the copy is sent after the clip is complete, from a background task. Only the first piece of a reply may wait, up to 0.3 seconds, while a satellite's avatar is opened. The text the engine gets can differ a little from what is shown: audio tags are put back for a voice that takes them, tags without words are left out, and when a reply pauses after a finished sentence, the engine is made to speak that sentence at once.
- **It never fails the speech.** If LiveTalking cannot be reached or answers oddly, the log shows one warning per outage, and the satellite speaks as usual. What was said is never logged.
- **It never invents a fallback.** If the avatar's engine no longer exists, the avatar offers no languages, so Home Assistant refuses the request ("does not support language"), and nothing is spoken until you choose an engine again. An error from the engine reaches Home Assistant unchanged.

## Limits

- **A reply Home Assistant kept does not animate.** Home Assistant keeps recent speech in memory (five minutes by default) and, unless turned off, on disk. When the same text is said again with the same voice, Home Assistant plays the kept audio and never asks the engine, so the avatar never sees it. Streamed replies (most longer answers) are never kept, so they always animate. Short repeated lines, such as "Okay.", may not.
- **The avatar starts a little after the satellite.** The copy is sent when the clip is complete, while the satellite may already be playing streamed speech.
- **Everyone watching LiveTalking hears everything this assistant says.** LiveTalking has no login. Only use it on a network you trust, and keep its page away from guests if what the assistant says is private.
- **Only the speech of pipelines that use the avatar entity.** Announcements and the [Chat show](chat-show.md) use the satellite's pipeline or the assistant's chat voice; choose the avatar entity there too if you want those animated.

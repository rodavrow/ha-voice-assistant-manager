# Settings

Part of the Voice Assistant Manager documentation. Back to the [README](../README.md).

These are the settings of one assistant. They are the same on the [settings page](../README.md#the-settings-page) and in the Configure dialog (**Settings > Devices & services > Voice Assistant Manager > Configure**), with these differences:

- The page groups the main agent, the assistant name, the built-in commands, the chat show settings, the avatar and Advanced under **Assistant**, and shows some fields only once their switch is on (the memory fields, the refusal agent, the near-miss fields).
- The Configure dialog is a menu of **Settings**, **Calendars** (the calendars that are watched, see [Calendar announcements](calendars.md#add-a-calendar)) and **Memory** (the remembered facts, see [Memory](memory.md)).
- Two switches are on the Overview of the page only, and are for all assistants: **Show this page in the sidebar** and **Show which assistant is speaking** (see [Chat show](chat-show.md#showing-who-speaks)).

Changes apply to the next request. No restart is needed.

## Agents

| Setting | What it does |
| --- | --- |
| Main agent | Answers Person 1 and Person 2, with its normal tools. |

## Built-in commands

| Setting | What it does |
| --- | --- |
| Try built-in commands first | On by default. A request that exactly matches one of Home Assistant's own commands is carried out at once, without the main agent. Recognised speakers only. Not for the answer to a question the assistant just asked: that goes to the main agent. |
| Leave questions and music searches to the main agent | On by default. State questions ("is the door closed") and play-music requests go to the main agent even when a built-in command matches. |

### Timers and commands for later

Timers are Home Assistant's own, and the built-in commands set them: "set a timer for 10 minutes", "add two minutes to the pasta timer", "cancel the timer". From Home Assistant 2026.12, a satellite that supports timers keeps them in a timer list entity, which you can show on a dashboard and use in automations. Like every built-in command, the timer commands are for recognised speakers only. The dashboard card and the timer list's actions are Home Assistant's and do not go through the assistant.

"Turn off the kitchen light in 5 minutes" is a built-in command too. Home Assistant holds the command in a timer and, when that ends, sends "turn off the kitchen light" to the assistant again. Nobody is speaking at that moment, so there is no voice to match. The assistant therefore keeps, in memory, which person it accepted the command from, and carries it out as theirs when it comes back from the same satellite with the same words. Things to know:

- Nothing is spoken when the command runs. Home Assistant does not play the reply.
- A command that fails then is only reported in Home Assistant's log.
- A restart of Home Assistant drops the timer and with it the command.
- When the main agent sets a command for later with its own tools (Home Assistant 2026.12 gives it one for that), Home Assistant sends the command straight to the main agent when the time comes. It runs with the main agent's tools, but without this assistant: no persona and no memory.
- A reminder is something else: it is spoken, by the right assistant, to the right person. See [Reminders](reminders.md).

## Memory

| Setting | What it does |
| --- | --- |
| Remember things about the people who live here | Turns memory on for this assistant. Needs the agent below. |
| Agent that decides what to save | Reads each exchange after the reply has been given. Must exist, and may not be the main agent, another assistant or an agent that can control the home. One that is the main agent or an assistant is refused on every save; the rest is checked while memory is on. Give it no tool providers. It is checked again before each use. When it is refused, remembered facts are still used and nothing new is saved. |
| Save important facts without being asked | On by default. When off, only "remember" and "forget" requests change the memory. |
| Most facts kept per list | 10 to 200, default 50. Over it, the oldest facts the memory agent judged worth keeping are dropped; facts a person asked for are never dropped, up to the fixed limit of 200. Also the most facts shown to the main agent about a person in one reply. See [Memory](memory.md). |
| Use the lists shared by all assistants | On by default. Read the shared lists, and save to them when the person asks for all assistants to remember something. |
| Share what each person tells it with the other person | On by default. The assistant knows what either person told it, whoever is speaking, except facts a person asked to keep private. When off, a person's facts are only used when that person speaks. |

## Reminders

| Setting | What it does |
| --- | --- |
| The main agent can set reminders | Off by default. Adds reminder rules to the main agent's prompt, including who is speaking, keeps reminders out of memory, and corrects a reply that confirms a reminder that was not set. See [Reminders](reminders.md). |
| The main agent can cancel reminders | On by default. Tells the main agent it may cancel a reminder, one-off or repeating, with the `cancel_reminder` tool, and replaces a reply that says a reminder is cancelled when the tool did not cancel one. Off: the main agent is told it cannot, and to point to the reminder calendar. To make sure it never can, also stop exposing `script.cancel_reminder` to Assist. See [Cancelling a reminder](reminders.md#cancelling-a-reminder). |
| Assistant name | The name this assistant goes by in reminders. When empty, the first word of the assistant's name. See [Assistant names](reminders.md#assistant-names). |
| Announcement agent (no tools) | Writes every line this assistant announces: spoken reminders (the `compose_announcement` action) and [calendar events](calendars.md). No tool providers, and not the main agent or an assistant. It may not be able to control the home. One that is the main agent or an assistant is refused on every save. Whether it exists and cannot control the home is checked when you save, only while reminders are on or calendars are watched, and again before each use; when it is refused, announcements fall back to plain text. When empty, the agent that writes the refusal is used. |
| Extra instructions for announcements | Applies to spoken reminders and to calendar events alike, although it sits under Reminders. Added after the recipient's persona and in front of the built-in instructions. See [Steering the style of the line](calendars.md#steering-the-style-of-the-line). |
| Reminder calendars of Person 1 | The calendars that hold Person 1's reminders, for example "Alex Reminders" and "Alex Reminders (announce)". [My assistant](../README.md#my-assistant) lists reminders from these. Needs Person 1's Home Assistant user. A calendar may belong to one user only, across all assistants, and may not also be a household calendar. |
| Reminder calendars of Person 2 | The same, for Person 2. |
| Reminder calendars of the household | The calendars that hold reminders for both. The same calendar may be listed in several assistants. |
| Line spoken when a reminder could not be set | Replaces a false confirmation. When empty, a plain line is used. |

## Favorites

| Setting | What it does |
| --- | --- |
| Use favorites | Off by default. Switches favorites on for this assistant: while it is off, the assistant does not use favorites at all, by voice or through the main agent's tools. When on, a request that is exactly "play" and a favorite's name ("play Radio 2", "play Radio 2 on the Denon") plays it at once, for Person 1 and Person 2 only, before the built-in commands and without the main agent. Each person's own favorites are shared by every assistant with this on. Other wordings, saving and forgetting need the Voice Assistant Manager tools switched on for the main agent. See [Favorites](favorites.md). |

The lists themselves, and the **Speakers** (which speaker plays a favorite on each satellite when none is named), are in the **Favorites** section of the Voice Manager page, not in the Configure dialog. Speakers are the same for every assistant.

## Chat show

Found under **Assistant** on the settings page. Used only when this assistant talks with another one in a [chat show](chat-show.md), never in normal conversations.

| Setting | What it does |
| --- | --- |
| Character for chats | How this assistant behaves in a chat, up to 2000 characters. A good start is the personality part of the main agent's prompt, without anything about controlling the home or tools. When empty, **Extra instructions for announcements** is used. |
| Voice for chats: text-to-speech engine | The engine that speaks this assistant's chat lines. When empty, the speaker's own voice is used. A media player without one uses Home Assistant's default text-to-speech engine. |
| Voice for chats: voice | The voice to ask the engine for. Optional. The Voice Manager page lists the voices of an engine that names them; otherwise type the voice as the engine expects it, which is often its id and not its name. |

## Photos

Found under **Assistant > Avatar** on the settings page, next to **Talk**. Used only when someone [shows the avatar a photo](avatar.md#showing-it-a-photo) in a talk on the Voice Manager page.

| Setting | What it does |
| --- | --- |
| Agent that looks at photos | An AI Task entity whose model and integration take pictures. It describes a photo, and the main agent answers from that description. When empty, photos are off and a talk shows no camera buttons. The page says so when the chosen agent does not exist, cannot generate text or does not take pictures, and **Test with a picture** tries it. The photo and what the person said go to that model's provider. |
| Extra instructions for looking at photos | Added to what the agent is asked when it describes a photo, up to 500 characters. The assistant's own style belongs in the personas: this agent only describes. |

## Avatar

Found under **Assistant** on the settings page. An avatar is a lip-sync face for this assistant: a text-to-speech entity that speaks through the engine you choose and sends a copy of the speech to a LiveTalking server. Add, change or remove it there. The card's own **Save** stores the avatar at once; it does not need **Save changes**. See [Avatar](avatar.md).

## Calendars

| Setting | What it does |
| --- | --- |
| Script that speaks | Called for every calendar event that is due. See [Calendar announcements](calendars.md). When empty, only an event is fired. |
| All-day events are announced at | The time of day for a calendar that has no time of its own. 09:00 unless you change it. |
| Catch up after a restart for at most | Events that became due while Home Assistant was off are still announced when they are less than this many hours late. 0 to 48, 3 unless you change it. |

## Person 1 and Person 2

| Setting | What it does |
| --- | --- |
| Name | Put in front of that person's messages in the shared history. |
| Home Assistant user | A typed request (phone app, browser, REST) made while logged in as this user counts as this person, whatever device it names. See [Phone app and browser](../README.md#phone-app-and-browser). |
| Persona | Instructions added to the main agent's prompt when that person speaks. |

## Unknown voices

| Setting | What it does |
| --- | --- |
| How to answer | A refusal written by an agent without tools (the default), or fixed lines only. |
| Agent that writes the refusal | Must exist and have no tool providers. It may not be the main agent or another assistant of Voice Assistant Manager, and may not be able to control the home: saving is refused. It is checked again before each use. When it is refused, unknown voices get the fixed lines. See [An agent was refused](troubleshooting.md#an-agent-was-refused). |
| Instructions for the refusal | What the refusal agent is told about the person speaking. |
| Fixed lines | One per row. Used when fixed lines are chosen, and as a fallback when the refusal agent fails or takes longer than 6 seconds. |

During a [chat show](chat-show.md#joining-in-and-stopping), and for a short while after it, an unknown voice on the chat's satellite joins the chat as a guest instead.

## Almost recognised

| Setting | What it does |
| --- | --- |
| Ask to try again on a near miss | Off by default. Turns the "you sound familiar" reply on. It is given when the satellite matched this turn's voice as unknown and its score is at or above the setting below. |
| Lowest score that counts as a near miss | 0 to 1, default 0.5. Compared with the satellite's last speaker score sensor (an entity on the satellite's device whose id ends in `_last_speaker_score`). |
| Instructions for the try again reply | What the refusal agent is told for this reply. When empty, the instructions for the refusal are used. The same agent and the same "How to answer" choice as for unknown voices apply. |
| Fixed try again lines | One per row. When empty, the fixed lines for unknown voices are used. |

## Advanced

| Setting | What it does |
| --- | --- |
| Shared history rule | Added to the main agent's prompt after the persona. Use it to explain the name labels. |
| When the main agent fails, say | Spoken when the main agent cannot answer, for example because its AI provider is down, instead of ending the turn in silence. When empty: "Sorry, I can't think right now. Please try again in a moment." The error is still logged. |
| The voice match arrives within | Seconds after the satellite starts listening for the turn, 0 to 15. The start is taken from the satellite itself (its `assist_satellite` entity going to listening, or its "Last wake word" sensor), and from the helper becoming `pending`. Until then a turn whose helper says `pending`, or still holds the match of an earlier turn, waits for the voice match; after a longer request it has already arrived, so nothing is waited for. Without a match of its own by then the request is refused with "Sorry, I can't tell who is speaking right now. Please try again in a moment.", unless it answers a question the assistant asked (next setting). A match from an earlier turn does not count: see [Setting it up by hand](../README.md#setting-it-up-by-hand). Default 6. LANovo and EchoLocal displays match 4.6 to 5.5 seconds after the wake word. Replaces "Wait for the voice match", which counted from the end of speech. |
| A question may be answered within | Seconds after a turn whose reply asked a question, 0 to 300. Within that time the answer on the same satellite counts as the same person's, also without a voice match. Every other turn needs a voice match of its own. Default 60; 0 switches it off, so an answer is refused unless the satellite matches it. |
| A device without speaker recognition is | Who to assume when nothing else decides: a request with no helper and no user (an automation, say), a VoIP phone call, or a typed request when no user is chosen under Person 1 or Person 2. A new assistant proposes **An unknown voice**, so nobody is assumed. Settings saved before that choice existed mean Person 1, as they did. A satellite that has speaker sensors but no helper is never assumed to be a person, whatever is set here: it is refused, and the log says which helper is missing. |
| Emotion tags | The tags this assistant's avatar is told about, separated by commas. A reply that starts with one, such as `[happy]`, tells LiveTalking that emotion; the tag is never spoken or shown. Each tag is one word of letters, at most 18. When empty: neutral, happy, sad, angry, sarcastic. See [Emotions](avatar.md#emotions). |
| Pass audio tags to the voice | Off by default. For a voice that understands directions in square brackets, such as `[laughs]` or `[whispers]`. On: the voice is given the tags and they are never shown. Off: the tags are taken out, so no voice reads one aloud. See [Audio tags for the voice](avatar.md#audio-tags-for-the-voice). |
| Face for audio tags | Which face the avatar shows when a reply opens with an audio tag and no emotion tag: one line per face, the face, a colon, then the audio tags that give it. A face must be on the Emotion tags list, or its line is ignored. When empty, the built-in table shown in the field is used. See [The face when a reply has no emotion tag](avatar.md#the-face-when-a-reply-has-no-emotion-tag). |
| Face follows the emotion in the reply | Off by default. Experimental. On: the avatar's face changes at each tag in the reply, when the voice reaches it, to the closest face the assistant has; a tag with no fitting face is skipped. Needs **Pass audio tags to the voice** on, and a LiveTalking that can; an older one ignores it. Exact timing needs an ElevenLabs voice on the avatar. See [The face follows the emotion in the reply](avatar.md#the-face-follows-the-emotion-in-the-reply). |
| Stream replies to the avatar | On by default. For satellites in avatar mode whose firmware has the switch "Avatar fed by Home Assistant": a reply goes to the satellite's avatar while it is still being made, so the avatar starts speaking sooner. Off: the satellite waits for the whole reply and sends it to the avatar itself. See [Replies streamed to the avatar](avatar.md#replies-streamed-to-the-avatar). |
| Avatar connection | For satellites in [avatar mode](avatar.md#satellites-in-avatar-mode). **Connect when woken** (default): the satellite connects to LiveTalking when it wakes, about a second before the avatar shows. **Always connected**: the avatar is there at once, and each satellite keeps a LiveTalking session open. |
| Always connected on | Shown with **Always connected**. The satellites that keep this assistant's avatar connected; the others that use it connect when woken. Empty (default): every satellite that uses this assistant. Each open connection is a LiveTalking session that renders all the time, and a server keeps up with only a few: see [how many sessions](avatar.md#satellites-in-avatar-mode). |

## What the main agent is told

Every request that reaches the main agent starts its extra instructions with "The person speaking now is Alex." (the person's name, or "Person 1" or "Person 2" when no name is set). The rest follows in this order, and each part is left out when it is empty:

1. The persona of that person.
2. What the assistant remembers.
3. The shared history rule, and the memory rules.
4. The reminder rules.
5. Any extra instructions that came with the request.

The first line is always there, so the prompt is never empty. Home Assistant reuses the previous turn's extra instructions when a turn has none, and this keeps the last speaker's persona and facts from leaking into the next turn.

If the assistant cannot work out who is speaking, the main agent is not asked at all. When the lookup itself fails, the reply is "Sorry, I can't help you." When a satellite gave no voice match for the turn, it is "Sorry, I can't tell who is speaking right now. Please try again in a moment." See [Limits](limits.md).

## Example texts

Say the household is Alex and Sam, and the assistant is a sarcastic butler.

**Person 1 persona**

> The person speaking is Alex. Their partner is called Sam. Behave exactly as your main instructions say. Use their name only when it comes naturally, not in every reply.

**Instructions for the refusal**

> You do not know the person speaking. They are not part of this household. In your usual style, politely and drily refuse to help. Do not carry out the request and do not give out any information about the house or the people who live in it. One or two sentences at most.

**Fixed lines**

```
I'm afraid I only take instructions from the household.
We have not been introduced, so the answer is no.
```

**Shared history rule**

> The conversation history is shared by the household. Every user message starts with the name of the person who said it, followed by a colon. Answer only the person named at the start of the latest message. Never start your own reply with a name and a colon, and never read these labels aloud.

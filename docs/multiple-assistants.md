# More assistants than wake-word slots

Part of the Voice Assistant Manager documentation. Back to the [README](../README.md).

A satellite listens for a limited number of wake words, often two, and each one starts one assistant. You can still have more assistants than that and choose which ones are live.


```mermaid
flowchart LR
    subgraph Kitchen satellite
        K1[Wake word 1]
        K2[Wake word 2]
    end
    subgraph Office satellite
        O1[Wake word 1]
        O2[Wake word 2]
    end
    K1 --> P1[Pipeline for jeeves] --> R1[Assistant jeeves]
    O1 --> P1
    K2 --> P2[Pipeline for ada] --> R2[Assistant ada]
    O2 --> P3[Pipeline for hal] --> R3[Assistant hal]
    subgraph Not live
        R4[A fourth assistant,<br/>settings and memory kept]
    end
```

Here `jeeves` is live on both satellites, `ada` only in the kitchen and `hal` only in the office. The fourth assistant is on no satellite at the moment. Swapping it in means giving a wake word its pipeline. It is ready as it was.

**Each assistant is its own entry of this integration**, with its own settings, its own memory and its own voice assistant pipeline. Which assistants are live is chosen on each satellite, where every wake word is given a pipeline. It is not stored in the assistant. Swapping an assistant out therefore loses nothing: the assistant stays as it is and simply is not called until you swap it back in.

To add another assistant, add the integration again with a new name and a main agent, fill in its settings, and make a voice assistant pipeline that uses it. See [Set up](../README.md#set-up).

**Swap per satellite, and change the wake word with the pipeline.** An assistant can be live on some satellites and not on others, so the choice is made for each satellite. Where the wake word is the assistant's name, change the satellite's wake word together with the pipeline, or the old wake word calls the new assistant. A Home Assistant scene per line-up that sets both, for the satellites it concerns, is the simplest way to switch with one tap. How these settings are named depends on your satellites, so Voice Assistant Manager does not do the switching itself.

**What does not follow a swap:**

- **Calendars.** An assistant keeps announcing the calendars on its list while it is on no satellite. Keep calendar lists on an assistant that is always live.
- **Reminders.** A reminder is spoken by the assistant that took it, also after that assistant is swapped out.
- **Memory.** Each assistant keeps its own memory lists. Facts saved for all assistants are shared, so every assistant knows those, live or not. An assistant that is swapped out still counts for those shared lists: they are only used while Person 1 (or Person 2) is the same person in every assistant that has them switched on.
- **Favorites.** Lists belong to people, not to assistants. An assistant that is swapped out still counts here too: if its Person 1 or Person 2 differs from the others' while favorites are on for it, that person's own list is not used anywhere. Switch favorites off on it, or keep the people the same.

**Make a new assistant known to your own scripts.** Wherever your scripts list assistants by name, add the new one, using its [assistant name](reminders.md#assistant-names). The usual place is the script that speaks reminders, with its voice per assistant. If the new assistant is missing there, its reminders are spoken in whatever voice that script falls back to, typically the satellite's default.

## Two wake words on one satellite

Home Assistant keeps one conversation per satellite, whichever wake word was said, for five minutes after its last use. When an assistant's reply asks something, Home Assistant sends the next request in that conversation to that assistant, whatever pipeline the next wake word runs. Without a fix, the other wake word said within those minutes reaches the first assistant.

Voice Assistant Manager fixes this for its own assistants, on satellites that report a **Last wake word** sensor (the LANovo and EchoLocal firmware do). When a request reaches one of its assistants right after a wake word whose pipeline uses another of them, it hands the request to that one, in a conversation of its own, and the follow-ups go there too until another wake word is said, or for five minutes without use. With debug logging on for the integration, the log says when it does. The satellite must have reported the wake word within the last minute, and a typed request is never handed over. Requests that started without a wake word, and assistants of other integrations, are left as Home Assistant sends them.

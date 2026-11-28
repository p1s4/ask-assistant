# Ask Assistant

A Home Assistant action that **asks a configured voice assistant** (an Assist pipeline, so also an
LLM agent) a question and **speaks the answer** on the device that received the command, or on a
speaker of your choice. No templates to write.

It exists for the case where a routine has to *say* something that must be asked of an assistant —
the weather, the state of the house — and the following steps have to start **after** the answer
has been spoken.

## Installation

### Marketplace (HACS successor, 2026.11+)

1. Settings → Marketplace → ⋮ → add a custom repository
2. URL: `https://github.com/p1s4/ask-assistant` — category **Integration**
3. Install, then restart Home Assistant

### HACS

HACS → ⋮ → *Custom repositories* → `https://github.com/p1s4/ask-assistant`, category **Integration**.

### Manual

Copy `custom_components/ask_assistant` into `config/custom_components/` and restart.

## Setup

Settings → Devices & services → **Add integration** → *Ask Assistant*. There is nothing to
configure: the entry only registers the action.

## Usage

The action is `ask_assistant.ask`, shown in the visual editor as **Ask assistant**, and it works the
same in automations and in scripts.

| Field | Required | Meaning |
|---|---|---|
| **Assistant** | no | The Assist pipeline to ask. Empty = the preferred one. |
| **Question** | yes | What to ask, e.g. `weather forecast today`. |
| **Where to answer** | no | Empty = answer on the client that asked (phone, kiosk, satellite). Otherwise speak on that speaker. |

**Empty (default): answer where the question came from.**
- If a **satellite** is handling the command (kiosk, Voice PE...), the action speaks there itself
  (`handled: true`).
- Otherwise (**phone**, web) there is no speaker to talk on: the action returns the text in `speech`
  with `handled: false`, and **sets the conversation response of the calling automation itself**
  (experimental, see below), so the client that asked says it. No extra block needed.

**A speaker set: the action speaks there itself** (announce for an `assist_satellite`, TTS for a
`media_player`), returns `handled: true`, and the requesting client stays silent (no "Done").

### Experimental: no "Set conversation response" block
Home Assistant offers no public way for an action to set the conversation response: only the
*Set conversation response* block can. To avoid it, the action looks up the running automation
(through the context it was called with) and adds the response as that block would: if an earlier block already set one (e.g. a greeting), the answer is **appended** to it. A *Set conversation response* block placed **after** the action replaces everything, so keep the greeting before it. The result
`injected` tells whether it worked. If it did not (`injected: false`, e.g. after a Home Assistant
update changed internals), nothing breaks: add the block as a fallback:

```yaml
- action: ask_assistant.ask
  data:
    assistant: <pipeline_id>
    question: weather forecast today
  response_variable: risposta
- set_conversation_response: "{{ risposta.speech if not risposta.handled else '' }}"
```

Example, in an automation with a conversation trigger:

```yaml
- action: ask_assistant.ask
  data:
    assistant: <pipeline_id>
    question: weather forecast today
```

The action **blocks** until the sentence has been spoken (120 s at most), so the following actions
start after the answer. It returns `speech` (the text that was spoken) and `spoken_on` (where), so it
can also be used with `response_variable`.

## How it speaks

- If the target is an `assist_satellite`, it uses `assist_satellite.announce` (no pre-announce
  sound): voice and language come from the satellite's own pipeline.
- If the target is a `media_player`, it uses the selected pipeline's TTS engine and voice.
- If announcing on the satellite fails, it falls back to the `media_player` of the same device.

The answer is also **cleaned for speech**: markdown, bullet lists, links and emoji are removed or
turned into sentences, because a TTS engine reads the text literally.

## Known limits

- If the speaker never reports `playing` (slow Cast device, player in a group), the action waits
  3 s at most and moves on: the answer may overlap the next step.
- The answer is whatever the assistant returns: with an LLM agent the text is generated, not
  deterministic. For a fixed sentence use a template.

## Maintenance

Personal project, maintained alongside my own setup: I update it when I update my own copy, with no
active support.

## License

MIT — see `LICENSE`.

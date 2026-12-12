# 07 — Writing copilot

**Status.** Not built. The parser can tag obvious prose (`"Go," she whispered.`). It will not rewrite a line. This spec is a side panel with four actions, talking to a local model that stays off the GPU.

## What you do

You select a passage and press one action. The panel shows a suggestion. You accept it into the script or you dismiss it. Nothing is rewritten until you accept.

The panel is the right-hand side in Write mode. Opening it closes the cast drawer, and the reverse. It is not a chat transcript that fills the page. The four actions are the product. A free-form box can sit under them later. It is not required for the first version.

## The four actions

Each one sends the selection, plus a small slice of project context, and asks for a specific shape back.

**Punch up.** “Make this exchange more tense and concise.” Returns a replacement of the same selection, in the same format (prose stays prose, tagged lines stay tagged). You see the original and the suggestion.

**Format as script.** Turns descriptive prose into tagged turns: `[Narrator]:` for narrative, `[Name]:` for speech. Names come from the roster when the model can see them, otherwise from the text. You accept the whole block. This is how a tangled passage gets speakers without the parser guessing on its own. See [02-multi-speaker.md](02-multi-speaker.md).

**Why this sounds awkward.** You have just heard the line. The action gets the line and, if a render exists, the fact that you are asking about the spoken form. It returns a short note: too many unstressed syllables in a row, a clause you cannot say in one breath, a name the lexicon does not know. It does not auto-rewrite. If it proposes a new wording, that proposal is a separate Accept.

**Consistency.** Compares the selection to that character’s note on the card (a short “how they talk” field: vocabulary, contractions, formality). Flags phrases that break the note. An empty note means the action says it has nothing to check, rather than inventing a personality.

## Context the model is allowed to see

- The selection.
- The character names on the roster, and the “how they talk” note for anyone in the selection.
- The pronunciation table, so it does not “correct” a name you spelled on purpose.
- Up to a few hundred words before the selection, so a pronoun has a referent.

It does not receive the whole book on every click. A later Story Bible can add a glossary the project opts into. That file is not part of this spec. The four actions have to be useful with the roster notes alone.

## Where the model runs

Ollama on this PC, with the model forced onto CPU (`num_gpu` 0). The 5060 Ti is for one voice model. A second GPU resident, even a small one, is the overload this studio is built to avoid.

The model is a small instruct model you already run, or one you pull once. The spec does not pin a model id until you name the one you want in the review notes. The API is Ollama’s local HTTP API on localhost. The manuscript does not leave the machine.

If Ollama is not running, the panel says so and the four buttons do nothing. Speech keeps working.

Calls are short and one at a time. A copilot request does not cancel a speech job, and a speech job does not cancel a copilot request, because they do not share the GPU. They can overlap. If the machine’s free RAM drops under the speech floor (3 GB to speak, 6 GB to load a voice model), speech keeps its existing refusal. The copilot should not be started while a GPU model is in the middle of loading.

## What it will not do

- It will not speak. Hearing the line is Speak selection.
- It will not change the roster, the lexicon, or a voice.
- It will not run on a timer over the whole chapter. Every call is a button you pressed.

## Libraries

Ollama, current release on the machine when we wire it, CPU only. No cloud SDK in the first version. The studio already speaks HTTP from the browser to FastAPI. FastAPI proxies the four actions to localhost Ollama so the browser does not need a second origin.

## Review

1. Which local model should the four actions use? Name one you already trust on CPU.
2. Are these four actions the right first set, with no open chat box yet?
3. Is “accept or dismiss,” with no automatic rewrite, the rule you want?
4. Should a cloud API exist as a switch at all in the first version? This spec says no.

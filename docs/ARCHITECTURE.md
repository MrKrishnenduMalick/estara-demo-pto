# Architecture

## Four services

| Service | Runs | Why it is separate |
| --- | --- | --- |
| `web` | Next.js dashboard. Holds sign-in tokens in cookies that scripts cannot read, and passes requests to the API | |
| `api` | FastAPI. All records and rules | |
| `voice` | FastAPI and Pipecat. Provider webhooks and live audio | A busy page or an API deploy cannot cut a call |
| `worker` | Background jobs from a PostgreSQL queue | Follow-up, imports, documents and summaries survive restarts |

`api`, `voice` and `worker` are one Docker image with three start commands. The database, sign-in and files are on Supabase. Cloudflare sits in front for DNS and TLS.

## A call

```
carrier -> /hooks/<secret>/answer -> save caller and lead -> is there a free voice line?
   no  -> the carrier says "please hold" and asks again (4 times), then a colleague, then a call-back task
   yes -> carrier audio <-> voice service
            Deepgram -> end of sentence -> agent turn -> claim gate, sentence by sentence -> Rumik Silk -> caller
```

- **Agent turn** (`agents/runtime.py`): saves what was said, builds the brief, calls the model, runs tools, checks each sentence and yields it at once. Interrupting stops speech and keeps only what was heard.
- **Tools** (`agents/tools.py`, `realestate/agent.py`): the only way the model can act. The same request in the same turn runs once.
- **Claim gate** (`agents/claims.py`): compares each sentence with what tools returned, what approved documents say and what the caller said. An unsupported sentence is rewritten, or replaced by an honest "a colleague will check", with the task to do it.
- **Models** (`llm/gateway.py`): Groq, OpenAI and Gemini, up to ten keys tried in order, with failover during an answer.

## How many calls at once

Rumik limits how many calls may speak at the same time. The workspace enters its plan's number (1, 2, 4 or 8) in Integrations. Until it does, ESTARA takes **one** call at a time.

`telephony/service.py: admit()` gives out the places under a database lock, longest wait first. A running call renews its place every 30 seconds. If a process dies, its places are free again within 90 seconds. A transferred call gives its place up.

Rumik shares its limit across the whole account. ESTARA counts per workspace, so if two workspaces or another product use the same Rumik account, enter a smaller number in each.

## How long a call lasts

`runtime.pace()` tells the model where the call is in its time. `LiveCall._clock()` is the only code that ends a call by time.

| Minutes (default) | What happens |
| --- | --- |
| 0 to 5 | Aim: needs, one or two homes, a time to visit |
| 5 to 11 | Carries on; the agent does not mention the time |
| 11 to 14 | Offers a colleague or a call back, once |
| 14 | Hand-over with everything the caller said, or a call-back task. The caller may still ask something |
| 15 | A closing sentence, after whoever is speaking has finished |

Agents accept 15 to 30 minutes as the longest call and refuse an offer time before 10.

## Speech latency

For every answer the voice service records: words ready (`latency_ms`), Rumik's time to first sound (`tts_ms`) and the whole silence the caller heard (`audio_ms`). Call quality shows typical and slowest values.

## When something fails

| Failure | What the caller gets |
| --- | --- |
| Speech provider | A colleague, or the carrier's own voice saying somebody will call back. A task is made |
| One model | The next key, in the middle of the answer |
| All models | A spoken apology, a transfer if possible, a call-back task |
| Transfer not answered | Back to the agent, with the conversation intact |
| Deploy during a call | The call goes on. Render allows 300 seconds at most, so a call still running after about 3.5 minutes is handed to a person first |

Speech never moves to another provider by itself.

## Code layout

`platform` (database, jobs, security, permissions), `identity`, `crm` (contacts, leads, follow-up, country rules, reports), `realestate` (inventory, matching, visits), `knowledge`, `llm`, `agents`, `telephony`, `voice`, `entrypoints`, `demo.py`. An automated check stops the shared code from importing the property module.

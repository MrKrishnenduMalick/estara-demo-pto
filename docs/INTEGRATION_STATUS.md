# Integration status

**Nothing here is live-tested.** This build had no provider accounts and its network could not reach them.

| Label | Meaning |
| --- | --- |
| Implemented | The code exists |
| Mock-tested | It ran against a stand-in that speaks the provider's protocol |
| Contract-tested | The request, reply or signature format was compared with the provider's published format |
| Live-tested | It worked with the real service. **Nobody has reached this yet** |
| Not verified | Only a live test can answer it |

| Service | Implemented | Mock-tested | Contract-tested | Live-tested | Not verified |
| --- | --- | --- | --- | --- | --- |
| Pipecat 1.15.0 | yes | yes: whole calls over real sockets | runs here itself | runs here itself | | 
| Browser microphone and speaker | yes: `getUserMedia`, AudioWorklet, single-use WebSocket stream and `RawAudio` serializer | yes: browser-call pipeline test with provider stand-ins | protocol tested in the whole-call test | no | Real browser, microphone permissions, network quality and actual provider credentials |
| Deepgram | yes | yes: words, turn ends, interruption | yes | no | Accuracy with your callers, above all Bengali |
| Rumik Silk | yes | yes: session, speech, cancel, refusal | yes | no | Voice quality, real delay, **your plan's true call limit** |
| Groq, OpenAI, Gemini | yes | yes: streaming, tools, limits, outages, failover | yes | no | Quality of answers with the model you choose |
| Embeddings (OpenAI, Gemini) | yes | yes | yes | no | |
| Supabase database | yes | PostgreSQL 16 with Supabase-like rules | n/a | no | |
| Supabase Auth and Storage | yes | yes | yes | no | Two-step sign-in in a real project |
| VoBiz | yes | yes: answer, audio, hold, status, transfer | answer, audio, status, transfer | no | **The hold message.** No published VoBiz page for `<Wait>` and `<Redirect>` was found, so it follows the Plivo format VoBiz resembles. Also transfer on a real line |
| Twilio, Plivo, Telnyx, Vonage, custom gateway | yes | audio both ways | yes: signatures, transfer, hold, hang up | no | Hold message and transfer on a real line |
| Exotel | yes | yes: a call through its fixed address | yes | no | Callers wait in silence, because Exotel has no hold step |
| Dograh HTTP API bridge | yes: tenant-bound bearer auth, buyer capture, inventory search, visit lookup/request | tests authored; not executed in this environment | yes: endpoint and credential format checked against Dograh HTTP API docs | no | Dograh tools must be created/attached in the Dograh instance; end-to-end calls and timeout behavior |
| WhatsApp Cloud API | yes | yes: templates, replies, STOP, delivery reports | yes | no | Meta's approval of your templates |
| Email (SMTP) | yes | yes: send, refusal, unsubscribe | yes | no | |
| SMS (Twilio, US and Australia) | yes | yes: send, country check, STOP | yes | no | Sender registration in each country |
| Render, Cloudflare | files written | files checked | no | no | A first deployment |

## Rumik Silk

- Used through Pipecat with the `pipecat-rumik` 0.1.4 package. That package does not load with current Pipecat because of one renamed private name. `voice/pipeline.py` restores the name in three lines; the package itself is unchanged.
- No Pipecat version suits both the Rumik and VoBiz packages as published, so versions are pinned exactly. Upgrade them together and rerun `tests/test_voice.py`.
- Rumik's website (read on 24 December 2026) lists monthly plans for 1, 2, 4 and 8 simultaneous requests and larger ones on request. Pay-as-you-go has 4. The number is shared by the whole Rumik account, and extra requests fail. Sources: <https://docs.rumik.ai/agent-limits>, <https://rumik.ai/blog/best-elevenlabs-alternatives-2027>.
- ESTARA counts one place for each connected call, even while the agent is listening. Whether Rumik counts the same way needs a live test.
- Admission was tested at limits of 1, 2, 4 and 8 with stand-ins. That proves ESTARA keeps to the number you enter, not what Rumik will allow. **Do not promise more simultaneous calls than Rumik confirms in writing for your plan.**
- Speech never moves to another provider.

## Needs somebody else's approval

| What | Who |
| --- | --- |
| WhatsApp messages | Meta: business verification and each template |
| SMS | Carrier registration in the US; sender registration in Australia |
| Phone numbers | The telephone company, with the client's papers |


## Dograh ↔ ESTARA

See [DOGRAH_ESTARA_INTEGRATION.md](DOGRAH_ESTARA_INTEGRATION.md) for the four HTTP tools, request fields, workflow prompts and deployment checklist. The API bridge is committed. Backend tests, including the Dograh tenant-boundary and buyer-to-visit tests, run in GitHub Actions against an ephemeral PostgreSQL 16 service; this is automated database integration testing, not a live provider test. The local Dograh workflow has not been configured from this repository. Do not treat the integration as production-ready until the current CI suite passes, Dograh tools are configured, and a real test call completes.

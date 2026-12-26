# ESTARA + Dograh: local demo deployment

## Decision and scope

The demo runs on the operator's Windows laptop with Docker Desktop. It does not require a VPS or a hosted voice runtime. The Dograh/RapidX stack is the voice orchestration environment; this repository remains the ESTARA CRM, inventory, sales workflow, and evidence/claim-validation system.

The reference voice stack is maintained separately:

- RapidX Voice Agent Stack: https://github.com/toprmrproducer/rapidx-voice-agent-stack
- Dograh: workflow builder and call orchestrator
- Speech-to-text: Deepgram Nova-3 multilingual
- LLM: Groq, default model configured in Dograh after checking current model availability
- Text-to-speech: Rumik Silk, Mulberry voice
- Primary telephony for a later phone demo: VoBiz. VoiceLink is optional and must not block the local browser demo.

Do not copy secrets, recordings, customer data, or provider credentials from the RapidX repository into this repository. Keep credentials in local gitignored environment files or the relevant provider credential store.

## Local-only operating mode

1. Confirm Docker Desktop is running and the laptop has enough free memory.
2. Clone or update the RapidX repository alongside this repository. Do not overwrite local changes.
3. Read its current README, one-shot instructions, Rumik overlay instructions, troubleshooting guide, and pricing notes before running its Docker Compose commands. The upstream repository is the source of truth for Dograh's current service names, ports, health checks, and startup command; do not hard-code guessed ports or an outdated Compose file here.
4. Start the upstream Dograh stack in its documented local mode.
5. Start the bundled RapidX Voice Studio using the upstream documented local command. The current master prompt describes a Node 20 container and local Studio port 8787; verify the checked-out upstream files before relying on that port.
6. Open the local Studio and Dograh builder using the URLs printed by their running services.
7. Configure Deepgram, Groq, and Rumik in the intended credential store. Never put real keys in tracked files or issue comments.
8. Validate a browser conversation before attempting PSTN telephony.

The local browser demo must work without a public URL. Real inbound PSTN calls are a separate gate: a carrier needs a publicly reachable HTTPS/WSS endpoint. In local mode, use a secure tunnel only when the operator explicitly chooses to test a real phone call. A tunnel is not a VPS, but it does expose a local service and must be treated as a security boundary.

## Voice pipeline

For PSTN and browser sessions, use the streaming pipeline:

`audio → Deepgram Nova-3 → Dograh turn/workflow orchestration → Groq LLM → Rumik Silk Mulberry TTS → audio`

Do not use native-audio realtime mode as a shortcut for PSTN. Keep the model replaceable without changing the STT, TTS, telephony, sales policy, or property tools.

Interruptions are mandatory: every speaking workflow step that can be interrupted must allow barge-in. When a caller starts speaking, stop queued/current TTS promptly, discard obsolete generated speech, preserve only what was actually heard, and process the new turn.

## ESTARA integration boundary

Dograh owns audio transport, turn orchestration, workflow execution, and voice playback. ESTARA owns business truth and sales actions:

- workspace-scoped inventory and availability;
- buyer requirements and lead records;
- property matching and explanations;
- verified project/property knowledge;
- claim validation before a property fact is spoken;
- site-visit requests and follow-up tasks;
- staff-controlled visit confirmation;
- consent, opt-out, and audit history.

Connect Dograh to ESTARA through a documented, authenticated server-side tool/API bridge. Do not let the LLM query the database directly or accept a workspace ID as authority from caller-controlled input. Resolve tenant/workspace scope from a signed server-side session or credential. Make write tools idempotent.

Minimum business tools exposed to the Dograh workflow:

1. `capture_buyer_requirement`: save only facts the buyer actually stated; retain unknown fields as unknown.
2. `search_properties`: return a small set of verified inventory matches with fit reasons and mismatches.
3. `get_property_details`: return only recorded property facts and their source.
4. `request_site_visit`: create a request, not a confirmed appointment.
5. `request_human_callback` / `handover_to_person`: create a trackable handoff.
6. `record_contact_preference` and `record_opt_out`: enforce the buyer's communication choices.

If an integration endpoint or authentication contract is not implemented and tested, mark that capability as pending; do not simulate success or claim the Dograh workflow is connected.

## Sales-agent behavior: conversion without pressure

The agent is a virtual real-estate salesperson, not a generic FAQ bot. Its goal is to help a suitable buyer make an informed next-step decision and request a site visit when appropriate.

Conversation sequence:

1. Open naturally, disclose that it is an automated assistant, and ask what the buyer is looking for.
2. Discover requirements conversationally: purchase/rent, budget and flexibility, preferred city/locality, property type, bedrooms, purpose, timeline, financing, and must-have features. Ask one useful question at a time; do not interrogate or re-ask known details.
3. Qualify intent and readiness without rejecting early-stage buyers. Identify the reason for the enquiry and what is preventing a decision.
4. Search the real inventory and recommend at most two or three relevant properties. Explain why each fits and disclose important mismatches or missing facts.
5. Handle objections with empathy and evidence. Address price, location, trust, comparison, financing, family approval, timing, and hesitation. Never manufacture urgency, scarcity, discounts, guarantees, appreciation, or availability.
6. Make the site visit valuable and specific: explain what the buyer can inspect or verify in person, then ask whether they would like the team to arrange a visit.
7. If interested, collect preferred date/time and contact details only as needed, then create a site-visit request. Say it is requested, not confirmed, until staff confirms it.
8. If not ready, record the reason and ask whether a follow-up is welcome, through which channel, and at what time. Respect opt-out immediately.
9. Close by summarizing the agreed next step in the buyer's language.

Language must follow the buyer: Bengali, Hindi, Hinglish, or English. A single English word must not cause a Bengali/Hindi conversation to switch language. Use short, natural spoken turns, answer the exact question first, remember details across the whole call, and handle interruptions without restarting the conversation.

## Conversion measurement

The 80% site-visit objective is a product target, not a guaranteed outcome. Do not tune the agent to pressure every caller or inflate the metric.

Report these separate funnel measures using unique eligible buyer enquiries and a clearly stated date range:

- qualified enquiry rate;
- relevant-property-match rate;
- site-visit request rate;
- staff-confirmed visit rate;
- completed site-visit rate;
- buyer-declined / not-ready / invalid enquiry reasons;
- human handoff rate;
- opt-out rate;
- call abandonment and technical failure rates.

Primary target metric:

`site_visit_request_rate = unique eligible enquiries with a site-visit request / unique eligible buyer enquiries × 100`

Keep confirmed and completed visits separate from requests. Exclude spam, internal tests, and duplicates using documented rules; show disqualified enquiries separately rather than silently removing them. The 80% target must be evaluated on real conversations with a meaningful sample, not synthetic tests alone.

## Demo acceptance gates

### Local voice

- [ ] Dograh and Studio start locally and pass their health checks.
- [ ] Deepgram returns real partial and final transcripts.
- [ ] Groq returns a real streamed response using the configured available model.
- [ ] Rumik returns real Mulberry speech audio.
- [ ] The agent speaks first and completes at least five consecutive turns in one session.
- [ ] Barge-in stops current speech and the next answer addresses the interruption.
- [ ] Microphone, sockets, and audio resources are released on end, error, or navigation.
- [ ] Bengali/Hindi/English language consistency is tested with mixed-language utterances.
- [ ] First transcript, first LLM token, first playable audio, full-turn latency, and interruption-stop latency are measured.

### ESTARA sales

- [ ] Buyer requirements are persisted accurately and remain available throughout the call.
- [ ] Property recommendations come from current inventory and explain fit/mismatch.
- [ ] Unsupported prices, availability, amenities, and promises are blocked or qualified.
- [ ] Objection scenarios are tested with varied buyer personas, not one fixed script.
- [ ] A visit creates a request with preferred time; it is never described as confirmed prematurely.
- [ ] Follow-up consent and opt-out behavior are enforced.
- [ ] Lead, transcript, tool actions, and outcome are linked to the correct tenant.

### Phone calling (separate from local browser demo)

- [ ] Secure public HTTPS/WSS tunnel is configured only for the test window.
- [ ] VoBiz number is attached to the dedicated Dograh-created application.
- [ ] A real inbound test call answers, speaks first, hears the caller, responds, and creates a Dograh run.
- [ ] One outbound test call is made only after explicit confirmation of the exact number and expected charge.
- [ ] VoiceLink remains optional.
- [ ] No bulk campaign starts without consent/legal-basis checks, opt-out handling, calling-hour controls, and explicit operator approval.

## Cost reporting

The “about ₹1/minute” claim refers to AI runtime only and must be recalculated from actual provider usage and current pricing. It excludes telephony, carrier/SIP, phone numbers, tunnel, server, tax, and other external costs. Since this demo runs locally, do not add VPS cost. Do not promise a fixed per-minute price until measured.

## Scope exclusions for this demo

- No VPS or hosted voice runtime.
- No automatic production migration.
- No bulk/outbound campaigns by default.
- No mandatory VoiceLink dependency.
- No unverified claims that real inbound/outbound calling is working.
- No removal of ESTARA tenant security, claim validation, auditability, or consent controls.

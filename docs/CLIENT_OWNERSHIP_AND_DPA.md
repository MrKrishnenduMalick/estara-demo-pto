# Client ownership, intellectual property and data processing

A working template. Both parties' lawyers should complete and approve it before signing. Text in [brackets] is to be filled in.

## 1. Who owns what

| Belongs to the client | Belongs to BILEKSA |
| --- | --- |
| Production accounts: Render, Supabase, Cloudflare, Deepgram, Rumik, model, telephony, WhatsApp, SMS and email | The reusable ESTARA product: code, design, prompts, tests and documentation |
| Production phone numbers | BILEKSA's own development and demo accounts |
| Business, customer and lead data, call records, transcripts and recordings | |
| Property and project information, documents and photos | |

BILEKSA keeps the intellectual property in ESTARA unless a separate written buyout or licence agreement says otherwise. The client's right to use it is set out in [licence agreement].

BILEKSA's development and demo accounts stay separate from the client's production accounts. Client data is never copied into them, and client keys are never put in source code or shared files.

## 2. Data processing agreement

**The client is the Data Controller. BILEKSA is the Data Processor.**

1. **Subject.** BILEKSA processes personal data only to install, support and maintain ESTARA for the client, for the length of [service agreement].
2. **People.** Callers, leads, customers and the client's staff.
3. **Data.** Names, phone numbers, email addresses, home requirements, call details, transcripts, recordings where the caller agreed, visits, messages, consent records and staff sign-in details. No special-category data is asked for; callers may mention some.
4. **Instructions.** BILEKSA acts only on the client's written instructions, and says so if it believes one breaks the law.
5. **Confidentiality.** Everyone with access is bound to secrecy.
6. **Security.** As described in [SECURITY_AND_RLS.md](SECURITY_AND_RLS.md).
7. **Access.** Support access is opened by the client in ESTARA, is read only, ends by itself after at most 72 hours, and is logged.
8. **Other processors.** Those the client connects under its own accounts: Supabase, Render, Cloudflare, Deepgram, Rumik, the chosen model providers, the telephone company, Meta, and the email and SMS providers. BILEKSA adds none without the client's written approval.
9. **Data outside the country.** [Safeguard agreed for each provider.]
10. **People's rights.** The client answers requests. ESTARA exports or erases a person from their contact page, and BILEKSA helps when asked.
11. **Breaches.** BILEKSA tells the client without undue delay, and within [24] hours of becoming aware.
12. **Checks.** The client may review BILEKSA's compliance once a year with [30] days' notice.
13. **End.** BILEKSA's access is removed. The data stays in the client's own accounts. Any copy BILEKSA holds is deleted within [30] days and confirmed in writing.

| | Client (Controller) | BILEKSA (Processor) |
| --- | --- | --- |
| Name and title | | |
| Signature | | |
| Date | | |

## 3. Handover list

- [ ] Every production account is in the client's name, with the client as owner
- [ ] Phone numbers are registered to the client
- [ ] The client holds `MASTER_KEYS` in its own password manager
- [ ] BILEKSA staff have named accounts or none, never shared ones
- [ ] BILEKSA's temporary access is removed after go-live

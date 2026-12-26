# Release checklist — public Apache-2.0 release

> Status: **not released.** This repository stays private, with no LICENSE file, until every
> item below is done. Not legal advice.

A public Apache-2.0 release of staffmissive requires **all** of the following, in order:

1. **Security findings.** All Critical/High pentest findings are closed, or explicitly accepted
   in writing (named owner, date, rationale). Currently open Critical/High for staffmissive
   (pentest run static-20261101-01):

   | finding | title | severity | status |
   |---|---|---|---|
| FIND-20261101-001 | No DB-level protection against app-role tampering with audit chain | High | Open |
| FIND-20261101-006 | Static env-var encryption keys; no KMS | High | Open |
| FIND-20261101-011 | No MFA / step-up claim enforcement | High | Open |

   This follows the Pentest Plan §10: "Before Apache-2.0 public release: all Critical/High closed
   or explicitly accepted in writing; purge evidence of exploitable detail from any branch that
   will be public; prefer high-level advisories." (The plan and evidence are kept outside this
   repository and must never be pushed here.)
2. **Purge exploitable detail.** No pentest evidence, exploit steps or unredacted findings on any
   branch, tag or history that will be public. Publish only high-level advisories.
3. **Licensed counsel sign-off.** Written sign-off from licensed counsel (review notes from
   non-attorneys do not count).
4. **Trademark / IP.** Name and trademark clearance, provenance review (docs/PROVENANCE.md),
   and third-party license/NOTICE check complete.
5. **LICENSE last.** Add the Apache-2.0 LICENSE (and NOTICE) only after items 1–4 are done.

## HIPAA business-associate trigger
Today this is source code only, with no PHI and no hosted service. If a hosted/managed edition is
ever offered (we operate it for a customer), that likely makes us a business associate.
**Before any hosted/managed launch:** a Business Associate Agreement (BAA), Terms of Service,
Privacy Notice and Data Processing Addendum (DPA) must be in place.

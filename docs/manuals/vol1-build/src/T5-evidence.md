---
title: Recording Evidence and Reporting Defects
---
Good evidence lets a defect be reproduced and a test result be trusted. This chapter lists what to keep for every test and what to put in a defect report.

## Evidence for every test
For each test case keep:

1. the audit entry — open **Audit Log**, find the action (search the record number or your name), and export it with **📄 PDF report** or note its `#id`;
2. the record — its BRT_ID and state after the step (record panel or About this record);
3. for rehearsals, a screenshot of the **Preview impact** window;
4. for approvals, the approval log (Admin → Approvals) or the My Work row;
5. for Service Management, the incident's **Timeline** and **Messages** tabs (and the message preview);
6. for catalog publication and sync, the release document (**View document**) and the sync run's counts.

The audit trail is tamper-evident (see Volume 4): entries cannot be changed afterwards without detection, so it is reliable evidence.

## Reporting a defect
Include in each defect:

| Item | Where to find it |
|---|---|
| Steps to reproduce | Your test case; the exact request text from *What was asked*. |
| Expected vs actual | Test case vs the result panel / audit entry. |
| Intent code and status | Result panel; Audit Log. |
| Audit entry #id | Audit Log. |
| Record BRT_IDs | Record panel. |
| User, role, position, data scope | Your card in the side menu; Admin → Users. |
| Time (with time zone) | Audit Log. |
| Release | Admin → Releases & Workspaces (or ask your administrator); the Architecture page's version. |
| How it was understood | Audit Log → *How it was understood* (engine and confidence) — important when the wrong intent was chosen. |

## Classifying defects

| Severity | Examples |
|---|---|
| Critical | Data of another organization or another portal customer visible; an approval bypassed; money wrongly charged; data lost; real customers messaged from a test. |
| High | A process step impossible with no workaround; wrong state after an action; affected customers not found for an outage. |
| Medium | A step needs a workaround; wrong wording that misleads; a report figure wrong. |
| Low | Cosmetic; minor wording. |

Security-relevant defects (any access-control, isolation or sign-in problem) should be reported to the security administrator immediately and not discussed in open channels.

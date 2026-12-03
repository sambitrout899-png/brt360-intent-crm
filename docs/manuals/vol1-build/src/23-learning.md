---
title: Learning (Training & Learning)
---
The **Learning** group appears when your organization holds the Training & Learning licence. It runs training programmes end to end: programmes and their versions, sessions, registrations and attendance, pre / post / feedback assessments, outcomes and automated messages.

## Learning pages

| Page | What it is for |
|---|---|
| Learning home | How learning is going: next session, next 7 days, attendance, post-assessment completion, knowledge change, your open assessments; activity, participation funnel, completion against targets (pre ≥ 80%, post ≥ 70%), learning impact, programmes by knowledge gain, facilitators, needs attention, coming up. |
| My trainings | Your registrations, open assessments, scores and messages. |
| Sessions | Schedule sessions, register people, take attendance and follow each session from invitation to results. |
| Programs | Programmes, learning objectives and curriculum, versions from draft to retired. |
| Assessments | Pre, post and feedback forms; paired questions measure what each session changed. |
| People & places | Training roles and scope, participants without a login, CSV import, erasure, locations. |
| Facilitators | Certifications and status, quality reviews, scorecards. |
| Outcomes | Knowledge, confidence and learning gain per session and compared across programmes, people and places. |
| Messages | Automated invitations and reminders: templates, what was sent and what failed. |
| Learning settings | Pass mark, anonymity, assessment windows, reminders, quiet hours, QA rubric. |
| Learning audit log | Every configuration, people, session, template and result change — append-only. |

## Programmes and sessions
▸ To create a training programme

1. Open **Programs** and click **+ Program**.
2. Enter **Code, Title, Description, Category, Target audience, Delivery** (In person, Virtual, Hybrid), **Duration (hours)** and **Learning objectives** (one per line). Click **Create program**.
3. In the draft version, add learning objectives (**+ Objective**) and curriculum modules (**+ Module**: title, minutes, objectives covered, materials, facilitator notes; drag to reorder).
4. Choose the assessments, or tick **Assessments not required**, and any required facilitator certification.
5. Click **Save draft**, then **Publish**. Anything that blocks publishing is listed under *Before this version can be published*. Published versions are immutable — start a new version to change it. Use **Compare versions** to see differences; **Retire** ends a version.

▸ To schedule a session and register participants

1. Open **Sessions** and create a session: **Program**, **When** (starts, ends), **Where** (room) or **Join link**, **Capacity**.
2. Open the session. Under **People**, nominate someone (existing users and directory entries are matched by email; anyone else becomes an external participant without a login) and click **Register**, or **Bulk register** (CSV: `email,name,phone,organization`) → **Upload**.
3. Confirm or cancel registrations as manager (**Confirm**, **Cancel**).
4. Rescheduling (**Save**) sends an update to everyone registered and moves every pending reminder. **Cancel session** needs a reason.

## Attendance and assessments
▸ To take attendance with the QR code

1. Open the session. Check-in opens 30 minutes before the start.
2. Show the check-in QR code. The same QR routes participants to their own assessment. (**Regenerate QR** issues a new code.)
3. Or mark attendance on the roster and click **Save roster**, or **Bulk upload** (CSV: `email,status`) → **Upload attendance**.

> [!NOTE] QR unavailable
> If the screen says *QR unavailable - set TRAINING_PUBLIC_ORIGIN on the server*, ask your system administrator (Volume 3).

▸ To complete an assessment as a participant

1. Open the link from your invitation (or scan the QR), or **My trainings** → open assessments.
2. Identify yourself if asked (email plus a one-time code sent by email, or email plus the last four digits of your phone on file).
3. Answer the questions and submit. Drafts are kept on your device. Anonymous forms record no identity with the answers.

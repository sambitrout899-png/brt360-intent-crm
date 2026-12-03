---
title: Campaigns
badge: new
---
**Campaigns** (**Customers & Sales → Campaigns**) runs marketing campaigns from plan to lead: define the campaign, build its audience from your customer base or from a contact list, launch it, record each response — which becomes a lead in the standard lead-to-order journey — and follow its results down to orders, cost per lead and return on investment.

![A launched campaign with its results and audience.](figs/campaign_detail.jpg)

## The Campaigns page
The left column lists campaigns (filter by status at the top, **All** by default) with their status, segment, channel and leads. Click one to open it on the right. **+ New campaign** starts a new one. An open campaign shows:

- its name, status, segment, channel, objective and dates; buttons **Edit** (until it is completed or cancelled) and the status moves allowed now;
- **Results**: **Audience**, **Reached**, **Leads** (with the share of the target), **Response** rate, **Opportunities**, **Orders**, **Cost / lead** and **ROI** (a year of the orders' monthly value against the spend);
- the products it promotes;
- **Audience**: every member with name, company, contact, status (*sent, opened, responded, lead, opted out…*) and the action (**Responded → lead**, **Opt out**, or a link to the lead made from it); **+ Contacts**, **+ From customers** and **+ Response**.

## Creating and launching a campaign
▸ To create a campaign

1. Click **+ New campaign**.
2. Enter **Name**, **Segment** (B2B or B2C), **Channel** (*Email, SMS, WhatsApp, Social, Web, Event, Telemarketing, Partner, Direct mail*) and **Objective** (*Acquisition, Upsell, Retention, Win back, Awareness*).
3. Enter **Starts** and **Ends**, **Region for its leads**, **Budget (₹)**, **Spent (₹)** so far and **Target leads**.
4. Click the products it promotes (chips under **Products it promotes**).
5. For email, enter the **Email subject**; for a message channel, the **Message**. `{{first_name}}`, `{{company}}` and `{{offer}}` are filled in per person.
6. Click **Save**. The campaign is created as *draft*.

![The new-campaign form.](figs/campaign_new.jpg){half}

▸ To build the audience

1. Open the campaign. Under **Audience**, choose:
   - **+ From customers** — pick **Prospects and customers**, **Prospects** or **Customers**, optionally an **Industry** and a **Region / state / city**, and **At most** how many; click **Add matching**. Only customers of the campaign's segment are added.
   - **+ Contacts** — paste one contact per line: *name, company, email, phone* (for a bought list or an event's sign-ups); click **Add n**.
2. The message says how many were added and how many were skipped (already in the campaign, or with no email or phone).

▸ To launch a campaign

1. Open the campaign and click **Launch** (or **Schedule** to start it on its start date).
2. Launch is refused until the campaign is ready; the reasons are listed: *add its audience*, *write the message* (except event, web and social campaigns), *give the email a subject*, or *its end date has passed*.
3. When launched, its messages go out through the marketing gateway and each member is marked as sent. The campaign moves to *active*.

The campaign lifecycle is *draft → scheduled → active → paused → completed*, or *cancelled* from any open state. Use **Pause**, **Complete**, **Cancel** and **Back to draft** as offered.

## Responses and leads
▸ To turn a response into a lead

1. In the audience list, find the member who responded and click **Responded → lead**. Or, for someone not in the audience (a walk-in at an event), click **+ Response**, enter **Name**, **Company**, **Email** or **Phone** and what they are **Interested in…**, and click **Make lead**.
2. A contact who is not yet a customer first becomes a **prospect** (*Add a prospect*, INT-15, with your prospect page's own rules). Then a **lead** is generated for that prospect (*Generate a lead*, INT-46) with source *campaign*, the campaign recorded on the lead, the product they responded to and the territory assignment.
3. The member shows **Lead #n**; the lead appears in **Leads to qualify** on the Sales Pipeline and follows the normal lead-to-order journey.

▸ To record an opt-out

Click **Opt out** on the member. They receive nothing more from this campaign.

## Reading the results
The results update as leads progress: a lead that becomes an opportunity counts under **Opportunities**, an order under **Orders**, and its monthly value feeds **ROI**. **Cost / lead** is the spend divided by the leads. Keep **Spent (₹)** up to date (**Edit**) for accurate cost and ROI.

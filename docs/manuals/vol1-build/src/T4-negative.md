---
title: Negative and Control Tests
badge: upd
---
These tests check that the platform refuses what it should. For each, the expected result is a refusal (*Not done* or *Needs your input* with a clear reason), and nothing changes — confirm in the Audit Log that the action stopped before changing anything.

## Permissions and pages

| ID | Test | Steps | Expected result |
|---|---|---|---|
| NEGPERM-01 | Agent cannot open Admin | Sign in as an agent. Look for Admin and Architecture in the menu; then open `/api/admin/users` directly. | No Admin or Architecture page; the API answers 403 *Requires one of: admin*. |
| NEGPERM-02 | Viewer is read-only | Sign in as a viewer. Try any intent that changes data. | Refused; nothing changes. |
| NEGPERM-03 | Page not in role | Give a user a role without Field Service. Sign in as them. | Field Service is not in the menu; its API answers *This needs the Field Service page - ask your administrator for access.* |
| NEGPERM-04 | Intent restricted to a role or position | Admin → Intents: restrict *Approve a quote* (INT-06) to a role. Sign in as a user without that role and type {{say:Approve quote 128}}. | The intent is not offered / refused with the reason; its buttons are hidden on screens. |
| NEGPERM-05 | Intent switched off | Admin → Intents: switch off an intent. Try to run it. | Not offered; refused if called directly. |

## Data scope

| ID | Test | Steps | Expected result |
|---|---|---|---|
| NEGSCOPE-01 | My data | User with scope *My data*: open Customer 360. | Only customers they created / own or owned by their position. |
| NEGSCOPE-02 | Cannot widen | User whose position allows *My team's data*: open the **Records you see** list. | Department, All departments and Whole organization are not offered. |
| NEGSCOPE-03 | Record by number outside scope | Type the number of a customer outside the user's scope in the command bar. | Customer not found; nothing shown. |
| NEGSCOPE-04 | CSR Desk respects scope | As a CSR with a narrow scope, search a customer outside it on the CSR Desk. | Not listed; the desk shows *Showing only customers your position can see*. |
| NEGSCOPE-05 | Strict access | Admin → Roles & Access: switch on *Require a role and a position*. Sign in as a user without a role. | No pages or intents. |

## Approvals and segregation of duties

| ID | Test | Steps | Expected result |
|---|---|---|---|
| NEGAPPR-01 | Discount band | Create a quote with 15% discount when 10-20% needs Regional Sign-off. | Quote waits (*Waiting for … approval*); appears in that position's My Work. |
| NEGAPPR-02 | No self-approval | As the requester, try to approve your own request (with self-approval off). | Refused with the reason on the My Work row. |
| NEGAPPR-03 | Reject | Approver rejects. | Quote → rejected; requester informed (Live bar). |
| NEGAPPR-04 | Nobody holds the position | Route a step to an empty position. | Administrators see it under *Nobody can decide these*; **Send to…** moves it. |
| NEGAPPR-05 | Consumer order discount | Configure a B2C order (INT-160) with a discount covered by the approval setup. | The journey stops at *Discount approval* until *Approve or reject* (INT-36) decides. |

## Lifecycle, locks and point of no return

| ID | Test | Steps | Expected result |
|---|---|---|---|
| NEGLIFE-01 | Locked state | Try to edit an approved quote's price. | Refused: changes need a revision (INT-30). |
| NEGLIFE-02 | PONR on quote | *Revise a quote* (INT-19) or *Cancel a quote* (INT-20) on an approved quote. | Blocked by the point of no return. |
| NEGLIFE-03 | PONR on order | *Revise an order* (INT-21) on an order past created / activating. | Blocked; use *Change a live service* or *Suspend or cancel*. |
| NEGLIFE-04 | Invalid move | Move an opportunity from draft to feasible. | Not offered / refused — not a configured transition. |
| NEGLIFE-05 | One open change per asset | Create two change orders with the same due date on one asset. | Second refused (or queued only if its due date is later). On the CSR Desk the service actions are disabled with *order #n is still in progress on this asset*. |
| NEGLIFE-06 | Catalog lifecycle | Try to launch a product master record that is still a concept. | Launch is not offered; only the moves allowed from concept are. |

## Segment and journey rules

| ID | Test | Steps | Expected result |
|---|---|---|---|
| NEGSEG-01 | B2C lead refused | For a B2C customer run *Generate a lead* (INT-46). | Refused with a pointer to *Place a B2C order* (INT-104). |
| NEGSEG-02 | B2C quote refused | For a B2C customer run *Create a quote* (INT-05) or *Send to Presales* (INT-38). | Refused. |
| NEGSEG-03 | B2B-only intents | Run *Configure the product* (INT-37) for a B2C opportunity. | Refused (B2B only). |
| NEGSEG-04 | Prepaid paid before activation | On a prepaid consumer order, run *Activate the consumer order* (INT-164) before *Take the advance payment* (INT-163). | Refused until the advance payment is taken. |
| NEGSEG-05 | Not feasible | Consumer order at an address with no coverage, or a mobile order with no SIM stock. | Feasibility fails with the reason; the order does not reach reservation. |
| NEGSEG-06 | Number reservation rights | As a user without *Reserve resources* (INT-162), open a consumer order at the reservation stage. | *You can't reserve numbers - ask someone who can.* |
| NEGSEG-07 | Portal sign-in for a consumer | In Customer 360, try **+ Portal sign-in** for a B2C customer. | Refused: *Consumers register themselves on the portal - sign-ins are issued for business customers.* |

## Required fields and validation

| ID | Test | Steps | Expected result |
|---|---|---|---|
| NEGVAL-01 | Missing required field | Run any intent without a required field. | *Needs your input*; field listed under **Still needed**. |
| NEGVAL-02 | Page mandatory field | Save a prospect without a field the Page Designer made mandatory. | Refused with the field named. |
| NEGVAL-03 | Page rule | Break a page validation rule. | Refused with the rule's message. |
| NEGVAL-04 | Custom field business rule | Save a custom record with a value longer than the field's maximum, of the wrong character type, or outside its number range. | Refused with the rule named. |
| NEGVAL-05 | Bulk file | Upload a bulk CSV missing a required column. | Preview lists the missing column; rows invalid; nothing runs. |
| NEGVAL-06 | Weak password | Set a password of 8 characters or `password123` (workspace or portal). | Refused with the reason. |

## Service Management, CSR Desk and Campaigns

| ID | Test | Steps | Expected result |
|---|---|---|---|
| NEGSVC-01 | Repeated alarm | Send the same alarm twice on the same equipment. | The alarm's **Count** goes up; no second incident. |
| NEGSVC-02 | Alarm during maintenance | Schedule maintenance on equipment, wait until it starts, send a critical alarm on it. | Alarm *suppressed*; no incident, no tickets, no customer messages. |
| NEGSVC-03 | Minor alarm alone | Send one minor alarm on equipment with no open incident. | No incident; **Why** says it is being watched (not severe enough on its own). |
| NEGSVC-04 | No duplicate customer ticket | A customer with an open ticket is affected by a new outage. | Their own ticket is linked to the outage; no second ticket. |
| NEGSVC-05 | Quiet hours | Raise a non-urgent update during quiet hours for consumer customers. | Messages are *scheduled* for the end of quiet hours, not sent. |
| NEGSVC-06 | Message limit | Post more updates than *Max messages per outage*, or two within the minimum gap. | Extra messages are throttled (shown in the preview as *throttled*). |
| NEGCSR-01 | Unverified caller | On the CSR Desk start an interaction and click **Take a payment** before verifying. | Locked (🔒, *Verify the caller first*); called directly: *Verify the caller before “Take a payment”*. |
| NEGCMP-01 | Launch not ready | Launch a campaign with no audience, or an email campaign with no subject. | Launch refused with *add its audience* / *give the email a subject*. |
| NEGCMP-02 | Duplicate audience | Add the same customers to a campaign twice. | Second time they are *skipped (already in)*. |
| NEGPRT-01 | Duplicate portal registration | Register on the portal with an email that already has a sign-in. | *There is already a sign-in for this email - sign in, or reset your password.* |
| NEGPRT-02 | Portal isolation | Signed in as customer A, change a service or bill number in a portal request to customer B's. | Not found; nothing of B's is shown. |

## Sign-in controls

| ID | Test | Steps | Expected result |
|---|---|---|---|
| NEGAUTH-01 | Lockout | Enter a wrong password 5 times. | Account locked for 15 minutes; correct password also refused during the lock. |
| NEGAUTH-02 | No enumeration | Sign in with an unknown email. | Same message as a wrong password. |
| NEGAUTH-03 | Two-step code reuse | Use the same authenticator code twice. | Second use refused. |
| NEGAUTH-04 | Idle timeout | Set *Sign out after no activity for* 15 minutes; leave the browser idle. | Warning a minute before; then signed out. |

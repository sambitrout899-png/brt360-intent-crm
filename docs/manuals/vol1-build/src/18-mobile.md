---
title: Mobile Subscribers
---
**Mobile Subscribers** (**Operations → Mobile Subscribers**) manages prepaid and postpaid lines, packs, SIMs and numbers, vouchers and wholesale partners (MVNO, MVNE, resellers, dealers). New consumer lines can also be sold through the guided B2C order journey (see Orders & Billing).

![Mobile Subscribers: lines, plans & packs, vouchers and partners.](figs/mobile.jpg)

## Figures and tabs
Figures: **Lines** (prepaid · postpaid), **Active** (suspended), **Barred**, **Roaming**, **Prepaid wallets** (held for subscribers), **Postpaid spend** (this cycle).

| Tab | Contents |
|---|---|
| Lines | Every line: number, customer / user, plan, type, balance / spend, status (active, suspended, barred, waiting for a SIM, terminated). Filters by type and status. Selecting a line shows its packs, wallet movements and usage. |
| Plans & packs | Mobile plans and packs (ordinary catalog products on the `mobile`, `mobile_addon`, `mobile_vas` and `roaming` product lines); **Load a sample mobile catalog**; **Set up the mobile fulfilment pattern**. |
| Vouchers | Generate vouchers in batches; **Download PINs** (once); **Block / Unblock**. |
| Partners | Onboard a partner; settlements (**Settle**), **Change**. |

Top buttons: **📱 Activate lines**, **💳 Recharge**, **📶 Charge usage**.

## Common procedures
▸ To activate mobile lines

1. Click **📱 Activate lines** (*Activate mobile lines*, INT-136).
2. Choose the customer, the plan (catalog product), how many lines (up to 50 for an SME in one go), SIM type (physical SIM or eSIM) and, if wanted, a golden number.
3. Prepaid: the first recharge must be at least the plan price. Postpaid: a deposit and credit limit may apply.
4. Click **Run**. The order is placed; when its asset is installed, each line comes to life with its number and SIM. Without SIM stock, a line shows *waiting for a SIM* until a SIM is swapped in (INT-137, no fee).

> [!TIP] Consumers
> For a single consumer line, the guided journey (*Place a B2C order*, INT-104, then configure, feasibility with number choice, reserve, pay, activate, ship the SIM) gives the customer a choice of vanity or standard numbers. See Part 3, B2C Mobile - prepaid / postpaid.

▸ To recharge a prepaid line

1. Click **💳 Recharge** (*Recharge a prepaid line*, INT-129).
2. Choose the line and give either the amount and payment method (card, cash, UPI, wallet, bank) or a voucher PIN.
3. Click **Run**. Validity is extended; emergency credit is recovered first.

▸ To add or remove a pack

1. Open the line and choose *Add or remove a pack* (INT-130).
2. Choose the pack (data, voice, SMS, combo, roaming, value-added service) and whether it auto-renews. Prepaid packs are paid from the wallet; postpaid packs go on the bill.
3. Click **Run**.

▸ To check balance and usage

Type {{say:Check balance for 9876543210}} (INT-131): wallet, validity, spend vs limit, what is left (own and shared plan), barrings and recent usage.

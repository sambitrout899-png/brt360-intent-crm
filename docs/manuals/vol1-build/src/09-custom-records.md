---
title: Custom Records
---
**Custom Records** (**Workspace → Custom Records**) holds the record types your organization designed itself (for example a Site Survey, a Contract, an Asset Inspection or Trade Promotions). Until an administrator creates one in **Admin → Record Types**, the page says *No record types yet*.

![Custom Records: a custom record type and its list.](figs/custom_records.jpg)

## The Custom Records page
The page lists the record types as tabs across the top. For a type, the list shows its records with search (**Search by name or PREFIX-…**), state filters and **Mine**. Selecting a record shows its fields, state, owner, parent record and related records.

Custom fields may carry **business rules** set by your administrator: a text length, a character type (letters, digits, alphanumeric…) or a number range. A value that breaks a rule is refused when you save, with the rule named.

## Working with custom records
▸ To create a custom record

1. Open **Custom Records** and choose the record type.
2. Click **+ New** (for example **+ New Trade Promotion**). Fill the fields (mandatory fields are marked; links to other records are searched by number or name). If the type hangs off a parent (for example a customer), choose it.
3. Save. The record starts in the first state of its lifecycle and gets a number (for example `SS-0001`). The same can be done by typing {{say:Create a site survey for Apex Healthcare Ltd, survey date 12 Dec, floors 3}} (*Create a record*, INT-151).

▸ To move a custom record to another state

1. Open the record and choose the next state (*Move a record*, INT-153).
2. Validation rules run before the move — for example *if State is completed then Report is mandatory*. If an approval is configured for the state, it is requested instead.

▸ To assign, link or delete a custom record

- **👥 Assign** — to a position, a person (email or name) or a department (INT-154).
- **🔗 Link** — link to a record of a related type; **Unlink** removes the link (INT-155).
- **Delete** — confirm *Delete for good?* (INT-157). A record that another record points to cannot be deleted.

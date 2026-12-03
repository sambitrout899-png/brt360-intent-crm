---
title: Signing In and Securing Your Account
---
This chapter explains how to sign in, set up two-step sign-in, change your password and sign out, and what happens when an account is locked or a session times out. Customers sign in to the separate customer portal, described in the chapter *The Customer Portal*.

## Signing in
![The BRT 360 sign-in page.](figs/f_login.jpg){half}

▸ To sign in to BRT 360

1. Open the BRT 360 address your administrator gave you (for example `https://crm.example.com`) in a supported browser — a current version of Chrome, Edge, Firefox or Safari.
2. In **Email**, type your work email address.
3. In **Password**, type your password.
4. Click **Sign In** (or press {{kbd:Enter}}).
5. If two-step sign-in is on for your account, a **Code** field appears. Open your authenticator app, type the current 6-digit code for BRT 360 and press {{kbd:Enter}}. If you have lost your phone, type one of your recovery codes instead (see *To sign in with a recovery code*).
6. The workspace opens on the Dashboard (or the first page your roles allow).

> [!NOTE] The sign-in page never tells you whether an email exists
> A wrong email and a wrong password give the same message. This is deliberate: it stops anyone from discovering who has an account.

▸ To sign in with a recovery code

1. Sign in with your email and password as usual.
2. At the **Code** step, select **Lost your phone? Enter one of your recovery codes instead**.
3. Type one of the ten recovery codes you saved when you set up two-step sign-in, and press {{kbd:Enter}}.
4. After signing in, open **Account security** and create new recovery codes or set up your authenticator again. Each recovery code works only once.

### If your account is locked
After 5 wrong passwords or codes in a row, the account is locked for 15 minutes (your system administrator may have chosen different numbers). In addition, a single network address may make at most 20 sign-in attempts per minute.

- Wait for the lock period to end and try again, or
- ask your organization administrator to unlock you sooner: **Admin → Users → Unlock** (see Volume 4).

### If you have lost your phone and your recovery codes
Ask your organization administrator to use **Reset two-step** on your user (**Admin → Users**). You then sign in with your password only and set up two-step sign-in again at your next sign-in if it is required.

## Two-step sign-in
Two-step sign-in (also called multi-factor authentication, MFA, or TOTP) adds a 6-digit code from an authenticator app — Google Authenticator, Microsoft Authenticator, 1Password, Authy and similar — to your password. Your organization can require it of everyone; in that case you are asked to set it up at your next sign-in.

![Account security: two-step sign-in and password.](figs/account_security.jpg)

▸ To open Account security

Click your name and initials at the top right of the header, or the gear icon on your card at the top of the side menu. The **Account security** window opens.

▸ To turn on two-step sign-in

1. Open **Account security**.
2. Under **Two-step sign-in**, click **Turn on**.
3. Scan the QR code with your authenticator app (or type the key shown under it).
4. Type the 6-digit code the app now shows to confirm, and confirm.
5. The window shows ten recovery codes. Save them somewhere safe and separate from your phone (a password manager or a printed copy in a locked drawer). Each code can be used once in place of an authenticator code.
6. Close the window. From now on, sign-in asks for a code after your password.

▸ To create new recovery codes

1. Open **Account security**.
2. Click **New recovery codes** (the old ones stop working).
3. Confirm with your password and a current code from your authenticator app.
4. Save the new codes. The previous codes no longer work.

▸ To turn off two-step sign-in

1. Open **Account security**.
2. Click **Turn off**.
3. Confirm with your **Password** and a **Code** from your authenticator app.

> [!CAUTION] Required by your organization
> If your organization requires two-step sign-in for everyone (**Admin → Users → Require two-step sign-in for everyone**), you will be asked to set it up again at your next sign-in.

## Passwords
BRT 360 follows NIST SP 800-63B for passwords:

- at least 12 characters and at most 128;
- no composition rules (you do not need symbols or capitals) — a short phrase is easiest to remember;
- common or breached passwords (for example `password123`, `welcome12345`, `change-me-now`) and passwords made of your own name or email are refused.

▸ To change your password

1. Open **Account security**.
2. Under **Password**, type your **Current password**.
3. Type the **New password** (12+ characters).
4. Click **Change password**. If the new password breaks the rules, a message explains why.

## Sessions, idle time-out and signing out
A session lasts up to 8 hours (the system administrator can change this).

Your organization may sign you out after a period of no activity (**Admin → Users → Sign out after no activity for**: 15 minutes to 4 hours). A minute before, the screen shows *You'll be signed out in …*. Click **Stay signed in** to continue. Automatic screen refreshes do not count as activity.

When an administrator changes your roles, pages or positions while you are signed in, BRT 360 picks up the change when you come back to the browser tab (at most once a minute) — you do not need to sign in again.

▸ To sign out

1. Click the **Log out** icon at the far right of the header.
2. Close the browser tab if you are on a shared computer.
